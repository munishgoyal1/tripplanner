"""Pure policy for deterministic trip-agent completion gates."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypeAlias

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from tripplanner.hotel_research import (
    current_hotel_research,
    hotel_search_stalled,
    unresearched_hotel_cities,
)
from tripplanner.tools.request_asks import unmet_asks
from tripplanner.tools.trip_planner import (
    core_planning_completion_gaps,
    planning_completion_gaps,
)
from tripplanner.tools.trip_validation import _day_count_gap

COMPLETION_RESEARCH_TOOLS = frozenset({
    "search_flights_duffel",
    "search_flights",
    "compare_transport_options",
    "search_hotels",
    "search_activities",
    "search_points_of_interest",
    "search_places_with_reviews",
    "nearby_restaurants",
    "get_weather_forecast",
    "check_visa_requirements",
    "find_local_events",
})
# Liveness guards, NOT cost controls, and deliberately not operator-tunable
# config. Spend is bounded by the INR ceiling in cost_ledger.py, which measures
# what a turn actually costs; the agent is free to make whatever calls a quality
# itinerary needs. These three exist only to stop a loop that would otherwise
# never terminate, so they are set far above any legitimate itinerary (a cold
# multi-city build spends roughly 18 tool phases) and should never bind on
# quality. A flow that approaches them is a bug to investigate via the per-trip
# anomaly flag in the operations dashboard, not a budget to retune here.
MAX_TOOL_PHASES_PER_TURN = 200
# Bounds retries of a *failing* update_trip_plan (see the Error: branches below).
# Without it a persistently failing save retries until the turn is killed.
MAX_INITIAL_ITINERARY_UPDATES = 8
# One post-research gap repair, not a budget: this is a product decision about
# not churning a saved itinerary. A second forced rewrite re-shuffled a plan the
# traveller had already seen, so the agent gets one pass to fill gaps with the
# research it has and then finishes with what it has.
MAX_POST_RESEARCH_UPDATES = 1


def saved_itinerary_reply(plan: dict, gaps: Sequence[str]) -> str:
    days = plan.get("day_wise_itinerary") or []
    all_gaps = list(dict.fromkeys([*_day_count_gap(plan), *gaps]))
    lines = [
        (
            "Your trip is saved, but I couldn't finish every step of this request. "
            "Planning has ended; no itinerary work is continuing in the background."
            + (" Open items are listed at the end." if all_gaps else "")
            + " Here is the actual saved itinerary."
        )
        if days
        else "Planning has stopped; no itinerary work is continuing in the background."
    ]
    for day in sorted((row for row in days if isinstance(row, dict)),
                      key=lambda row: str(row.get("day", "")).zfill(3)):
        label = f"Day {day.get('day', '?')}"
        context = " · ".join(str(day[key]) for key in ("date", "city") if day.get(key))
        lines.append(f"\n**{label}{' — ' + context if context else ''}**\n")
        stops = day.get("stops") or []
        if not stops:
            lines.append("No stops saved for this day.")
        for stop in stops:
            if isinstance(stop, dict):
                time = f"{stop['time']} — " if stop.get("time") else ""
                kind = f" ({stop['kind']})" if stop.get("kind") else ""
                lines.append(f"- {time}{stop.get('name') or 'Unnamed stop'}{kind}")
    if not days:
        lines.append("\nNo day-by-day itinerary has been saved.")
    if all_gaps:
        lines.append("\n**Unresolved gaps**\n")
        lines.extend(f"- {gap}" for gap in all_gaps)
    return "\n".join(lines)


ForcedReason: TypeAlias = Literal[
    "tool_phase_budget",
    "new_trip_creation",
    "trip_change_confirmation",
    "origin_correction",
    "hotel_provider_fallback",
    "missing_named_restaurant",
    "persist_or_repair_plan",
    "missing_concrete_hotel",
    "kickoff_answered",
    "awaiting_kickoff_answer",
    "trip_kickoff",
    "model_choice",
    "no_progress",
]


@dataclass(frozen=True)
class CompletionPolicyDecision:
    tool_phases: int
    forced_tool: str | None
    forced_reason: ForcedReason
    requirement: str | None = None
    kickoff_tool: str | None = None
    budget_exhausted: bool = False
    completion_gaps: tuple[str, ...] = ()
    awaiting_kickoff_answer: bool = False
    stopped_for_no_progress: bool = False


_NEW_TRIP_REQUEST_RE = re.compile(
    r"\b(?:plan|create|start|build|organize|organise)\s+"
    r"(?:(?:a|an|the|my|our|new|another|separate|different|\d+|day|days|week|weekend)\s+)*"
    r"(?:trip|vacation|holiday|getaway)\s+(?:to|in)\s+\S",
    re.IGNORECASE,
)
_NEW_TRIP_INTENT_RE = re.compile(
    r"(?:(?:a|an|the|my|our)\s+)*"
    r"(?:new\s+(?:trip|vacation|holiday|getaway)\b|(?:separate|another|different)\s+"
    r"(?:(?!(?:for|of|on|in|to|with|from|this|that|existing|current)\b)\w+\s+){0,3}"
    r"(?:trip|vacation|holiday|getaway)\b)",
    re.IGNORECASE,
)
_TRIP_REQUEST_START_RE = re.compile(
    r"^(?:(?:please|now|instead|actually|ok|okay)[, ]+)*"
    r"(?:(?:can|could|would) you (?:please )?|"
    r"(?:i|we) (?:want|would like|need) (?:you )?to )?"
    r"(?P<action>plan|create|start|build|organize|organise)\b",
    re.IGNORECASE,
)
_ORIGIN_CORRECTION_RE = re.compile(
    r"\b(?:origin|departure city|departing from|flying from)\b",
    re.IGNORECASE,
)
_EXPLICIT_PARTY_RELATION_RE = re.compile(
    r"\b(?:solo|travell?ing alone|couple)\b",
    re.IGNORECASE,
)
_ADULT_COUNT_RE = re.compile(r"\b(\d+)\s*(?:adults?|grown[ -]?ups?)\b", re.IGNORECASE)
_CHILD_COUNT_RE = re.compile(r"\b(\d+)\s*(?:children|child|kids?)\b", re.IGNORECASE)
_EXPLICIT_ORIGIN_RE = re.compile(
    r"\b(?:from|departing from|flying from|travell?ing from)\s+[A-Za-z]",
    re.IGNORECASE,
)
_OWN_ARRIVAL_RE = re.compile(
    r"\b(?:arrang(?:e|ing) (?:my|our) own|make (?:my|our) own way|"
    r"(?:meet|start) (?:you|the trip) there|destination[ -]only)\b",
    re.IGNORECASE,
)
#: A follow-up that changes the whole trip rather than answering a question: how
#: the traveller gets around, who is coming, diet, mobility or pace, or an
#: explicit edit. "We will be driving in my own car" names no trip word, so the
#: planning-intent check let the turn end on an acknowledgement while every day
#: still said "take a taxi".
_TRIP_FACT_RE = re.compile(
    r"\b(?:(?:our|my|own|personal)\s+(?:own\s+)?(?:personal\s+)?(?:car|vehicle|suv)"
    r"|self[- ]?driv(?:e|ing)|(?:we|i)(?:'ll|\s+will|'re|\s+are|'m|\s+am)?\s+(?:be\s+)?driving"
    r"|rent(?:al|ing)?\s+(?:a\s+)?car|no\s+(?:taxis?|cabs?)|public\s+transport"
    r"|by\s+(?:train|bus|car|road)|vegetarian|vegan|jain|wheelchair|elderly|toddler"
    r"|infant|(?:with|have|bringing)\s+(?:our\s+|my\s+)?(?:kids?|children|parents)"
    r"|(?:more\s+)?relaxed\s+pace|slower\s+pace|(?:less|more)\s+packed)\b",
    re.IGNORECASE,
)
_TRIP_EDIT_RE = re.compile(
    r"^(?:(?:please|ok|okay|actually|also|and|now|instead|then)[, ]+)*"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|(?:i|we)\s+(?:want|would like|need)"
    r"\s+(?:you\s+)?to\s+|let'?s\s+)?"
    r"(?:change|replace|swap|remove|drop|skip|add|include|exclude|move|shift|reschedule|"
    r"extend|shorten|switch|update|modify|make)\b",
    re.IGNORECASE,
)
_LODGING_GAP_RE = re.compile(
    r"\b(?:no concrete hotel|hotel tbd|hotel placeholders?|no bookable property|"
    r"no concrete lodging anchor)\b",
    re.IGNORECASE,
)


#: Tools a saved turn ran, restored by chat_store. The graph's tool messages do
#: not survive a turn, so anything deciding across turns must read this too.
RAN_TOOLS_KEY = "ran_tools"


def _latest_user_text(messages: Sequence[BaseMessage]) -> str:
    latest = next(
        (message for message in reversed(messages) if isinstance(message, HumanMessage)),
        None,
    )
    return str(latest.content or "").strip() if latest is not None else ""


def latest_user_states_trip_fact(messages: Sequence[BaseMessage]) -> bool:
    """True when the latest user message gives a fact that holds for the whole trip."""
    return bool(_TRIP_FACT_RE.search(_latest_user_text(messages)))


def latest_user_changes_trip(messages: Sequence[BaseMessage]) -> bool:
    """True when the latest user message gives a trip-wide fact or asks for an edit."""
    text = _latest_user_text(messages)
    return bool(_TRIP_FACT_RE.search(text) or _TRIP_EDIT_RE.search(text))


def trip_wide_change_requirement(active_trip: dict[str, Any]) -> str:
    """What a change to a saved trip owes before the reply."""
    saved_facts = "; ".join(str(item) for item in active_trip.get("trip_constraints") or [])
    return (
        "The user just gave new information or asked for a change to this saved trip. "
        "Apply it trip-wide before replying: re-read every day of the saved itinerary below "
        "and find every stop, transfer, note, insight, day title, day summary, hotel and cost "
        "it affects, not just the first one. Rewrite all of them together and resubmit the "
        "full day_wise_itinerary. Record a trip-only fact in trip_constraints (for example "
        "'Local travel: own car, no taxis') so later checks and views follow it"
        + (f"; already recorded: {saved_facts}" if saved_facts else "")
        + ". Do not only acknowledge it in chat."
    )


def is_flight_followup(messages: Sequence[BaseMessage], active_trip: dict[str, Any]) -> bool:
    if not active_trip.get("day_wise_itinerary"):
        return False
    latest = next((str(m.content) for m in reversed(messages) if isinstance(m, HumanMessage)), "")
    return bool(
        re.search(r"\b(?:flights?|airfare|flying)\b", latest, re.I)
        and not re.search(
            r"\b(?:rebuild|replan|redesign|hotels?|restaurants?|sightseeing|"
            r"new trip|another trip|entire|whole)\b", latest, re.I,
        )
        and not latest_user_starts_new_trip(messages)
        and not latest_user_requests_different_trip(messages, active_trip)
    )


def _tool_call_positions(messages: Sequence[BaseMessage]) -> list[tuple[int, str]]:
    positions: list[tuple[int, str]] = []
    for index, message in enumerate(messages):
        for tool_call in getattr(message, "tool_calls", None) or []:
            name = (
                tool_call.get("name")
                if isinstance(tool_call, dict)
                else getattr(tool_call, "name", None)
            )
            if name:
                positions.append((index, name))
        for name in (getattr(message, "additional_kwargs", None) or {}).get(RAN_TOOLS_KEY) or []:
            if name:
                positions.append((index, str(name)))
    return positions


def current_turn_tool_phases(messages: Sequence[BaseMessage]) -> int:
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    return sum(
        1
        for index, message in enumerate(messages)
        if index > latest_human and bool(getattr(message, "tool_calls", None))
    )


def _tool_result_texts(
    messages: Sequence[BaseMessage],
    tool_name: str,
    *,
    after_index: int = -1,
) -> list[str]:
    call_ids: set[str] = set()
    for index, message in enumerate(messages):
        if index <= after_index:
            continue
        for tool_call in getattr(message, "tool_calls", None) or []:
            name = (
                tool_call.get("name")
                if isinstance(tool_call, dict)
                else getattr(tool_call, "name", None)
            )
            call_id = (
                tool_call.get("id")
                if isinstance(tool_call, dict)
                else getattr(tool_call, "id", None)
            )
            if name == tool_name and call_id:
                call_ids.add(str(call_id))
    return [
        str(message.content or "")
        for message in messages
        if str(getattr(message, "tool_call_id", "")) in call_ids
    ]


def trip_update_requirement(
    messages: Sequence[BaseMessage],
    active_trip: dict[str, Any],
    *,
    has_planning_intent: bool,
) -> str | None:
    positions = _tool_call_positions(messages)
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    created_this_turn = any(
        name == "create_trip_plan" and index > latest_human
        for index, name in positions
    )
    if not active_trip.get("destination"):
        return None
    if not created_this_turn and not has_planning_intent:
        return None

    update_positions = [index for index, name in positions if name == "update_trip_plan"]
    current_updates = [index for index in update_positions if index > latest_human]
    update_results = _tool_result_texts(messages, "update_trip_plan")
    if (
        current_updates
        and len(current_updates) < MAX_INITIAL_ITINERARY_UPDATES
        and update_results
        and update_results[-1].lstrip().startswith("Error:")
    ):
        return (
            "The requested trip change was not saved because update_trip_plan failed: "
            + update_results[-1]
            + " Correct the rejected fields in the full itinerary and call update_trip_plan again before "
            "claiming the itinerary changed."
        )
    if (
        not active_trip.get("day_wise_itinerary")
        # Counting every save in the conversation retired this gate after the
        # second one, so a trip created later was free to end with no itinerary.
        and len(current_updates) < MAX_INITIAL_ITINERARY_UPDATES
    ):
        return (
            "The new trip has no itinerary. Save a complete structured day_wise_itinerary "
            "now, using sensible defaults rather than asking the user to design it. "
            "A prior update may have failed or saved no days, so include the required "
            "updates_json argument with the full itinerary."
        )

    # Research the user already got an answer about belongs to the turn that ran
    # it. Leaving this unscoped made a new request inherit the previous turn's
    # unfinished work and answer the wrong question entirely.
    research_positions = [
        index
        for index, name in positions
        if name in COMPLETION_RESEARCH_TOOLS and index > latest_human
    ]
    if not research_positions:
        return None
    latest_research = max(research_positions)
    updates_after_research = [
        index for index in update_positions if index > latest_research
    ]
    if not updates_after_research:
        if is_flight_followup(messages, active_trip):
            return (
                "Persist the requested flight changes using grounded search results. "
                "Preserve the saved dates, hotels and sightseeing days. Update only flight "
                "selections, origin, flight costs and necessary arrival/departure timing. "
                "If no usable flight was found, report that honestly; do not invent one."
            )
        return (
            "Research is complete but has not been persisted. Save the full enriched "
            "day_wise_itinerary and the strongest real hotel, activities, meals, costs, "
            "and other useful researched choices now."
        )

    gaps = [
        gap for gap in planning_completion_gaps(active_trip)
        if not _LODGING_GAP_RE.search(gap)
    ]
    if gaps and len(updates_after_research) < MAX_POST_RESEARCH_UPDATES:
        return (
            "The saved plan still has completion gaps: "
            + " ".join(gaps)
            + " Use the research already returned to choose sensible defaults, replace "
            "placeholders, and resubmit the full itinerary now."
        )
    return None


def origin_correction_requirement(
    messages: Sequence[BaseMessage], active_trip: dict[str, Any]
) -> str | None:
    if not active_trip.get("destination"):
        return None
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    if latest_human < 0 or not _ORIGIN_CORRECTION_RE.search(
        str(messages[latest_human].content or "")
    ):
        return None
    turn_tools = {
        name for index, name in _tool_call_positions(messages) if index > latest_human
    }
    if "update_trip_plan" in turn_tools:
        return None
    return (
        "The traveller explicitly supplied or corrected the active trip origin. "
        "Call update_trip_plan now with the stated origin and update the itinerary's "
        "outbound and return travel before replying."
    )


def trip_hotel_search_requirement(
    messages: Sequence[BaseMessage],
    active_trip: dict[str, Any],
    *,
    has_planning_intent: bool,
) -> str | None:
    positions = _tool_call_positions(messages)
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    current_turn_names = {
        name for index, name in positions if index > latest_human
    }
    pending_cities = unresearched_hotel_cities(messages, active_trip)
    if "search_hotels" in current_turn_names and (
        not pending_cities or hotel_search_stalled(messages)
    ):
        return None
    if not active_trip.get("destination") or not active_trip.get("day_wise_itinerary"):
        return None
    created_this_turn = "create_trip_plan" in current_turn_names
    if not created_this_turn and not has_planning_intent:
        return None
    hotel_gaps = [
        gap for gap in planning_completion_gaps(active_trip) if _LODGING_GAP_RE.search(gap)
    ]
    if not hotel_gaps:
        return None
    return (
        "The saved itinerary still has no concrete hotel: "
        + " ".join(hotel_gaps)
        + (" Still research these overnight cities: " + ", ".join(pending_cities) + "."
           if pending_cities else "")
        + " Search real hotels for every overnight city in one parallel tool-call batch "
        "so the strongest preference-matched options can be selected by default in the "
        "next full-plan update. Do not defer another city's hotel search to a later turn."
    )


def trip_restaurant_search_requirement(
    messages: Sequence[BaseMessage],
    active_trip: dict[str, Any],
    *,
    has_planning_intent: bool,
) -> str | None:
    positions = _tool_call_positions(messages)
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    current_turn_names = {name for index, name in positions if index > latest_human}
    if "nearby_restaurants" in current_turn_names:
        return None
    if not (
        "create_trip_plan" in current_turn_names
        or (has_planning_intent and "update_trip_plan" in current_turn_names)
    ):
        return None
    restaurant_gaps = [
        gap
        for gap in core_planning_completion_gaps(active_trip)
        if "named restaurant" in gap.lower()
    ]
    if not restaurant_gaps:
        return None
    return (
        "The saved itinerary still has days without concrete named restaurants: "
        + " ".join(restaurant_gaps)
        + " Search nearby restaurants for the affected day locations now, then choose "
        "concrete preference-matched venues and save them as meal stops."
    )


def trip_hotel_fallback_requirement(
    messages: Sequence[BaseMessage],
) -> str | None:
    positions = _tool_call_positions(messages)
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    current_turn_names = {
        name for index, name in positions if index > latest_human
    }
    if "search_hotels" not in current_turn_names:
        return None
    if "search_places_with_reviews" in current_turn_names:
        return None
    results = _tool_result_texts(messages, "search_hotels", after_index=latest_human)
    if not results:
        return None
    failure_markers = (
        "not configured",
        "no hotels found",
        "hotel list error",
        "hotel search error",
    )
    if not all(
        any(marker in result.lower() for marker in failure_markers)
        for result in results
    ):
        return None
    return (
        "The hotel provider returned no usable candidates. Search Google Places for "
        "preference-matched hotels in the destination, using a hotel-specific query. "
        "Use its real names, ratings, review counts, addresses, and place IDs to choose "
        "the strongest sensible default in the next full-plan update."
    )


def latest_user_starts_new_trip(messages: Sequence[BaseMessage]) -> bool:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            request = str(message.content or "").strip()
            action = _TRIP_REQUEST_START_RE.search(request)
            return bool(
                action
                and not re.search(r"\bday[ -]trip\b", request, re.I)
                and _NEW_TRIP_INTENT_RE.match(request[action.end():].strip())
            )
    return False


def latest_user_has_explicit_party(messages: Sequence[BaseMessage]) -> bool:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            text = str(message.content or "")
            if _EXPLICIT_PARTY_RELATION_RE.search(text):
                return True
            adults = _ADULT_COUNT_RE.search(text)
            children = _CHILD_COUNT_RE.search(text)
            if adults and children:
                return int(children.group(1)) > 0 or int(adults.group(1)) == 1
            return False
    return False


def latest_user_has_travel_origin_or_scope(messages: Sequence[BaseMessage]) -> bool:
    """Whether kickoff can use a stated origin, saved home, or self-arranged arrival."""
    latest_request = next(
        (
            str(message.content or "")
            for message in reversed(messages)
            if isinstance(message, HumanMessage)
        ),
        "",
    )
    if _EXPLICIT_ORIGIN_RE.search(latest_request) or _OWN_ARRIVAL_RE.search(latest_request):
        return True

    for result in reversed(_tool_result_texts(messages, "get_travel_preferences")):
        try:
            preferences = json.loads(result)
        except (json.JSONDecodeError, TypeError):
            continue
        profile = preferences.get("profile") if isinstance(preferences, dict) else None
        if isinstance(profile, dict) and (
            str(profile.get("home_city") or "").strip()
            or str(profile.get("home_area") or "").strip()
        ):
            return True
    return False


def latest_user_requests_different_trip(
    messages: Sequence[BaseMessage],
    active_trip: dict[str, Any],
) -> bool:
    """True when the newest message asks to plan somewhere other than the active trip."""
    active_destination = str(active_trip.get("destination") or "").strip()
    if not active_destination:
        return False
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    if latest_human < 0:
        return False
    request = str(messages[latest_human].content or "").strip()
    action = _TRIP_REQUEST_START_RE.search(request)
    if (
        re.search(r"\bday[ -]trip\b", request, re.I)
        or not action
        or not _NEW_TRIP_REQUEST_RE.match(request, action.start("action"))
    ):
        return False
    current_places = re.split(r"[,;/]|\s+(?:and|to)\s+|→|->", active_destination, flags=re.I)
    current_places.extend(
        str(day.get("city") or "")
        for day in (active_trip.get("day_wise_itinerary") or [])
        if isinstance(day, dict)
    )
    return not any(
        re.search(r"(?<!\w)" + re.escape(place.strip()) + r"(?!\w)", request, re.I)
        for place in current_places if place.strip()
    )


def _trip_change_request(messages: Sequence[BaseMessage], active_trip: dict[str, Any]) -> str:
    if latest_user_starts_new_trip(messages) or latest_user_requests_different_trip(
        messages, active_trip
    ):
        return "create"
    request = next((str(m.content) for m in reversed(messages) if isinstance(m, HumanMessage)), "")
    destination = str(active_trip.get("destination") or "").strip()
    if destination and re.search(r"(?<!\w)" + re.escape(destination) + r"(?!\w)", request, re.I):
        return ""
    if re.search(
        r"^(?:please\s+)?(?:switch to|resume|continue|go back to|back to)\b.*\b(?:trip|plan)\b",
        request.strip(), re.I,
    ):
        return "resume"
    return ""


def trip_change_confirmation(messages: Sequence[BaseMessage], active_trip: dict[str, Any]) -> str:
    if (
        current_turn_tool_phases(messages)
        or not active_trip.get("destination")
        or not _trip_change_request(messages, active_trip)
    ):
        return ""
    request = next(str(m.content) for m in reversed(messages) if isinstance(m, HumanMessage))
    return (
        f"Keep working on your current {active_trip['destination']} trip, or leave it saved "
        f"and switch trips for this request: {request.strip()}\n\n"
        "Please reply 'yes, switch trips' to confirm. Until then, I'll keep this trip selected."
    )


def confirmed_trip_change(messages: Sequence[BaseMessage], active_trip: dict[str, Any]) -> str:
    latest = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
    if latest < 2 or not re.fullmatch(
        r"(?:yes(?:,?\s+(?:please|switch trips))?|confirm(?:ed)?|go ahead)[.!]?",
        str(messages[latest].content).strip(), re.I,
    ):
        return ""
    question = messages[latest - 1]
    prior = messages[:latest - 1]
    if not isinstance(question, AIMessage) or question.content != trip_change_confirmation(
        prior, active_trip
    ):
        return ""
    return _trip_change_request(prior, active_trip)


def permits_trip_creation(
    messages: Sequence[BaseMessage], active_trip: dict[str, Any]
) -> bool:
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    if any(
        name == "create_trip_plan" and index > latest_human
        for index, name in _tool_call_positions(messages)
    ):
        return False
    return bool(
        not active_trip.get("destination")
        or confirmed_trip_change(messages, active_trip) == "create"
    )


def trip_departure_notice(
    messages: Sequence[BaseMessage], active_trip: dict[str, Any], *, proposal_only: bool = False
) -> str:
    if proposal_only or not active_trip.get("destination"):
        return ""
    if not permits_trip_creation(messages, active_trip):
        return ""
    destination = str(active_trip["destination"]).strip()
    return (
        f"I'll leave your current {destination} trip saved and move to planning a separate trip "
        "for this new request. You can return to the current trip from the trip selector.\n\n"
    )


def pending_trip_kickoff_answer(messages: Sequence[BaseMessage]) -> bool:
    positions = _tool_call_positions(messages)
    latest_create = max(
        (index for index, name in positions if name == "create_trip_plan"),
        default=-1,
    )
    latest_kickoff = max(
        (
            index
            for index, name in positions
            if name == "request_trip_input" and index > latest_create
        ),
        default=-1,
    )
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    return latest_kickoff >= 0 and latest_human > latest_kickoff


def awaiting_trip_kickoff_answer(messages: Sequence[BaseMessage]) -> bool:
    """True while the prefilled review has been asked and the traveller has not replied."""
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    return any(
        name == "request_trip_input" and index > latest_human
        for index, name in _tool_call_positions(messages)
    )


def trip_kickoff_tool_choice(
    messages: Sequence[BaseMessage],
    active_trip: dict[str, Any],
    *,
    has_planning_intent: bool,
    interactive: bool = False,
) -> str | None:
    # New destinations load preferences and duration advice before creation.
    if active_trip.get("destination") and not permits_trip_creation(messages, active_trip):
        return None

    positions = _tool_call_positions(messages)
    if pending_trip_kickoff_answer(messages):
        return None
    if not has_planning_intent and not confirmed_trip_change(messages, active_trip):
        return None

    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    turn_tools = {name for index, name in positions if index > latest_human}
    if "create_trip_plan" in turn_tools:
        return None
    if "get_travel_preferences" not in turn_tools:
        return "get_travel_preferences"
    if "recommend_trip_duration" not in turn_tools:
        return "recommend_trip_duration"
    # Every mode starts with a draft. Interactive controls refine it afterwards.
    return "create_trip_plan"


def trip_creation_tool_choice(
    messages: Sequence[BaseMessage],
    active_trip: dict[str, Any],
) -> str | None:
    active_destination = str(active_trip.get("destination") or "").strip()
    if not active_destination:
        return None

    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    if latest_human < 0:
        return None
    turn_tools = {
        name for index, name in _tool_call_positions(messages) if index > latest_human
    }
    if "create_trip_plan" in turn_tools:
        return None

    if not permits_trip_creation(messages, active_trip):
        return None
    return "create_trip_plan"


def trip_request_text(messages: Sequence[BaseMessage]) -> str:
    """What the traveller asked for this trip: their words from the turn that created it on.

    Earlier conversation about another trip is excluded; kickoff answers and
    later refinements are included, so a later "skip the flights" is visible.
    """
    positions = _tool_call_positions(messages)
    created = max(
        (index for index, name in positions if name == "create_trip_plan"), default=None
    )
    humans = [index for index, message in enumerate(messages) if isinstance(message, HumanMessage)]
    if not humans:
        return ""
    start = (
        humans[0]
        if created is None
        else max((index for index in humans if index < created), default=humans[0])
    )
    return "\n".join(
        str(messages[index].content) for index in humans if index >= start
    )


def resolve_completion_policy(
    *,
    messages: Sequence[BaseMessage],
    active_trip: dict[str, Any],
    proposal_only: bool,
    has_planning_intent: bool,
    interactive_questions: bool = False,
) -> CompletionPolicyDecision:
    tool_phases = current_turn_tool_phases(messages)
    trip_wide_change = bool(
        active_trip.get("day_wise_itinerary") and latest_user_changes_trip(messages)
    )
    # A change to a saved trip is planning, whatever words it uses, so the same
    # completion checks run after its save as after any other edit.
    has_planning_intent = has_planning_intent or trip_wide_change
    confirmation = trip_change_confirmation(messages, active_trip)
    if confirmation and not proposal_only:
        return CompletionPolicyDecision(
            tool_phases=tool_phases, forced_tool=None,
            forced_reason="trip_change_confirmation", requirement=confirmation,
        )
    positions = _tool_call_positions(messages)
    latest_human = max(
        (index for index, message in enumerate(messages) if isinstance(message, HumanMessage)),
        default=-1,
    )
    current_turn_names = {name for index, name in positions if index > latest_human}
    created_this_turn = "create_trip_plan" in current_turn_names
    updated_this_turn = "update_trip_plan" in current_turn_names
    flight_followup = not created_this_turn and is_flight_followup(messages, active_trip)
    latest_research = max(
        (index for index, name in positions
         if index > latest_human and name in COMPLETION_RESEARCH_TOOLS),
        default=latest_human,
    )
    repair_results = _tool_result_texts(messages, "update_trip_plan", after_index=latest_research)
    stalled = len(repair_results) >= 2 and (
        all("updated (no material changes)" in result for result in repair_results[-2:])
        or (repair_results[-1].startswith("Error:") and repair_results[-1] == repair_results[-2])
    )
    if not proposal_only and stalled:
        return CompletionPolicyDecision(
            tool_phases=tool_phases, forced_tool=None,
            forced_reason="tool_phase_budget" if tool_phases >= MAX_TOOL_PHASES_PER_TURN
            else "no_progress",
            budget_exhausted=tool_phases >= MAX_TOOL_PHASES_PER_TURN,
            stopped_for_no_progress=True,
            completion_gaps=tuple(planning_completion_gaps(active_trip)),
        )
    core_gaps_for_planning_turn = (
        tuple(core_planning_completion_gaps(active_trip))
        + tuple(unmet_asks(trip_request_text(messages), active_trip))
        if (
            not proposal_only
            and not flight_followup
            and (created_this_turn or (has_planning_intent and updated_this_turn))
        )
        else ()
    )
    # Inventory gaps remain visible, but cannot force an endless repair loop after research.
    lodging_attempted = {"search_hotels", "search_places_with_reviews"} <= current_turn_names
    core_gaps_for_planning_turn = tuple(
        gap for gap in core_gaps_for_planning_turn
        if not (lodging_attempted and _LODGING_GAP_RE.search(gap))
        and not (
            not interactive_questions
            and gap.startswith("The trip does not say where it starts from.")
        )
    )
    journey_safety_gap = any(
        gap.startswith(("Arrival day has no explicit", "Departure day has no explicit"))
        or "no matching outbound" in gap
        or "no matching return" in gap
        or "no journey connects them" in gap
        or " minutes before " in gap
        for gap in core_gaps_for_planning_turn
    )
    # Only a refinement of an already persisted itinerary may await an answer.
    if (
        not proposal_only
        and interactive_questions
        and active_trip.get("day_wise_itinerary")
        and awaiting_trip_kickoff_answer(messages)
    ):
        return CompletionPolicyDecision(
            tool_phases=tool_phases,
            forced_tool=None,
            forced_reason="awaiting_kickoff_answer",
            awaiting_kickoff_answer=True,
        )
    if not proposal_only and tool_phases >= MAX_TOOL_PHASES_PER_TURN:
        # A broad multi-city research turn (e.g. two destinations plus "nearby
        # sites") can spend the whole budget on search before ever calling
        # update_trip_plan. Trapping the turn here left the trip with no
        # itinerary at all, narrated in chat but absent from every other pane.
        # Let the still-owed first save through before honoring the cap.
        current_updates = [
            index for index, name in positions
            if name == "update_trip_plan" and index > latest_human
        ]
        can_attempt_completion_repair = (
            (
                created_this_turn
                or (
                    has_planning_intent
                    and active_trip.get("destination")
                    and not latest_user_starts_new_trip(messages)
                    and not latest_user_requests_different_trip(messages, active_trip)
                )
            )
            and len(current_updates) < MAX_INITIAL_ITINERARY_UPDATES
            and (
                not active_trip.get("day_wise_itinerary")
                or bool(core_gaps_for_planning_turn)
            )
        )
        may_continue_past_budget = can_attempt_completion_repair or journey_safety_gap
        if not may_continue_past_budget:
            try:
                gaps = tuple(planning_completion_gaps(active_trip))
            except Exception:
                gaps = ()
            return CompletionPolicyDecision(
                tool_phases=tool_phases,
                forced_tool=None,
                forced_reason="tool_phase_budget",
                budget_exhausted=True,
                completion_gaps=gaps,
            )

    creation_tool = (
        None if proposal_only else trip_creation_tool_choice(messages, active_trip)
    )
    new_trip_flow = not created_this_turn and (
        permits_trip_creation(messages, active_trip)
        or (pending_trip_kickoff_answer(messages) and not active_trip.get("destination"))
    )
    if (
        not proposal_only
        and not new_trip_flow
        and not flight_followup
        and active_trip.get("destination")
        and (not active_trip.get("day_wise_itinerary") or _day_count_gap(active_trip))
        and (created_this_turn or has_planning_intent)
        and len(repair_results) < MAX_INITIAL_ITINERARY_UPDATES
    ):
        requirement = trip_update_requirement(
            messages, active_trip, has_planning_intent=has_planning_intent
        )
        if _day_count_gap(active_trip):
            requirement = (
                "The itinerary must cover the entire trip before further research or a final "
                "reply. " + " ".join(_day_count_gap(active_trip))
                + " Submit every day together in one full structured day_wise_itinerary, "
                "including the outbound and return journeys. Preserve useful saved stops."
            )
        if requirement:
            return CompletionPolicyDecision(
                tool_phases=tool_phases,
                forced_tool="update_trip_plan",
                forced_reason="persist_or_repair_plan",
                requirement=requirement + (
                    " Persist the useful first draft before further provider research. "
                    "Propose cities and experiences from the request and saved preferences; "
                    "label unverified suggestions and unknown travel or hotels as TBD. "
                    "Do not invent prices, reservations, hours or provider availability."
                ),
            )
    hotel_fallback_requirement = (
        None
        if proposal_only or creation_tool or new_trip_flow
        else trip_hotel_fallback_requirement(messages)
    )
    origin_requirement = (
        None
        if proposal_only or creation_tool or new_trip_flow or hotel_fallback_requirement
        else origin_correction_requirement(messages, active_trip)
    )
    update_requirement = (
        None
        if proposal_only or new_trip_flow or hotel_fallback_requirement or origin_requirement
        else trip_update_requirement(
            messages,
            active_trip,
            has_planning_intent=has_planning_intent,
        )
    )
    hotel_evidence = current_hotel_research(messages)
    if (
        not proposal_only and not flight_followup and not new_trip_flow
        and not hotel_fallback_requirement and not origin_requirement
        and not (update_requirement and "Error:" in update_requirement)
        and len(repair_results) < 2
        and any(row.get("properties") for row in hotel_evidence.values())
        and any(_LODGING_GAP_RE.search(gap) for gap in planning_completion_gaps(active_trip))
    ):
        update_requirement = (
            "Hotel research returned real properties. Select the best suitable property for "
            "each researched overnight city in selected_hotels and replace matching Hotel TBD "
            "stops in the full day_wise_itinerary. Use availability_status=unverified when "
            "rates or rooms are not verified. Do not save only research metadata or notes. "
            "If no candidate is suitable, record the specific reason instead of inventing one."
        )
    hotel_search_requirement = (
        None
        if proposal_only or flight_followup
        or (journey_safety_gap and updated_this_turn and not created_this_turn)
        or new_trip_flow
        or hotel_fallback_requirement
        or origin_requirement
        else trip_hotel_search_requirement(
            messages,
            active_trip,
            has_planning_intent=has_planning_intent,
        )
    )
    restaurant_search_requirement = (
        None
        if proposal_only or flight_followup
        or new_trip_flow
        or hotel_fallback_requirement
        or update_requirement
        or hotel_search_requirement
        else trip_restaurant_search_requirement(
            messages,
            active_trip,
            has_planning_intent=has_planning_intent,
        )
    )
    # Only a stated fact is forced straight into a save. An edit such as "add
    # flights from Bangalore" may need research first; it still gets the same
    # completion checks once it saves, through has_planning_intent above.
    if (
        trip_wide_change
        and latest_user_states_trip_fact(messages)
        and not updated_this_turn
        and not created_this_turn
        and not proposal_only
        and not flight_followup
        and not new_trip_flow
        and not creation_tool
        and not hotel_fallback_requirement
        and not origin_requirement
        and not update_requirement
        and not hotel_search_requirement
        and not latest_user_requests_different_trip(messages, active_trip)
    ):
        update_requirement = trip_wide_change_requirement(active_trip)
    non_lodging_core_gaps = tuple(
        gap for gap in core_gaps_for_planning_turn if not _LODGING_GAP_RE.search(gap)
    )
    if (
        non_lodging_core_gaps
        and len(repair_results) < MAX_INITIAL_ITINERARY_UPDATES
        and not hotel_fallback_requirement
        and not origin_requirement
        and not update_requirement
        and not hotel_search_requirement
        and not restaurant_search_requirement
    ):
        update_requirement = (
            "The planning turn cannot end because the saved trip still has core "
            "completion gaps: "
            + " ".join(non_lodging_core_gaps)
            + " Continue planning and call update_trip_plan with a complete corrected "
            "plan. Do not give a final response until these core gaps are resolved. "
            "Weather and other enrichment may remain deferred."
        )
    kickoff_tool = (
        None
        if (
            proposal_only
            or update_requirement
            or hotel_search_requirement
            or restaurant_search_requirement
        )
        else trip_kickoff_tool_choice(
            messages,
            active_trip,
            has_planning_intent=has_planning_intent,
            interactive=interactive_questions,
        )
    )
    kickoff_answered = pending_trip_kickoff_answer(messages) and permits_trip_creation(
        messages, active_trip
    )
    # Load preferences and duration advice before creating a replacement trip.
    if kickoff_tool:
        creation_tool = None
    forced_tool = (
        creation_tool
        if creation_tool
        else "search_places_with_reviews"
        if hotel_fallback_requirement
        else "update_trip_plan"
        if origin_requirement
        else "search_hotels"
        if hotel_search_requirement
        else "update_trip_plan"
        if update_requirement
        else "nearby_restaurants"
        if restaurant_search_requirement
        else "create_trip_plan"
        if kickoff_answered
        else kickoff_tool
    )
    forced_reason: ForcedReason = (
        "new_trip_creation"
        if creation_tool
        else "hotel_provider_fallback"
        if hotel_fallback_requirement
        else "origin_correction"
        if origin_requirement
        else "missing_concrete_hotel"
        if hotel_search_requirement
        else "persist_or_repair_plan"
        if update_requirement
        else "missing_named_restaurant"
        if restaurant_search_requirement
        else "kickoff_answered"
        if kickoff_answered
        else "trip_kickoff"
        if kickoff_tool
        else "model_choice"
    )
    requirement = (
        hotel_fallback_requirement
        or origin_requirement
        or update_requirement
        or hotel_search_requirement
        or restaurant_search_requirement
    )
    return CompletionPolicyDecision(
        tool_phases=tool_phases,
        forced_tool=forced_tool,
        forced_reason=forced_reason,
        requirement=requirement,
        kickoff_tool=kickoff_tool,
        completion_gaps=tuple(planning_completion_gaps(active_trip)) if updated_this_turn else (),
    )
