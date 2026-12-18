"""Turn MCP data and user inputs into planning evidence."""

import asyncio
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from inspect import isawaitable
from math import ceil
import re
from zoneinfo import ZoneInfo

from ..telemetry import provider_operation
from .mcp import ProviderError


OFFICIAL_LINKS = {
    "reviews": "https://www.dianping.com/",
    "rail": "https://www.12306.cn/",
}
LOCAL_ZONE = ZoneInfo("Asia/Shanghai")
MAP_REUSE_AGE = timedelta(minutes=15)


def local_clock(value):
    if not isinstance(value, str):
        return False
    try:
        return time.fromisoformat(value).tzinfo is None
    except ValueError:
        return False


def valid_availability(fields):
    windows = fields.get("windows", {})
    closed = fields.get("closed_dates", [])
    admission = fields.get("last_admission", {})
    duration = fields.get("visit_minutes", 1)
    return (
        isinstance(windows, dict)
        and all(isinstance(intervals, (list, tuple)) and all(
            isinstance(interval, (list, tuple)) and len(interval) == 2 and all(map(local_clock, interval))
            for interval in intervals
        ) for intervals in windows.values())
        and isinstance(closed, (list, tuple)) and all(isinstance(day, str) for day in closed)
        and (all(map(local_clock, admission.values())) if isinstance(admission, dict) else local_clock(admission))
        and type(duration) is int and 0 < duration <= 24 * 60
    )


def lodging_windows(response, applicable_days):
    windows = response.get("lodging_windows")
    if not isinstance(windows, dict):
        return {}
    result = {}
    for day, window in windows.items():
        if day not in applicable_days or not isinstance(window, dict):
            continue
        for field in ("leave_after", "return_before"):
            value = window.get(field)
            if not isinstance(value, str):
                continue
            try:
                instant = datetime.fromisoformat(value)
            except ValueError:
                continue
            local = instant.astimezone(LOCAL_ZONE) if instant.tzinfo else instant.replace(tzinfo=LOCAL_ZONE)
            if local.date().isoformat() == day:
                result.setdefault(day, {})[field] = local.isoformat()
    return result


async def invoke(call, *args):
    result = call(*args)
    return await result if isawaitable(result) else result


async def query_tool(source, query, name, arguments):
    with provider_operation("tool", source, name):
        return await invoke(query, name, arguments)


def evidence(source, reference, data, status="verified"):
    return {
        "source": source,
        "reference": reference,
        "queried_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "data": data,
    }


def nested(value, *keys):
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def unique(items, normalize, limit):
    seen = set()
    for item in items:
        key = normalize(item)
        if key and key not in seen:
            seen.add(key)
            yield item
            if len(seen) >= limit:
                return


def candidate_details(item, note):
    details = {}
    summary = item.get("summary")
    if isinstance(summary, str) and summary.strip():
        details["summary"] = summary.strip()[:120]
    tags = item.get("tags")
    if isinstance(tags, list):
        labels = list(dict.fromkeys(tag.strip()[:24] for tag in tags if isinstance(tag, str) and tag.strip()))
        if labels:
            details["tags"] = labels[:4]
    raw_price = item.get("price_text")
    if isinstance(raw_price, str):
        price = raw_price.strip()
        money = re.search(r"(?:[¥￥]\s*\d|\d\s*元)", price)
        units = re.search(r"人均|每人|每张|每次|/\s*[人张次晚]|每晚|房晚|间夜|一晚", price)
        free = item.get("category") == "attraction" and price in {
            "门票免费", "入场免费", "参观免费", "免费入场", "免费参观", "免门票",
        }
        if price and len(price) <= 80 and price in note["text"] and (free or (money and units)):
            details["price_text"] = price
    return details


