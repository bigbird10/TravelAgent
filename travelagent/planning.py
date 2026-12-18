"""Bounded itinerary search with explicit evidence on provisional activities."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .budget import summarize_budget


LOCAL_ZONE = ZoneInfo("Asia/Shanghai")
BUFFER = timedelta(minutes=10)
MAX_STATES = 256
DEFAULT_DURATIONS = {"attraction": 90, "restaurant": 60, "food": 60}
LODGING = {"hotel", "lodging", "accommodation"}


def _at(day, value):
    return datetime.combine(day, time.fromisoformat(value), LOCAL_ZONE)


def _datetime(value):
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=LOCAL_ZONE) if parsed.tzinfo is None else parsed.astimezone(LOCAL_ZONE)


def _windows(place, day, category):
    if place.get("closed") or day.isoformat() in place.get("closed_dates", []):
        return [], False
    day_windows = place.get("windows", {}).get(day.isoformat())
    if day_windows is not None:
        return day_windows, True
    return ([("11:30", "14:00"), ("17:30", "20:00")] if category in {"restaurant", "food"}
            else [("09:00", "18:00")]), False


def _rail_arrival(verified):
    leg = verified.get("transport", {}).get("rail", {}).get("outbound", {})
    if leg.get("status") != "verified":
        return None, None
    return _datetime(leg["arrival"]), f'rail_station:{leg["to_station"]}'


def _rail_route(verified, origin, destination):
    route = verified.get("routes", {}).get(origin, {}).get(destination)
    if route and route.get("status") not in {"unknown", "estimated"}:
        minutes = route.get("duration_minutes")
        if isinstance(minutes, (int, float)) and minutes >= 0:
            return route
    return None


def _placements(candidate, days, placed, verified):
    key = candidate["id"]
    place = verified.get("places", verified.get("activities", {})).get(key, {})
    duration = place.get("visit_minutes")
    visit = timedelta(minutes=duration or DEFAULT_DURATIONS.get(candidate["category"], 60))
    lock = verified.get("locked", {}).get(key)
    anchor = verified.get("anchors", {})
    arrival, arrival_station = _rail_arrival(verified)
    for day in days:
        if arrival and day < arrival.date():
            continue
        if lock and _datetime(lock["start"]).date() != day:
            continue
        windows, known_hours = _windows(place, day, candidate["category"])
        day_items = [item for item in placed if item["start"].date() <= day <= item["end"].date()]
        next_day_item = next((item for item in placed if item["start"].date() > day), None)
        for opens, closes in windows:
            lower, upper = _at(day, opens), _at(day, closes)
            if upper < lower:
                upper += timedelta(days=1)
            if anchor.get("arrival"):
                lower = max(lower, _datetime(anchor["arrival"]) + BUFFER)
            if anchor.get("departure"):
                upper = min(upper, _datetime(anchor["departure"]) - BUFFER)
            for index in range(len(day_items) + 1):
                previous = day_items[index - 1] if index else None
                following = day_items[index] if index < len(day_items) else None
                before = _route(verified, previous, key)
                after = _route(verified, {"candidate_id": key}, following["candidate_id"]) if following else None
                start = max(lower, previous["end"] + _transfer(before)) if previous else lower
                latest = upper
                if arrival and day == arrival.date():
                    route = _rail_route(verified, arrival_station, key) if previous is None else None
                    start = max(start, arrival + (_transfer(route) if previous is None else BUFFER))
                end = start + visit
                if lock:
                    locked_start, locked_end = _datetime(lock["start"]), _datetime(lock["end"])
                    if locked_start < start or locked_end - locked_start < visit:
                        continue
                    start, end = locked_start, locked_end
                last_admission = place.get("last_admission")
                if isinstance(last_admission, dict):
                    last_admission = last_admission.get(day.isoformat())
                if following is None and next_day_item and end.date() >= next_day_item["start"].date():
                    following = next_day_item
                    after = _route(verified, {"candidate_id": key}, following["candidate_id"])
                if (end > latest or (last_admission and start > _at(day, last_admission))
                        or (following and end + _transfer(after) > following["start"])):
                    continue
                yield {
                    "candidate_id": key, "name": candidate["name"], "category": candidate["category"],
                    "start": start, "end": end, "area": place.get("area", ""),
                    "status": "verified" if known_hours and place.get("verified", True) else "conditional",
                    "evidence": candidate.get("evidence", []) + place.get("evidence", []),
                }


def _route(verified, previous, destination):
    if previous is None:
        return None
    return verified.get("routes", {}).get(previous["candidate_id"], {}).get(destination)


def _transfer(route):
    minutes = route.get("duration_minutes") if route else None
    return timedelta(minutes=minutes if isinstance(minutes, (int, float)) and minutes >= 0 else 30) + BUFFER


def _as_days(days, placed, verified):
    result = []
    previous = None
    for day in days:
        activities = []
        for item in (entry for entry in placed if entry["start"].date() == day):
            if previous and previous["end"].date() < day:
                previous = None
            route = _route(verified, previous, item["candidate_id"])
            if previous and (not route or route.get("duration_minutes") is None):
                route = {"status": "unknown", "provisional_minutes": 30}
            activities.append({**item, "start": item["start"].isoformat(),
                               "end": item["end"].isoformat(), "route": route})
            previous = item
        result.append({"date": day.isoformat(), "activities": activities})
    return result


def _lodging_transfers(timeline, lodging, verified):
    """Attach daily lodging legs and check any verified transfer windows."""
    if not lodging:
        return False, []
    hotel = lodging[0]["id"]
    arrival, _ = _rail_arrival(verified)
    arrival_date = arrival.date().isoformat() if arrival else None
    pending = len(lodging) > 1
    conflicts = []
    activities = [item for day in timeline for item in day["activities"]]
    direct = {(previous["candidate_id"], following["candidate_id"])
              for previous, following in zip(activities, activities[1:])
              if previous["start"][:10] < following["start"][:10] == previous["end"][:10]}
    bypass_hotel = {("return", origin) for origin, _ in direct} | {
        ("outbound", destination) for _, destination in direct
    }
    for day in timeline:
        activities = day["activities"]
        if not activities:
            continue
        window = verified.get("lodging_windows", {}).get(day["date"], {})
        legs = (
            ("outbound", hotel, activities[0]["candidate_id"], activities[0]["start"], "leave_after"),
            ("return", activities[-1]["candidate_id"], hotel, activities[-1]["end"], "return_before"),
        )
        transfers = []
        for kind, origin, destination, timepoint, bound in legs:
            if (kind, destination if kind == "outbound" else origin) in bypass_hotel:
                continue
            if kind == "outbound" and arrival_date == day["date"]:
                continue
            if kind == "return" and len(timeline) > 1 and day["date"] == timeline[-1]["date"] and not window.get(bound):
                continue
            route = verified.get("routes", {}).get(origin, {}).get(destination)
            if not route or route.get("duration_minutes") is None or route.get("status") in {"unknown", "estimated"}:
                pending = True
                transfers.append({"kind": kind, "origin": origin, "destination": destination, "status": "unknown"})
                continue
            activity_time = _datetime(timepoint)
            transfer = _transfer(route)
            hotel_time = activity_time - transfer if kind == "outbound" else activity_time + transfer
            transfers.append({
                **route, "kind": kind, "origin": origin, "destination": destination,
                "hotel_time": hotel_time.isoformat(),
            })
            if window.get(bound):
                limit = _datetime(window[bound])
                if (kind == "outbound" and hotel_time < limit) or (kind == "return" and hotel_time > limit):
                    conflicts.append({"code": "lodging_transfer", "date": day["date"], "leg": kind})
        day["lodging_transfers"] = transfers
    return pending, conflicts


def _rail_arrival_transfer(timeline, verified, lodging):
    instant, station = _rail_arrival(verified)
    if instant is None:
        return False, []
    day = next((day for day in timeline if day["date"] == instant.date().isoformat()), None)
    if day is None:
        return False, []
    activity = next(iter(day["activities"]), None)
    if activity is None and not lodging:
        return False, []
    destination = activity["candidate_id"] if activity else lodging[0]["id"]
    route = _rail_route(verified, station, destination)
    cutoff = instant + _transfer(route)
    window = verified.get("lodging_windows", {}).get(day["date"], {})
    activity_time = activity["start"] if activity else window.get("return_before")
    conflicts = []
    if activity_time and _datetime(activity_time) < cutoff:
        conflicts.append({"code": "rail_transfer", "date": day["date"], "direction": "outbound"})
    day.setdefault("rail_transfers", []).append({
        **(route or {"status": "unknown", "provisional_minutes": 30}),
        "direction": "outbound", "origin": station, "destination": destination,
        "buffer_minutes": 10, "earliest_arrival": cutoff.isoformat(),
    })
    return route is None, conflicts


def _plan_summary(timeline, position):
    known_minutes = pending_legs = 0
    for day in timeline:
        routes = [activity["route"] for activity in day["activities"] if activity["route"]]
        routes.extend(day.get("lodging_transfers", []))
        routes.extend(day.get("rail_transfers", []))
        for route in routes:
            minutes = route.get("duration_minutes")
            if minutes is None or route.get("status") in {"unknown", "estimated"}:
                pending_legs += 1
            else:
                known_minutes += minutes
    return {
        "primary": position == 0,
        "known_transfer_minutes": known_minutes,
        "pending_transfer_legs": pending_legs,
        "peak_daily_activities": max((len(day["activities"]) for day in timeline), default=0),
    }


def _merge_alias_constraints(verified, aliases):
    places = dict(verified.get("places", {}))
    conflicts = []
    for alias, representative in aliases.items():
        other = places.get(alias, {})
        current = dict(places.get(representative, {}))
        for field in ("windows", "last_admission", "visit_minutes"):
            if other.get(field):
                if current.get(field) and current[field] != other[field]:
                    conflict = {"code": "poi_availability_conflict", "candidate_id": representative}
                    if conflict not in conflicts:
                        conflicts.append(conflict)
                else:
                    current[field] = other[field]
        current["closed_dates"] = sorted(set(current.get("closed_dates", [])) | set(other.get("closed_dates", [])))
        current["evidence"] = current.get("evidence", []) + [
            ref for ref in other.get("evidence", []) if ref not in current.get("evidence", [])
        ]
        places[representative] = current
    return {**verified, "places": places}, conflicts


def plan(request, selected, verified, compare=False):
    first, last = date.fromisoformat(request["start_date"]), date.fromisoformat(request["end_date"])
    days = [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
    verified = verified or {}
    selected = list(selected)
    selected_by_id = {candidate["id"]: candidate for candidate in selected}
    poi_ids = verified.get("poi_ids", {})
    locked = verified.get("locked", {})
    representatives = {}
    aliases = {}
    for candidate in sorted(selected, key=lambda item: item["id"] not in locked):
        key = candidate["id"]
        if key in poi_ids:
            identity = (candidate["category"], poi_ids[key])
            representative = representatives.setdefault(identity, key)
            if representative != key and key not in locked:
                aliases[key] = representative
    selected = [candidate for candidate in selected if candidate["id"] not in aliases]
    verified, alias_conflicts = _merge_alias_constraints(verified, aliases) if aliases else (verified, [])
    lodging = [candidate for candidate in selected if candidate["category"] in LODGING]
    targets = [candidate for candidate in selected if candidate["category"] not in LODGING]
    costs = verified.get("costs", [])
    if aliases:
        # Keep every quote from one candidate per identity and cost category.
        # Quotes tied to different booking conditions remain in the evidence.
        cost_candidates = {}
        candidate_costs = []
        for cost in costs:
            key = ((cost.get("evidence") or {}).get("data") or {}).get("candidate_id")
            group = (cost["category"], aliases.get(key, key))
            candidate_costs.append((cost, key, group))
            if group not in cost_candidates or key == group[1]:
                cost_candidates[group] = key
        costs = [cost for cost, key, group in candidate_costs if key == cost_candidates[group]]
    budget = summarize_budget(request, costs)
    attributed_categories = {"admission": {"attraction"}, "meals": {"restaurant", "food"}, "lodging": LODGING}
    for item in budget["items"]:
        reference = item.get("evidence") or {}
        candidate_id = (reference.get("data") or {}).get("candidate_id")
        candidate = selected_by_id.get(candidate_id)
        if candidate and candidate["category"] in attributed_categories.get(item["category"], ()):
            item["candidate_id"] = candidate_id
            item["candidate_name"] = candidate["name"]
    evidence = list(verified.get("evidence", []))
    for candidate in selected_by_id.values():
        for reference in candidate.get("evidence", []):
            if reference not in evidence:
                evidence.append(reference)
    common = {
        "overview": {**request, "days": len(days)}, "budget": budget,
        "weather": verified.get("weather", {}), "lodging": lodging,
        "lodging_quotes": verified.get("lodging_quotes", []),
        "transport": verified.get("transport", {}), "alternatives": [], "conflicts": [],
        "evidence": evidence, "missing": verified.get("missing", []),
    }
    if budget["status"] == "over_budget" and request.get("budget_kind") in {"hard", "maximum", "max"}:
        return {**common, "status": "conflict", "days": [], "conflicts": [{"code": "budget_exceeded"}]}
    if alias_conflicts:
        return {**common, "status": "conflict", "days": [], "conflicts": alias_conflicts}

    targets.sort(key=lambda candidate: (candidate["id"] not in verified.get("locked", {}), candidate["id"]))
    schedules = [[]]
    pruned = False
    for candidate in targets:
        expanded = []
        for schedule in schedules:
            for slot in _placements(candidate, days, schedule, verified):
                if any(slot["start"] < existing["end"] and existing["start"] < slot["end"] for existing in schedule):
                    continue
                if len(expanded) == MAX_STATES:
                    pruned = True
                    break
                expanded.append(sorted([*schedule, slot], key=lambda entry: entry["start"]))
            if len(expanded) == MAX_STATES:
                pruned = True
                break
        if not expanded:
            place = verified.get("places", verified.get("activities", {})).get(candidate["id"], {})
            closed = days and all(not _windows(place, day, candidate["category"])[0] for day in days)
            code = "closed" if closed else "search_limit" if pruned else "schedule_conflict"
            return {**common, "status": "conflict", "days": [],
                    "conflicts": [{"code": code, "candidate_id": candidate["id"]}]}
        schedules = expanded

    plans = []
    identities = set()
    lodging_conflicts = []
    for schedule in sorted(schedules, key=lambda entries: _score(entries, verified)):
        timeline = _as_days(days, schedule, verified)
        identity = tuple((day["date"], tuple(item["candidate_id"] for item in day["activities"])) for day in timeline)
        if identity in identities:
            continue
        pending_lodging, conflicts = _lodging_transfers(timeline, lodging, verified)
        pending_rail, rail_conflicts = _rail_arrival_transfer(timeline, verified, lodging)
        conflicts.extend(rail_conflicts)
        if conflicts:
            lodging_conflicts = conflicts
            continue
        identities.add(identity)
        conditional = (pending_lodging or pending_rail
                       or not (verified.get("anchors", {}).get("arrival") or _rail_arrival(verified)[0])
                       or any(item["status"] == "conditional" or
                              (item["route"] and item["route"].get("status") in {"unknown", "estimated"})
                              for day in timeline for item in day["activities"]))
        plans.append({
            **common, "status": "conditional" if conditional else "executable", "days": timeline,
            "summary": _plan_summary(timeline, len(plans)),
        })
        if not compare or len(plans) == 3:
            break
    if not plans:
        return {**common, "status": "conflict", "days": [], "conflicts": lodging_conflicts}
    return {**plans[0], "alternatives": plans[1:]}


def _score(schedule, verified):
    transfers = []
    for first, second in zip(schedule, schedule[1:]):
        if first["start"].date() == second["start"].date():
            transfers.append(_transfer(_route(verified, first, second["candidate_id"])))
    return (sum(entry["status"] != "verified" for entry in schedule),
            sum(transfers, timedelta()), sum(entry["start"].hour for entry in schedule))
