"""Look up a date-specific room quote for the selected hotel."""

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo
from decimal import Decimal, DecimalException

from .adapters import evidence, query_tool
from .mcp import ProviderError


CHAIN_TAGS = ("当地连锁", "国际连锁", "集团连锁")


def hotel_name(name):
    return re.sub(r"[\s()（）\-‐‑–—－]", "", name).casefold()


def hotel_search_price_fen(hotel):
    price = hotel.get("price")
    if not isinstance(price, dict) or price.get("hasPrice") is False or price.get("currency") not in (None, "CNY"):
        return None
    try:
        amount = Decimal(str(price.get("lowestPrice")))
        if amount.is_finite() and amount > 0:
            return int((amount * 100).quantize(Decimal("1")))
    except DecimalException:
        pass
    return None


class RollingGo:
    def __init__(self, query):
        self.query = query

    async def quote(self, request, selected):
        hotels = [item for item in selected if item["category"] == "hotel"]
        if len(hotels) != 1:
            return {"status": "unknown"}
        start, end = (date.fromisoformat(request[key]) for key in ("start_date", "end_date"))
        nights = (end - start).days
        if start < datetime.now(ZoneInfo("Asia/Shanghai")).date() or not 1 <= nights <= 28:
            return {"status": "unsupported_dates"}
        adults = request["travelers"]
        item = hotels[0]
        search = await self.search_hotels(request["destination"], item["name"], str(start), str(end), adults)
        if not search.get("success"):
            return {"status": "unavailable"}
        city = hotel_name(request["destination"])
        name = hotel_name(item["name"]).replace(city, "")
        matches = {hotel["hotelId"]: hotel["name"] for hotel in search.get("hotelInformationList", [])
                   if hotel.get("hotelId") and hotel_name(hotel.get("name", "")).replace(city, "") == name}
        if len(matches) != 1:
            return {"status": "ambiguous" if matches else "unknown"}
        hotel_id, supplier_name = next(iter(matches.items()))
        return await self.quote_hotel(hotel_id, str(start), str(end), adults,
                                      candidate_id=item["id"], hotel_name=supplier_name)

    async def search_hotels(self, city, name, check_in, check_out, adults, *,
                            brands=None, chain_only=False, max_nightly_price_fen=None):
        start, end = date.fromisoformat(check_in), date.fromisoformat(check_out)
        nights = (end - start).days
        if start < datetime.now(ZoneInfo("Asia/Shanghai")).date() or not 1 <= nights <= 28:
            return {"status": "unsupported_dates"}
        query = f"{city} {name}" if name else city
        arguments = {
            "originQuery": query,
            "place": name if name and hotel_name(city) in hotel_name(name) else query,
            "placeType": "酒店" if name else "城市",
            "checkInParam": {"adultCount": adults, "checkInDate": str(start), "stayNights": nights},
            "size": 10,
        }
        filters = {}
        if brands:
            filters["preferredBrands"] = brands
        if max_nightly_price_fen is not None:
            filters["maxPricePerNight"] = max_nightly_price_fen / 100
        if filters:
            arguments["hotelTags"] = filters
        if not chain_only:
            return await query_tool("rollinggo", self.query, "searchHotels", arguments)

        hotels, failed = {}, []
        for tag in CHAIN_TAGS:
            payload = {**arguments, "hotelTags": {**filters, "requiredTags": [tag]}}
            try:
                result = await query_tool("rollinggo", self.query, "searchHotels", payload)
            except (ProviderError, TimeoutError) as error:
                failed.append({"tag": tag, "status": getattr(error, "status", "timeout")})
                continue
            if not result.get("success"):
                failed.append({"tag": tag, "status": result.get("status", "unavailable")})
                continue
            for row in result.get("hotelInformationList") or []:
                if isinstance(row, dict) and row.get("hotelId"):
                    hotel = hotels.setdefault(str(row["hotelId"]), {**row, "matched_chain_tags": []})
                    if tag not in hotel["matched_chain_tags"]:
                        hotel["matched_chain_tags"].append(tag)
        return {
            "success": len(failed) < len(CHAIN_TAGS),
            "hotelInformationList": list(hotels.values()),
            "chain_failures": failed,
            "status": failed[0]["status"] if len(failed) == len(CHAIN_TAGS) else "partial" if failed else "verified",
        }

    async def quote_hotel(self, hotel_id, check_in, check_out, adults, *, rooms=1,
                          candidate_id=None, hotel_name=None):
        start, end = date.fromisoformat(check_in), date.fromisoformat(check_out)
        nights = (end - start).days
        if start < datetime.now(ZoneInfo("Asia/Shanghai")).date() or not 1 <= nights <= 28:
            return {"status": "unsupported_dates"}
        if type(rooms) is not int or rooms != 1 or type(adults) is not int or adults < 1:
            return {"status": "unsupported_occupancy"}
        detail = await query_tool("rollinggo", self.query, "getHotelDetail", {
            "hotelId": hotel_id, "dateParam": {"checkInDate": str(start), "checkOutDate": str(end)},
            "occupancyParam": {"adultCount": adults, "roomCount": rooms},
        })
        if not detail.get("success"):
            return {"status": "unavailable"}
        if (str(detail.get("hotelId")), detail.get("checkIn"), detail.get("checkOut")) != (str(hotel_id), str(start), str(end)):
            return {"status": "quote_mismatch"}
        if detail.get("noMatchingRates"):
            return {"status": "no_inventory"}
        rates = []
        for room in detail.get("roomRatePlans", []):
            capacity = (room.get("roomInfo") or {}).get("maxOccupancy")
            if (type(capacity) is not int or capacity * rooms < adults
                    or room.get("currency") != "CNY" or room.get("isOnRequest") is not False):
                continue
            try:
                amount = Decimal(str(room.get("averagePrice")))
                if not amount.is_finite() or amount <= 0:
                    continue
                total = int((amount * nights * rooms * 100).quantize(Decimal("1")))
            except DecimalException:
                continue
            rates.append((amount, total, room))
        if not rates:
            return {"status": "unknown"}
        quotes = []
        for index, (average, total, room) in enumerate(sorted(rates, key=lambda rate: rate[0]), 1):
            quotes.append(evidence("rollinggo", f"{hotel_id}:rate:{index}", {
                "hotel_id": hotel_id, "hotel_name": hotel_name, "candidate_id": candidate_id,
                "check_in": str(start), "check_out": str(end), "nights": nights,
                "adults": adults, "rooms": rooms, "currency": "CNY", "room_type": room.get("roomName"),
                "average_nightly_price": str(average), "estimated_total_fen": total,
                "cancellation": room.get("cancelPolicy"),
            }, "estimated"))
        chosen = quotes[0]
        total = chosen["data"]["estimated_total_fen"]
        return {"status": "verified", "evidence": quotes, "lodging_quotes": quotes, "costs": [{
            "category": "lodging", "unit": "order", "status": "estimated",
            "low_fen": total, "high_fen": total, "evidence": chosen,
        }]}
