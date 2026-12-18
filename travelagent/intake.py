"""Validate and merge model-extracted travel requirements."""

from datetime import date
from typing import Any

REQUIRED = ("origin", "destination", "start_date", "end_date", "travelers")


def merge_request(
    current: dict[str, Any], patch: dict[str, Any], today: date
) -> tuple[dict[str, Any], list[str]]:
    allowed = {*REQUIRED, "budget_fen", "budget_kind", "preferences",
               "rail_origin_station", "rail_destination_station", "origin_ambiguous",
               "destination_ambiguous", "budget_scope", "budget_currency"}
    request = {**current, **{key: value for key, value in patch.items() if key in allowed}}
    for city, station in (("origin", "rail_origin_station"), ("destination", "rail_destination_station")):
        flag = city + "_ambiguous"
        if city in patch and flag not in patch:
            request.pop(flag, None)
        if (request.get(flag) is True or (
            city in patch and patch[city] != current.get(city) and station not in patch
        )):
            request.pop(station, None)
    issues = []
    for field in ("origin", "destination"):
        if request.get(field + "_ambiguous") is True:
            issues.append(field + "_ambiguous")
        elif not isinstance(request.get(field), str) or not request[field].strip():
            issues.append(field)
    if type(request.get("travelers")) is not int or request["travelers"] < 1:
        issues.append("travelers")
    dates = {}
    for field in ("start_date", "end_date"):
        try:
            dates[field] = date.fromisoformat(request.get(field, ""))
        except (TypeError, ValueError):
            issues.append(field)
    if len(dates) == 2 and not today <= dates["start_date"] <= dates["end_date"]:
        issues.append("travel_dates")
    issues.extend(merge_budget(request, current, patch))
    return request, issues


def merge_budget(request, current, patch):
    original = current.get("budget_input_fen", current.get("budget_fen"))
    amount = patch.get("budget_fen", original)
    if "budget_fen" in patch and amount != original and "budget_kind" not in patch:
        request.pop("budget_kind", None)
    if request.get("budget_currency", "CNY") != "CNY":
        request.pop("budget_fen", None)
        request.pop("budget_input_fen", None)
        return ["budget_currency"]
    if amount is None:
        if "budget_currency" in request or "budget_scope" in request:
            return ["budget_fen"]
        return []
    issues = []
    scope = request.get("budget_scope", "group")
    if scope not in ("group", "per_person"):
        issues.append("budget_scope")
    if request.get("budget_kind") not in ("hard", "target"):
        issues.append("budget_kind")
    if type(amount) is not int or amount < 0:
        issues.append("budget_fen")
    if "budget_scope" in request:
        request["budget_input_fen"] = amount
    if scope != "group":
        request.pop("budget_fen", None)
        travelers = request.get("travelers")
        if scope == "per_person" and type(amount) is int and amount >= 0 and type(travelers) is int and travelers > 0:
            request["budget_fen"] = amount * travelers
    else:
        request["budget_fen"] = amount
    return issues