class Discovery:
    def __init__(self, query, extract, *, note_limit=4, candidate_limit=12, timeout=25):
        self.query = query
        self.extract = extract
        self.note_limit = note_limit
        self.candidate_limit = candidate_limit
        self.timeout = timeout

    async def search(self, request):
        if not self.query or not self.extract:
            raise ProviderError("unavailable")
        with provider_operation("source", "xiaohongshu", "discovery") as outcome:
            try:
                async with asyncio.timeout(self.timeout):
                    candidates = await self._search(request)
            except TimeoutError:
                raise ProviderError("timeout") from None
            if not candidates:
                outcome.status = "no_results"
            return candidates

    async def _search(self, request):
        login = await query_tool("xiaohongshu", self.query, "check_login_status", {})
        authenticated = False
        if isinstance(login, dict):
            authenticated = login.get("logged_in") is True or login.get("isLoggedIn") is True
        elif isinstance(login, str):
            authenticated = "已登录" in login and "未登录" not in login
        if not authenticated:
            raise ProviderError("unauthorized")

        destination = request["destination"]
        raw = await query_tool("xiaohongshu", self.query, "search_feeds", {
            "keyword": f"{destination} 旅游攻略 景点 美食 住宿",
        })
        notes = {}
        for item in unique(nested(raw, "feeds") or [], lambda item: item.get("id"), self.note_limit):
            note_id = item["id"]
            token = item.get("xsecToken") or item.get("xsec_token")
            if not token:
                continue
            detail = await query_tool("xiaohongshu", self.query, "get_feed_detail", {
                "feed_id": note_id, "xsec_token": token,
            })
            note = nested(detail, "data", "note") or nested(detail, "note") or detail
            if not isinstance(note, dict) or note.get("noteId", note_id) != note_id:
                continue
            description = note.get("desc") or note.get("description")
            if not description:
                continue
            notes[note_id] = {
                "note_id": note_id, "title": note.get("title", ""),
                "text": description, "published_at": note.get("time"),
            }
        if not notes:
            return []
        extracted = await invoke(self.extract, request, list(notes.values()))
        candidates = {}
        for item in extracted:
            name = item.get("name", "").strip()
            category = item.get("category")
            note = notes.get(item.get("note_id"))
            if not name or category not in {"attraction", "restaurant", "hotel"} or not note:
                continue
            if item.get("city") != destination:
                continue
            key = (category, "".join(name.casefold().split()))
            candidate_id = sha256("\0".join((destination, *key)).encode()).hexdigest()[:20]
            source = evidence("xiaohongshu", note["note_id"], {
                "title": note["title"], "published_at": note["published_at"],
                "season_note": item.get("season_note", ""),
                **candidate_details(item, note),
            }, "historical")
            candidate = candidates.get(key)
            if candidate is None and len(candidates) < self.candidate_limit:
                candidate = candidates[key] = {
                    "id": candidate_id, "name": name, "category": category,
                    "reason": item.get("reason", ""), "evidence": [],
                }
            if candidate and not any(
                ref["reference"] == source["reference"] for ref in candidate["evidence"]
            ):
                candidate["evidence"].append(source)
        return list(candidates.values())


def trip_days(request):
    try:
        start = date.fromisoformat(request["start_date"])
        end = date.fromisoformat(request["end_date"])
    except (KeyError, ValueError, TypeError):
        return []
    return [(start + timedelta(days=offset)).isoformat()
            for offset in range(min((end - start).days + 1, 366))]


def poi_name(value, city=""):
    name = re.sub(r"[\s·・()（）\-‐‑–—－]", "", value or "").casefold()
    prefix = re.sub(r"\s", "", city).casefold().removesuffix("市")
    if prefix and name.startswith(prefix):
        name = name.removeprefix(prefix).removeprefix("市")
    return name


def nonnegative_number(value):
    try:
        value = float(value)
        return ceil(value) if 0 <= value < float("inf") else None
    except (ValueError, TypeError, OverflowError):
        return None


