"""Carry city-specific hotel evidence from tool results into the saved plan."""

from __future__ import annotations

import json
import re

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

_REASONS = {
    "no_results": "No properties returned by the hotel and place searches.",
    "no_suitable_property": "No matching hotel with a verified identity and location was found.",
    "provider_unavailable": "Hotel research was incomplete because a provider was unavailable.",
    "rate_and_availability_unverified": "Properties found; a suitable hotel still needs selection.",
    "offers_returned": "Hotel offers were found; a suitable hotel still needs selection.",
}


def normalize_hotel_locality(value):
    text = re.sub(r"[^a-z0-9]+", " ", str(value).casefold()).strip()
    for alias, canonical in {
        "bangalore": "bengaluru", "rameshwaram": "rameswaram",
        "kanyakumari": "kanniyakumari",
    }.items():
        text = re.sub(rf"\b{alias}\b", canonical, text)
    return text


def current_hotel_research(messages):
    calls = {}
    research = {}
    for message in messages:
        if isinstance(message, HumanMessage):
            calls.clear()
            research.clear()
        elif isinstance(message, AIMessage):
            for call in message.tool_calls:
                if call["name"] == "search_hotels":
                    calls[call["id"]] = call["args"]
        elif isinstance(message, ToolMessage) and message.tool_call_id in calls:
            try:
                result = json.loads(message.content)
            except (ValueError, TypeError):
                continue
            row = result.get("hotel_research") if isinstance(result, dict) else None
            if isinstance(row, dict) and row.get("city"):
                row = dict(row)
                row["properties"] = [
                    {key: place[key] for key in ("name", "place_id", "address") if key in place}
                    for place in result.get("candidates", [])
                    if isinstance(place, dict)
                ]
                research[normalize_hotel_locality(row["city"])] = row
    return research


def unresearched_hotel_cities(messages, plan):
    attempted = set()
    for message in messages:
        if isinstance(message, HumanMessage):
            attempted.clear()
        elif isinstance(message, AIMessage):
            attempted.update(
                normalize_hotel_locality(call["args"].get("city") or "")
                for call in message.tool_calls if call["name"] == "search_hotels"
            )
    cities = set()
    for day in plan.get("day_wise_itinerary") or []:
        if not isinstance(day, dict):
            continue
        for stop in day.get("stops") or []:
            if not isinstance(stop, dict) or stop.get("kind") != "hotel":
                continue
            name = str(stop.get("name") or "")
            if not re.search(r"\b(?:tbd|tbc|to be decided|to be confirmed)\b", name, re.I):
                continue
            city = str(stop.get("city") or day.get("city") or "").strip()
            if not city:
                city = re.sub(
                    r"\b(?:hotel|stay|tbd|tbc|to be decided|to be confirmed|in|at)\b",
                    "", name, flags=re.I,
                ).strip(" ()-,")
            if city and normalize_hotel_locality(city) not in attempted:
                cities.add(city)
    return sorted(cities)


def hotel_search_stalled(messages):
    """True when forcing another hotel search this turn cannot make progress.

    The forced hotel search waits for every placeholder city to be searched, and
    that match is by exact name. A day labelled "Madurai to Kodaikanal" never
    matches a search for "Kodaikanal", so without this the gate re-forced the
    same search on every phase until the turn's liveness budget ran out.

    Two consecutive batches with every provider unavailable also stop it: a
    refusal is not about the city, so another spelling or city fails the same way.
    """
    batches = []
    reasons = {}
    for message in messages:
        if isinstance(message, HumanMessage):
            batches.clear()
        elif isinstance(message, AIMessage):
            calls = {
                call["id"]: normalize_hotel_locality(call["args"].get("city") or "")
                for call in message.tool_calls if call["name"] == "search_hotels"
            }
            if calls:
                batches.append(calls)
        elif isinstance(message, ToolMessage):
            try:
                reasons[message.tool_call_id] = (
                    json.loads(message.content)["hotel_research"]["reason"]
                )
            except (ValueError, TypeError, KeyError):
                continue
    if len(batches) < 2:
        return False
    searched = {city for calls in batches[:-1] for city in calls.values()}
    return set(batches[-1].values()) <= searched or all(
        reasons.get(call_id) == "provider_unavailable"
        for calls in batches[-2:] for call_id in calls
    )


def lodging_concern(stop, plan, day_date=""):
    rows = plan.get("lodging_research")
    rows = rows if isinstance(rows, dict) else {}
    name = str(stop.get("name") or "")
    placeholder = bool(re.search(r"\b(?:tbd|tbc|to be (?:decided|confirmed))\b", name, re.I))
    if not placeholder:
        hotel = next(
            (
                hotel
                for hotel in plan.get("selected_hotels", [])
                if isinstance(hotel, dict) and hotel.get("name") == name
            ),
            {},
        )
        metadata_only = any(
            row.get("reason") == "rate_and_availability_unverified"
            and any(place.get("name") == name for place in row.get("properties", []))
            for row in rows.values()
            if isinstance(row, dict)
        )
        if (
            not stop.get("booked")
            and not hotel.get("booked")
            and (
                metadata_only
                or stop.get("availability_status") == "unverified"
                or hotel.get("availability_status") == "unverified"
            )
        ):
            return "Recommended property; room rate and availability for your dates are unverified."
        return ""
    matches = [
        row
        for city, row in rows.items()
        if isinstance(row, dict)
        and re.search(rf"\b{re.escape(normalize_hotel_locality(city))}\b",
                      normalize_hotel_locality(name))
        and (
            not day_date
            or (str(row.get("checkin") or "") <= day_date <= str(row.get("checkout") or "9999"))
        )
    ]
    if len(matches) != 1:
        return "Hotel TBD: no matching hotel research is recorded for this city and date."
    return "Hotel TBD: " + _REASONS.get(
        matches[0].get("reason"), "The reason for the missing hotel is unverified."
    )
