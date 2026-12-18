"""Calculate group costs from itemized, source-specific quotes."""

from datetime import date


REQUIRED_CATEGORIES = ("intercity", "lodging", "local_transport", "meals", "admission")


def _amount(value):
    return type(value) is int and value >= 0


def summarize_budget(request, costs):
    travelers = request["travelers"]
    nights = (date.fromisoformat(request["end_date"]) -
              date.fromisoformat(request["start_date"])).days
    items = []
    covered = set()
    for cost in costs:
        category = cost["category"]
        optional = bool(cost.get("optional", False))
        if not optional:
            covered.add(category)
        quantity = cost.get("quantity", 1)
        unit = cost.get("unit", "order")
        factor = {"order": 1, "person": travelers, "room_night": nights}.get(unit)
        status = cost.get("status")
        low, high = cost.get("low_fen"), cost.get("high_fen")
        if status == "verified" and high is None:
            high = low
        if (status not in ("verified", "estimated", "user_provided")
                or cost.get("expired") or factor is None or not _amount(quantity)
                or not _amount(low) or not _amount(high) or high < low):
            status, low, high = "unknown", 0, None
        else:
            low, high = low * factor * quantity, high * factor * quantity
        items.append({**cost, "optional": optional, "status": status,
                      "total_low_fen": low, "total_high_fen": high})
    for category in REQUIRED_CATEGORIES:
        if category in covered or (category == "lodging" and nights == 0):
            continue
        items.append({"category": category, "status": "unknown", "optional": False,
                      "total_low_fen": 0, "total_high_fen": None})
    required = [item for item in items if not item["optional"]]
    optional = [item for item in items if item["optional"]]
    lower = sum(item["total_low_fen"] for item in required)
    unknown = any(item["total_high_fen"] is None for item in required)
    upper = None if unknown else sum(item["total_high_fen"] for item in required)
    limit = request.get("budget_fen")
    excess = max(0, lower - limit) if limit is not None else 0
    if limit is None:
        status = "no_budget"
    elif excess:
        status = "over_budget"
    elif unknown:
        status = "unknown"
    elif upper > limit:
        status = "risk"
    elif all(item["status"] == "verified" for item in required):
        status = "verified_within"
    else:
        status = "estimated_within"
    return {
        "status": status, "items": items, "nights": nights, "budget_fen": limit,
        "budget_kind": request.get("budget_kind"), "total_low_fen": lower,
        "total_high_fen": upper, "minimum_excess_fen": excess,
        "per_person_low_fen": lower // travelers,
        "per_person_high_fen": None if upper is None else (upper + travelers - 1) // travelers,
        "optional_low_fen": sum(item["total_low_fen"] for item in optional),
        "optional_high_fen": None if any(item["total_high_fen"] is None for item in optional)
        else sum(item["total_high_fen"] for item in optional),
    }