class Verifier:
    def __init__(self, amap_query=None, sources=None, *, timeout=30, route_limit=20, source_timeout=15):
        self.amap_query = amap_query
        self.sources = sources or {}
        self.timeout = timeout
        self.source_timeout = min(source_timeout, timeout / 2)
        self._amap_lock = asyncio.Lock()
        self.route_limit = route_limit

    async def verify(self, request, selected, *, previous=None):
        places = {}
        result = {
            "places": places, "activities": places, "routes": {}, "costs": [],
            "weather": {}, "evidence": [], "missing": [], "anchors": {},
        }
        try:
            async with asyncio.timeout(self.timeout):
                await self._fallback(request, selected, result)
                await self._amap(request, selected, result, previous or {})
        except TimeoutError:
            result["missing"].append({"category": "verification", "status": "timeout"})
        for day in trip_days(request):
            if day not in result["weather"]:
                result["weather"][day] = {"status": "pending_update"}
        return result

    async def prefetch(self, request, selected, *, previous=None, result_sink=None):
        """Fetch planning facts without expanding a route matrix."""
        previous = previous or {}
        places = {}
        result = {
            "places": places, "activities": places, "routes": {}, "costs": [],
            "weather": {}, "evidence": [], "missing": [], "anchors": {},
            "query_scope": deepcopy(request),
            "selected_scope": [{"id": item["id"], "name": item["name"],
                                "category": item["category"]} for item in selected],
        }
        if result_sink is not None:
            result_sink.clear()
            result_sink.update(result)
            result = result_sink
        reusable = previous if fact_scope(previous.get("query_scope", {})) == fact_scope(request) else {}
        try:
            async with asyncio.timeout(self.timeout):
                await self._fallback(request, selected, result, previous=reusable)
                await self._amap(request, selected, result, reusable, routes=False)
        except TimeoutError:
            result["missing"].append({"category": "verification", "status": "timeout"})
        for day in trip_days(request):
            result["weather"].setdefault(day, {"status": "pending_update"})
        return result

    async def supplement(self, request, selected, verified, queries, *, result_sink=None):
        """Resolve only authorized, requested route edges within one call budget."""
        result = deepcopy(verified)
        if result_sink is not None:
            result_sink.clear()
            result_sink.update(result)
            result = result_sink
        allowed = {item["id"] for item in selected}
        locations = {key: value.get("location") for key, value in result.get("places", {}).items()
                     if key in allowed and value.get("verified") and value.get("location")}
        for ref in result.get("evidence", []):
            key = ref.get("reference", "")
            if key.startswith("rail_station:") and is_verified_reference(ref):
                locations[key] = ref.get("data", {}).get("location")
        if not isinstance(queries, list):
            result["missing"].append({"category": "routes", "status": "invalid_query"})
            return result
        seen = {tuple(item) for item in result.get("route_attempts", [])}
        try:
            async with asyncio.timeout(self.timeout):
                for query in queries:
                    if not isinstance(query, dict):
                        result["missing"].append({"category": "routes", "status": "invalid_query"})
                        continue
                    origin, destination = query.get("origin"), query.get("destination")
                    mode = query.get("mode", request.get("route_mode", "walking"))
                    if (not isinstance(origin, str) or not isinstance(destination, str)
                            or origin == destination or not locations.get(origin)
                            or not locations.get(destination) or mode not in ("walking", "transit")):
                        result["missing"].append({"category": "routes", "status": "invalid_query"})
                        continue
                    key = (origin, destination, mode)
                    if key in seen:
                        continue
                    existing = result.get("routes", {}).get(origin, {}).get(destination, {})
                    if existing.get("mode") == mode and existing.get("status") == "verified":
                        continue
                    if len(seen) >= self.route_limit:
                        result["missing"].append({"category": "routes", "status": "query_limit"})
                        break
                    seen.add(key)
                    result["route_attempts"] = [list(item) for item in sorted(seen)]
                    if self.amap_query is None:
                        result["missing"].append({"category": "amap", "status": "unavailable"})
                        break
                    await self._route(result, request["destination"], origin, destination,
                                      locations[origin], locations[destination], mode)
        except TimeoutError:
            result["missing"].append({"category": "routes", "status": "timeout"})
        return result

    async def _amap_call(self, result, name, arguments, reference):
        try:
            async with self._amap_lock:
                with provider_operation("tool", "amap", name):
                    response = await invoke(self.amap_query, name, arguments)
                    if not isinstance(response, dict):
                        raise ProviderError("unavailable")
                    if response.get("status") == "0":
                        code = str(response.get("infocode", ""))
                        label = "rate_limited" if code in {"10004", "10014", "10019", "10020", "10021"} else "unavailable"
                        raise ProviderError(label)
                    return response
        except (ProviderError, TimeoutError) as error:
            result["missing"].append({
                "category": name, "status": getattr(error, "status", "timeout"),
                "reference": reference,
            })
            return {}

    async def _amap(self, request, selected, result, previous, *, routes=True):
        if self.amap_query is None:
            result["missing"].append({"category": "amap", "status": "unavailable"})
            return
        city = request["destination"]
        call = self._amap_call
        locations = {}
        now = datetime.now(timezone.utc)
        recent = {
            ref["reference"]: ref for ref in previous.get("evidence", [])
            if ref.get("source") == "amap" and is_verified_reference(ref)
            and timedelta() <= now - datetime.fromisoformat(ref["queried_at"]) <= MAP_REUSE_AGE
        }
        previous_pois = {
            key: ref for ref in recent.values() if ref.get("data", {}).get("location")
            for key in ref["data"].get("candidate_ids", [ref["data"].get("candidate_id")])
            if key
        }
        hotel_names = {
            ref["data"]["candidate_id"]: ref["data"]["hotel_name"]
            for ref in result.get("lodging_quotes", [])
            if ref.get("source") == "rollinggo" and ref.get("data", {}).get("hotel_name")
        }
        identities = {}
        try:
            for item in selected:
                key = item["id"]
                poi_evidence = previous_pois.get(key)
                if poi_evidence:
                    point = poi_evidence["data"]
                    locations[key] = point["location"]
                    result["places"][key] = {**result["places"].get(key, {}), "verified": True,
                                             "location": point["location"], "address": point.get("address"),
                                             "area": point.get("adname", "")}
                    identities.setdefault(poi_evidence["reference"], []).append((key, poi_evidence))
                    continue
                search_name = hotel_names.get(key, item["name"])
                search = await call(result, "maps_text_search", {
                    "keywords": search_name, "city": city, "citylimit": True,
                }, f"poi:{key}")
                matches = {poi["id"]: poi for poi in search.get("pois", [])
                           if poi_name(poi.get("name"), city) == poi_name(search_name, city) and poi.get("id")}
                if len(matches) != 1:
                    result["missing"].append({
                        "category": "poi", "status": "ambiguous" if matches else "unknown",
                        "candidate_id": key,
                    })
                    continue
                poi = next(iter(matches.values()))
                known = identities.get(poi["id"])
                detail = (known[0][1]["data"] if known else
                          await call(result, "maps_search_detail", {"id": poi["id"]}, poi["id"]))
                location = detail.get("location") or poi.get("location")
                result["places"][key] = {
                    **result["places"].get(key, {}),
                    "verified": bool(location),
                    "area": detail.get("adname", "" if known else poi.get("adname", "")),
                    "address": detail.get("address", None if known else poi.get("address")),
                    "location": location,
                }
                if location:
                    locations[key] = location
                    ref = evidence("amap", poi["id"], {
                        "candidate_id": key, "name": poi["name"],
                        "address": result["places"][key]["address"], "location": location,
                        "adname": result["places"][key]["area"],
                    })
                    identities.setdefault(poi["id"], []).append((key, ref))
        finally:
            poi_ids = {}
            for poi_id, entries in identities.items():
                key, ref = entries[0]
                members = [candidate_id for candidate_id, _ in entries]
                data = {**ref["data"], "candidate_id": key}
                if len(members) > 1:
                    data["candidate_ids"] = members
                else:
                    data.pop("candidate_ids", None)
                merged = {**ref, "data": data}
                result["evidence"].append(merged)
                for member in members:
                    place = result["places"][member]
                    place.update(location=data["location"], address=data.get("address"), area=data.get("adname", ""))
                    locations[member] = data["location"]
                    place.setdefault("evidence", []).append(merged)
                poi_ids.update(dict.fromkeys(members, poi_id))
            result["poi_ids"] = poi_ids

        requested_days = set(trip_days(request))
        weather_refs = {day: ref for day in requested_days
                        if (ref := recent.get(f"weather:{city}:{day}"))}
        if not routes and len(weather_refs) == len(requested_days):
            for day, ref in weather_refs.items():
                result["weather"][day] = {**ref["data"], "status": "verified"}
                result["evidence"].append(ref)
        else:
            weather = await call(result, "maps_weather", {"city": city}, city)
            forecasts = weather.get("forecasts") or []
            days = forecasts[0].get("casts", forecasts) if forecasts else []
            for day in days:
                day_date = day.get("date")
                if day_date in requested_days and all(
                    day.get(field) is not None for field in ("dayweather", "daytemp", "nighttemp")
                ):
                    result["weather"][day_date] = {**day, "status": "verified"}
                    result["evidence"].append(evidence("amap", f"weather:{city}:{day_date}", day))

        outbound = result.get("transport", {}).get("rail", {}).get("outbound", {})
        station_pairs = []
        if outbound.get("status") == "verified":
            station = outbound["to_station"]
            station_key = f"rail_station:{station}"
            cached_station = recent.get(station_key) if not routes else None
            station_location = cached_station.get("data", {}).get("location") if cached_station else None
            if station_location:
                result["evidence"].append(cached_station)
            else:
                response = await call(result, "maps_text_search", {
                    "keywords": station + "火车站", "city": city, "citylimit": True,
                }, station_key)
                names = {poi_name(station + "站"), poi_name(station + "火车站")}
                matches = {poi["id"]: poi for poi in response.get("pois", [])
                           if poi.get("id") and poi_name(poi.get("name")) in names}
                station_location = None
                if len(matches) == 1:
                    poi = next(iter(matches.values()))
                    detail = await call(result, "maps_search_detail", {"id": poi["id"]}, poi["id"])
                    station_location = detail.get("location") or poi.get("location")
                    if station_location:
                        result["evidence"].append(evidence("amap", station_key, {
                            "poi_id": poi["id"], "name": poi["name"], "location": station_location,
                        }))
                        station_pairs = [(station_key, key, station_location, location)
                                         for key, location in locations.items()]
            if not station_location:
                result["missing"].append({"category": "rail_station", "status": "unresolved",
                                          "reference": station})
        if not routes:
            current_locations = dict(locations)
            if station_pairs:
                current_locations[station_pairs[0][0]] = station_pairs[0][2]
            elif outbound.get("status") == "verified" and station_location:
                current_locations[station_key] = station_location
            old_locations = {key: ref["data"]["location"] for key, ref in previous_pois.items()}
            for ref in recent.values():
                if ref["reference"].startswith("rail_station:") and ref.get("data", {}).get("location"):
                    old_locations[ref["reference"]] = ref["data"]["location"]
            for origin, destinations in previous.get("routes", {}).items():
                for destination, route in destinations.items():
                    ref = recent.get(f"route:{origin}:{destination}")
                    if (ref and route.get("mode") in {"walking", "transit"}
                            and all(current_locations.get(key) and current_locations[key] == old_locations.get(key)
                                    for key in (origin, destination))):
                        result["routes"].setdefault(origin, {})[destination] = deepcopy(route)
                        result["evidence"].append(ref)
            return
        # Share the existing route budget between station transfers and intra-city routes.
        for origin, destination, start, end in station_pairs[:self.route_limit]:
            await self._route(result, city, origin, destination, start, end, "transit")
        remaining = max(0, self.route_limit - len(station_pairs))

        mode = request.get("route_mode", "walking")
        location_ids = list(locations)
        pairs = [
            (origin, destination)
            for gap in range(1, len(location_ids))
            for origin, destination in zip(location_ids, location_ids[gap:], strict=False)
            if poi_ids[origin] != poi_ids[destination]
        ]
        directed_pairs = [pair for a, b in pairs for pair in ((a, b), (b, a))]
        for origin, destination in directed_pairs[:remaining]:
            ref = recent.get(f"route:{origin}:{destination}") if mode == "walking" else None
            if ref and ref["data"].get("mode") == mode and all(
                previous_pois.get(key, {}).get("data", {}).get("location") == locations[key]
                for key in (origin, destination)
            ):
                result["routes"].setdefault(origin, {})[destination] = ref["data"]
                result["evidence"].append(ref)
                continue
            await self._route(
                result, city, origin, destination,
                locations[origin], locations[destination], mode,
            )
        if len(directed_pairs) + len(station_pairs) > self.route_limit:
            result["missing"].append({"category": "routes", "status": "query_limit"})

    async def _route(self, result, city, origin, destination, start, end, mode):
        endpoints = {"origin": start, "destination": end}
        reference = f"route:{origin}:{destination}"
        if mode == "transit":
            data = await self._amap_call(result, "maps_direction_transit_integrated", {
                **endpoints, "city": city, "cityd": city,
            }, reference)
            options = data.get("route", data).get("transits") or []
            mode = "transit"
        else:
            data = await self._amap_call(result, "maps_direction_walking", endpoints, reference)
            options = (data.get("route") or {}).get("paths") or []
            mode = "walking"
        for path in options:
            seconds = nonnegative_number(path.get("duration"))
            if seconds is not None:
                route = result["routes"].setdefault(origin, {})[destination] = {
                    "duration_minutes": ceil(seconds / 60), "mode": mode,
                    "distance_meters": nonnegative_number(path.get("distance")),
                    "status": "verified",
                }
                result["evidence"].append(evidence("amap", reference, route))
                return
        result["missing"].append({"category": "route", "status": "unknown", "reference": reference})

    async def _fallback(self, request, selected, result, *, previous=None):
        applicable_days = set(trip_days(request))
        candidate_ids = {item["id"] for item in selected}
        categories = ("reviews", "rail", "flights", "hotel", "attraction")
        async def fetch(category):
            cache = (previous or {}).get("source_snapshots", {}).get(category, {})
            scope = source_scope(category, selected)
            if (cache.get("selected") == scope and fresh_until(cache.get("response", {}))):
                return deepcopy(cache["response"])
            return await self._source(category, request, selected)

        responses = await asyncio.gather(*(fetch(category) for category in categories))
        if previous is not None:
            result["source_snapshots"] = {
                category: {"selected": source_scope(category, selected), "response": deepcopy(response)}
                for category, response in zip(categories, responses, strict=True)
                if fresh_until(response)
            }
        for category, response in zip(categories, responses, strict=True):
            status = response.get("status", "verified")
            if status != "verified":
                missing = {"category": category, "status": status}
                if category in OFFICIAL_LINKS:
                    missing["reference"] = OFFICIAL_LINKS[category]
                result["missing"].append(missing)
                continue
            sources = response.get("evidence", [])
            for key, availability in response.get("places", {}).items():
                if key not in candidate_ids or not isinstance(availability, dict):
                    continue
                fields = {field: availability[field] for field in
                          ("windows", "closed_dates", "last_admission", "visit_minutes")
                          if field in availability}
                if not fields:
                    continue
                if not valid_availability(fields):
                    result["missing"].append({
                        "category": category, "status": "invalid_availability", "candidate_id": key,
                    })
                    continue
                references = [ref for ref in sources if is_verified_reference(ref)
                              and isinstance(ref.get("data"), dict) and ref["data"].get("candidate_id") == key
                              and all(ref["data"].get(field) == value for field, value in fields.items())]
                if not references:
                    result["missing"].append({
                        "category": category, "status": "unattributed_availability", "candidate_id": key,
                    })
                    continue
                current = result["places"].setdefault(key, {})
                current.setdefault("evidence", []).extend(references)
                current["windows"] = {
                    day: intervals for day, intervals in availability.get("windows", {}).items()
                    if day in applicable_days
                }
                current["closed_dates"] = [
                    day for day in availability.get("closed_dates", []) if day in applicable_days
                ]
                for field in ("last_admission", "visit_minutes"):
                    if field in availability:
                        current[field] = availability[field]
            for cost in response.get("costs", []):
                if cost.get("status") == "verified" and not is_supported_cost(cost, sources):
                    result["missing"].append({"category": category, "status": "unattributed_quote"})
                    cost = {**cost, "status": "unknown"}
                result["costs"].append(cost)
            result["evidence"].extend(sources)
            result["anchors"].update(response.get("anchors", {}))
            transport = response.get("transport", {})
            result.setdefault("transport", {}).update(transport)
            if category == "rail":
                for direction, leg in transport.get("rail", {}).items():
                    if leg.get("status") != "verified":
                        result["missing"].append({
                            "category": "rail", "direction": direction,
                            "status": leg.get("status", "unknown"), "reference": OFFICIAL_LINKS["rail"],
                        })
            if category == "hotel":
                result["lodging_windows"] = lodging_windows(response, applicable_days)
                result["lodging_quotes"] = response.get("lodging_quotes", [])

        for quote in request.get("user_quotes", []):
            unit = quote.get("unit")
            low = quote.get("low_fen")
            high = quote.get("high_fen", low)
            quantity = quote.get("quantity", 1)
            if unit not in {"person", "room_night", "order"} or not (
                type(low) is int and type(high) is int and 0 <= low <= high
                and type(quantity) is int and quantity > 0
            ):
                continue
            sanitized = {**quote, "status": "estimated", "high_fen": high}
            result["costs"].append(sanitized)
            result["evidence"].append(evidence(
                "user", "user_quote", {"category": quote.get("category"), "unit": unit},
                "user_provided",
            ))

    async def _source(self, category, request, selected):
        source = self.sources.get(category)
        if not source:
            return {"status": "unknown"}
        source_name = {"rail": "12306", "hotel": "rollinggo"}.get(category, category)
        try:
            with provider_operation("source", source_name, "verification") as outcome:
                async with asyncio.timeout(self.source_timeout):
                    response = await invoke(source, request, selected)
                outcome.status = response.get("status", "verified")
                if category == "rail" and outcome.status == "verified":
                    statuses = {leg.get("status", "unknown")
                                for leg in response.get("transport", {}).get("rail", {}).values()}
                    if len(statuses) == 1:
                        outcome.status = statuses.pop()
                    elif statuses:
                        outcome.status = "partial" if "verified" in statuses else "unknown"
                return response
        except (ProviderError, TimeoutError) as error:
            return {"status": getattr(error, "status", "timeout")}


