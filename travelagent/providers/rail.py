"""Read-only rail snapshots from an explicitly configured 12306 MCP."""

import asyncio
import json
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from .adapters import evidence, query_tool
from .mcp import McpStdio, ProviderError

ZONE = ZoneInfo("Asia/Shanghai")
SEATS = {"second_class": "二等座", "first_class": "一等座", "business": "商务座"}
MAX_FARE_QUERIES = 3
REFERENCE_DAYS = 3
HIGH_SPEED_TRAIN = re.compile(r"[GCD]\d+", re.ASCII)


class RailStdio(McpStdio):
    def __init__(self, executable):
        super().__init__((executable,), '12306')

    async def query(self, name, arguments):
        if name not in {"query-tickets", "query-ticket-price"}:
            raise ProviderError("unauthorized")
        result = await self.call("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise ProviderError("unavailable")
        return json.loads(result["content"][0]["text"])


def _fare(value):
    try:
        amount = Decimal(str(value)) * 100
    except InvalidOperation:
        return None
    if amount.is_finite() and amount > 0 and amount == amount.to_integral_value():
        return int(amount)
    return None


def _departure_time(value):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("Departure bounds must be local times in HH:MM")
    return time.fromisoformat(value)


def _rail_times(day, row):
    departure = datetime.combine(day, time.fromisoformat(row["start_time"]), ZONE)
    hours, minutes = map(int, row["duration"].split(":"))
    arrival = departure + timedelta(hours=hours, minutes=minutes)
    if hours < 0 or not 0 <= minutes < 60 or arrival <= departure or arrival.strftime("%H:%M") != row["arrive_time"]:
        raise ValueError("Invalid railway timing")
    return departure, arrival


async def query_leg(query, origin, destination, day, travelers, *,
                    departure_from=None, departure_until=None, latest_date=None,
                    train=None, seat=None, reference=False):
    start, end = map(_departure_time, (departure_from, departure_until))
    windowed = reference or start is not None or end is not None
    overnight = start is not None and end is not None and end < start
    end_day = day + timedelta(days=1) if overnight else day
    lower = datetime.combine(day, start or time.min, ZONE)
    upper = datetime.combine(end_day, end or time(23, 59), ZONE)

    queried, unavailable = [], []
    candidates = []
    matched = 0
    unknown_inventory = 0
    invalid_timing = 0
    for survey_day in (day, end_day) if overnight else (day,):
        if latest_date is not None and survey_day > latest_date:
            unavailable.append({"date": str(survey_day), "status": "outside_presale_window"})
            continue
        arguments = {"from_station": origin, "to_station": destination, "train_date": str(survey_day)}
        try:
            tickets = await query_tool("12306", query, "query-tickets", arguments)
        except ProviderError as error:
            if not windowed:
                raise
            unavailable.append({"date": str(survey_day), "status": error.status})
            continue
        if (not tickets.get("success") or tickets.get("train_date") != str(survey_day)
                or not isinstance(tickets.get("trains"), list)):
            unavailable.append({"date": str(survey_day), "status": "unknown"})
            continue
        queried.append(str(survey_day))
        for row in tickets["trains"]:
            if row.get("from_station") != origin or row.get("to_station") != destination:
                continue
            try:
                departure, arrival = _rail_times(survey_day, row)
            except (ValueError, KeyError, OverflowError, TypeError):
                invalid_timing += 1
                continue
            if not lower <= departure.replace(second=0, microsecond=0) <= upper:
                continue
            code = row.get("train_no")
            if train is not None and code != train:
                continue
            if reference and (not isinstance(code, str) or not HIGH_SPEED_TRAIN.fullmatch(code)):
                continue
            matched += 1
            raw_seats = row.get("seats") or {}
            seats = {name: str(raw_seats[key]) for key, name in SEATS.items() if key in raw_seats}
            available = [name for name, value in seats.items()
                         if (value.isascii() and value.isdigit() and int(value) >= travelers)
                         or (value == "有" and travelers == 1)]
            if reference:
                available = [seat] if seat is not None else list(SEATS.values())
            elif seat is not None:
                available = [name for name in available if name == seat]
            if not code:
                invalid_timing += 1
                continue
            if not available:
                if not seats or any(not (value.isascii() and value.isdigit()) and value not in {"无", "候补", "--"}
                                    for value in seats.values()):
                    unknown_inventory += 1
                continue
            candidates.append((arguments, row, departure, arrival, seats, available))

    options = {}
    priced = 0
    fully_priced = 0
    fare_errors = set()
    for arguments, row, departure, arrival, seats, available in candidates[:MAX_FARE_QUERIES]:
        code = row["train_no"]
        try:
            price = await query_tool("12306", query, "query-ticket-price", {**arguments, "train_code": code})
        except ProviderError as error:
            if not windowed:
                raise
            fare_errors.add(error.status)
            continue
        if not price.get("success") or price.get("train_date") != arguments["train_date"]:
            continue
        priced_seats = set()
        for quoted in price.get("data", []):
            if (quoted.get("train_code"), quoted.get("from_station"), quoted.get("to_station"),
                quoted.get("start_time"), quoted.get("arrive_time")) != (
                code, origin, destination, row.get("start_time"), row.get("arrive_time")
            ):
                continue
            for seat in available:
                amount = _fare(quoted.get("prices", {}).get(seat))
                if amount is None:
                    continue
                priced_seats.add(seat)
                option = {
                    "status": "verified", "train": code, "date": arguments["train_date"],
                    "from_station": origin, "to_station": destination,
                    "departure": departure.isoformat(), "arrival": arrival.isoformat(),
                    "seat": seat, "per_person_fen": amount,
                    "currency": "CNY",
                }
                if not reference:
                    option.update(availability=seats[seat], travelers=travelers)
                identity = (code, seat, option["departure"], option["arrival"], amount, option.get("availability"))
                options.setdefault(identity, option)
        priced += bool(priced_seats)
        fully_priced += len(priced_seats) == len(available)

    quotes = sorted(options.values(), key=lambda leg: leg["per_person_fen"])
    if not windowed:
        return {**quotes[0], "options": quotes} if quotes else {"status": "unknown"}

    partial = bool(unavailable or invalid_timing or unknown_inventory or fully_priced < len(candidates))
    coverage = {
        "departure_from": lower.isoformat(), "departure_until": upper.isoformat(),
        "queried_dates": queried, "unavailable_dates": unavailable,
        "matching_trains": matched, "eligible_trains": len(candidates),
        "priced_trains": priced, "fare_queries": min(len(candidates), MAX_FARE_QUERIES),
        "inventory_unknown_trains": unknown_inventory, "fare_errors": sorted(fare_errors),
        "partial": partial,
    }
    if quotes:
        return {**quotes[0], "options": quotes, "coverage": coverage}
    if unavailable or invalid_timing:
        status = "unknown"
    elif candidates:
        status = "fare_unavailable"
    elif unknown_inventory:
        status = "inventory_unknown"
    elif matched:
        status = "no_inventory"
    else:
        status = "no_matching_trains"
    return {"status": status, "coverage": coverage}


class Rail:
    def __init__(self, executable):
        self.executable = executable

    async def query(self, day, origin, destination, travelers, *, direction="outbound",
                    departure_from=None, departure_until=None, train=None, seat=None):
        """Query the requested date, with a fare-only reference for future dates outside presale."""
        day = date.fromisoformat(day)
        today = datetime.now(ZONE).date()
        latest = today + timedelta(days=14)
        if day < today:
            return {"status": "outside_presale_window", "options": [], "evidence": []}
        origin, destination = (name.strip().removesuffix("站") for name in (origin, destination))
        window = {"departure_from": departure_from, "departure_until": departure_until,
                  "train": train.strip().upper() if train else None, "seat": seat}
        if day > latest:
            return await self._reference(day, today, origin, destination, travelers, direction, window)

        async with asyncio.timeout(12), RailStdio(self.executable) as client:
            leg = await query_leg(client.query, origin, destination, day, travelers,
                                  latest_date=latest, **window)
        refs, options = [], []
        for index, option in enumerate(leg.get("options", []), 1):
            ref = evidence("12306", f'{option["date"]}:{option["train"]}:{direction}:{index}', {
                **option, "direction": direction, "unit": "person",
            })
            refs.append(ref)
            options.append({**option, "direction": direction, "unit": "person", "evidence": ref})
        result = {"status": leg["status"], "options": options, "evidence": refs}
        if "coverage" in leg:
            result["coverage"] = leg["coverage"]
            if leg["coverage"]["partial"]:
                result["missing"] = [{"category": "intercity", "direction": direction, "status": "partial_coverage"}]
                if leg["status"] != "verified":
                    result["missing"].append({"category": "intercity", "direction": direction, "status": leg["status"]})
        return result

    async def _reference(self, day, today, origin, destination, travelers, direction, window):
        last_sample = today + timedelta(days=REFERENCE_DAYS)
        result = {
            "status": "outside_presale_window", "options": [], "evidence": [],
            "reference_options": [], "reference_status": "fare_unavailable",
            "missing": [{"category": "intercity", "direction": direction,
                         "status": "outside_presale_window", "date": str(day)}],
        }
        try:
            async with asyncio.timeout(12), RailStdio(self.executable) as client:
                for offset in range(1, REFERENCE_DAYS + 1):
                    sample_day = today + timedelta(days=offset)
                    # A sample window crossing midnight may cover two dates.
                    sample = await query_leg(client.query, origin, destination, sample_day, travelers,
                                             latest_date=last_sample, reference=True, **window)
                    if sample.get("options"):
                        break
                    coverage = sample["coverage"]
                    errors = coverage["fare_errors"] + [item["status"] for item in coverage["unavailable_dates"]
                                                        if item["status"] != "outside_presale_window"]
                    if errors:
                        result["reference_status"] = errors[0]
                else:
                    return result
        except (ProviderError, TimeoutError, OSError, ValueError, KeyError, TypeError, IndexError) as error:
            result["reference_status"] = getattr(
                error, "status", "timeout" if isinstance(error, TimeoutError) else "unavailable")
            return result

        result["reference_status"] = "estimated"
        for index, quote in enumerate(sample["options"], 1):
            option = {**quote, "status": "estimated", "direction": direction,
                      "unit": "person", "planned_date": str(day)}
            ref = evidence("12306", f'{quote["date"]}:{quote["train"]}:{direction}:reference:{index}',
                           option, "estimated")
            result["evidence"].append(ref)
            result["reference_options"].append({**option, "evidence": ref})
        return result

    async def quote(self, request, selected):
        origin, destination = (request.get(key) for key in ("rail_origin_station", "rail_destination_station"))
        if not origin or not destination:
            return {"status": "station_required"}
        origin, destination = (name.strip().removesuffix("站") for name in (origin, destination))
        start, end = (date.fromisoformat(request[key]) for key in ("start_date", "end_date"))
        today = datetime.now(ZONE).date()
        directions = (("outbound", origin, destination, start), ("return", destination, origin, end))
        legs = {name: {"status": "outside_presale_window"} for name, _, _, _ in directions}
        queryable = [(name, a, b, day) for name, a, b, day in directions
                     if today <= day <= today + timedelta(days=14)]
        pending = {name for name, _, _, _ in queryable}
        try:
            if queryable:
                async with asyncio.timeout(12), RailStdio(self.executable) as client:
                    for name, a, b, day in queryable:
                        legs[name] = await query_leg(client.query, a, b, day, request["travelers"])
                        pending.remove(name)
        except (ProviderError, TimeoutError, OSError, ValueError, KeyError, TypeError, IndexError) as error:
            status = getattr(error, "status", "timeout" if isinstance(error, TimeoutError) else "unavailable")
            for name in pending:
                legs[name] = {"status": status}

        costs, sources = [], []
        for name, leg in legs.items():
            if leg["status"] != "verified":
                costs.append({"category": "intercity", "status": "unknown", "direction": name})
                continue
            quotes = []
            for index, option in enumerate(leg["options"], 1):
                ref = evidence("12306", f'{option["date"]}:{option["train"]}:{name}:{index}', option)
                sources.append(ref)
                quotes.append({**option, "evidence": ref})
            legs[name] = {**leg, "options": quotes}
            amount = leg["per_person_fen"]
            costs.append({"category": "intercity", "unit": "person", "status": "verified",
                          "direction": name, "low_fen": amount, "evidence": quotes[0]["evidence"]})
        # An offered rail itinerary needs station-to-activity transfers before it can anchor a plan.
        return {"status": "verified", "transport": {"rail": legs}, "costs": costs, "evidence": sources}