def is_supported_cost(cost, sources):
    reference = cost.get("evidence")
    return reference in sources and is_verified_reference(reference)


def is_verified_reference(reference):
    if not isinstance(reference, dict) or reference.get("status") != "verified":
        return False
    if any(not isinstance(value, str) or not value.strip()
           for value in (reference.get("source"), reference.get("reference"))):
        return False
    try:
        return datetime.fromisoformat(reference["queried_at"]).utcoffset() is not None
    except (KeyError, TypeError, ValueError):
        return False


def fresh_until(response):
    """Reuse dynamic snapshots only when the supplier declares a future expiry."""
    if response.get("status", "verified") != "verified":
        return False
    try:
        expires = datetime.fromisoformat(response["expires_at"])
        return expires.utcoffset() is not None and expires > datetime.now(timezone.utc)
    except (KeyError, ValueError, TypeError):
        return False


def fact_scope(request):
    return {key: value for key, value in request.items() if key not in {"preferences"}}


def source_scope(category, selected):
    if category in {"rail", "flights"}:
        return []
    categories = {"hotel": {"hotel", "lodging", "accommodation"},
                  "attraction": {"attraction"}, "reviews": {"restaurant", "food"}}
    return [{"id": item["id"], "name": item["name"], "category": item["category"]}
            for item in selected if item["category"] in categories[category]]
