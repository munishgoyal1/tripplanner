# Expected Behaviors

This is the authoritative source for externally observable product behavior.
`PRODUCT.md` owns intent and taste, `REQUIREMENTS.md` owns implementation status,
and this document owns what a user action must do. Tests are executable proof of
these rules; they do not replace or silently redefine them.

Report a regression with the behavior ID and only the facts that differ. For
example: `EB-FOCUS-001: Day 2, Jag Mandir, Stop 1; Map and Details did not update.`
That is enough to identify the full expected outcome below.

Change an expected behavior only with owner approval. A behavior change must
update this file and its linked tests in the same commit.

To resolve one behavior ID into its backend and frontend executable proofs, run
`python scripts/dev/test_selection.py --behavior EB-PLAN-001` with the reported
ID. Changed-path selection and publication tiers are documented in
[`development/testing.md`](development/testing.md).

## Assistant planning

### EB-ROAD-001 - One complete self-drive route

For a self-drive itinerary, research each overnight city and select suitable
grounded hotels even when room prices/availability remain unverified. A search
for one city cannot satisfy the other cities. A returned property candidate
requires a bounded selection pass, not a metadata-only save with Hotel TBD.
Known city spelling aliases (Bangalore/Bengaluru, Rameshwaram/Rameswaram,
Kanyakumari/Kanniyakumari) match hotel addresses without accepting other cities.
The same identity is used for research coverage and saved lodging evidence, so
a successful alias search cannot leave the city gate stuck in repeated searches.
Map name/address matching uses those aliases too: Bengaluru is a valid Bangalore
endpoint, and Rameswaram/Kanniyakumari addresses do not hide the selected hotels.
Rejected itinerary errors take priority over hotel-selection nudges. A forced
full-trip repair must submit all days; notes or selections alone cannot satisfy
it. If planning stops at a safety limit, render the actual saved days and gaps
directly, without a model claiming that rejected proposed changes were saved.
When the traveller delegates an optional detour decision, choose one route that
fits dates, pace and party needs. Do not persist competing Option A/B stops or
ambiguous road origins/destinations. Explain excluded detours in notes.

Prepare named place coordinates in their day locality and both road endpoint
cities during the authorized save. Read-only map loads do not buy missing facts.
Every explicit driving leg can include its origin and destination on the map,
including home on return. A missing hotel ends the transfer at its named city;
later sightseeing must not become transfer waypoints. Concrete previous stays
remain the preferred departure anchor. The local 300 km inference cutoff does
not prohibit an explicit drive; chronology and routing evidence still apply.
Automatic repair cannot move an attraction between different day cities, or
between unspecified localities on a multi-city road trip.
Timing settlement uses the validator's hotel duration and keeps checkout on the
departure side of a drive. A return drive precedes home arrival; flight-style
departure ordering must not move home arrival before driving. Removed unresolved
route alternatives are not protected transport commitments to restore later.
Presence checks accept arrival at home after returning, and its map row reuses
the origin-city anchor instead of searching for a business named "City home".
Saved identity annotation uses the same day locality as map preparation. Generic
home-arrival rows replace stale business coordinates with the known origin-city
identity; explicit confirmed place bindings remain authoritative.
Checkout fitting, chronology and feasibility agree on a 10-minute road departure
buffer. A terminal-arrival marker is not another departure needing that buffer.
Forced full repairs receive the actual saved stop list, not only day titles.
Do not fill remaining days with hotels or sightseeing in the traveller's home
city unless requested; use them to balance the return journey.

Proof: `tests/test_roadtrip_completeness.py`, `tests/test_trip_plan.py`,
`tests/test_trip_view_journeys_transfers.py`, `tests/test_trip_guard.py`.

### EB-PROVIDER-001 - Honor explicit LiteAPI-only flight inventory

**Trigger:** Search flights with `TRAVEL_FLIGHT_PROVIDER=liteapi` and receive
no availability or a provider error.

**Expected:** Both flight tools expose unavailable evidence without attempting
Duffel or Amadeus. A missing key remains a configuration error, not permission
to select another inventory source. Other selector modes keep existing fallback.
Explicit LiteAPI uses a separate tool-result cache namespace, so previous legacy
search results cannot satisfy the new selection. Old research is retained.
Saved prices keep their original evidence; indefinite retention is not a hold.

**Proof:** [test_flight_provider_fallback.py](../tests/test_flight_provider_fallback.py)
and cache retention/refresh cases in [test_tools_cache.py](../tests/test_tools_cache.py).

### EB-PLAN-CTX-001 - Resolve follow-ups against the current trip

**Trigger:** Ask any follow-up with a trip selected, including after resuming it
with no earlier tool history in the chat.

**Expected:** Each model call receives fresh active-trip identity, destination,
origin, dates, party, constraints, day/route summaries and selected lodging facts.
Flights, stays, meals, budget, party and date changes, day trips and relative
references all use this context. Explicit current instructions override saved
facts and profile defaults. Read the full plan for details before edits; preserve
unaffected stops and commitments. Arrival/return planning uses both journey edges
and saved dates unless explicitly overridden. Do not re-ask known facts.

Trip creation is unavailable to ordinary follow-ups. Another city name alone,
component edits, hypothetical/negated requests, and old refinement-card answers
do not authorize departure. Ambiguous wording stays in context and may receive a
focused clarification. A clear separate-trip or saved-trip switch request receives
a deterministic confirmation question before any model call or trip mutation.
Only an affirmative reply to that question authorizes departure; unrelated,
negative, qualified and stale replies do not. Creation and resume tools are
withheld for ordinary edits, including flights to/from a newly stated origin.
JSON, SSE and saved transcripts retain the question. After confirmation, new-trip
planning loads preferences and duration advice before one creation. Empty-workspace
planning and proposal-only review do not require this departure confirmation. Unknown indispensable
facts and past saved dates may require clarification; provider facts stay grounded.

Flight-only follow-ups preserve intermediate itinerary days and do not force
hotel, restaurant or attraction research to repair pre-existing gaps. Flights
may adjust arrival/departure timing and transfers. Two no-material-change saves
or identical rejected saves end further tool work with an honest status instead
of an unbounded repair loop.

**Executable proof:**

- [`tests/test_flight_followup.py`](../tests/test_flight_followup.py) exercises flight
  scope, no-progress termination, model tool selection, and persistence preservation.
- [`tests/test_parallel_tools.py`](../tests/test_parallel_tools.py) - `test_trip_agent_receives_fresh_trip_context_without_history` and `test_existing_trip_followups_cannot_create_another_trip` cover fresh context and tool availability across destinations and request types.
- [`tests/test_graph_policy.py`](../tests/test_graph_policy.py) - `test_trip_departure_requires_a_clear_whole_trip_request` covers conservative detection and proposal-only behavior.
- [`tests/test_usage.py`](../tests/test_usage.py) - `test_chat_preserves_trip_departure_notice` covers JSON/SSE notice delivery and transcript persistence. Natural-language compliance still requires a live model check.

### EB-PLAN-001 - Complete a bounded new-trip planning turn

**Trigger:** Start a new trip, with the travel-profile smart-defaults checkbox
either enabled (the default) or disabled.

**Expected:**

- Day N's calendar date is departure plus N minus one. Duplicate day numbers,
  reversed dates and mismatched dates inside the trip window are coherence gaps.
  Closure checks use that canonical date; overnight transport does not shift day labels.
- In every planning mode, build immediately using explicit trip facts first,
  then saved travel-party/family context, preferences and relevant history, then
  sensible editable assumptions. Do not ask to confirm party, days, dates or routine
  preferences. Record assumptions in trip notes and the final summary. Never invent
  an origin: build the destination plan and flag unresolved arrival/return travel.
  Only a fact without which no useful plan is possible merits a blocking question.
  Interactive mode permits optional refinement after the first saved itinerary.
  A stale review cannot block creation or repair of an empty draft. Persist a useful
  initial itinerary before additional provider research. Unknown origin remains TBD;
  destination-only travel requires the user's actual instruction.
- Search hotels and try a place fallback. If neither yields suitable evidence, save
  the useful itinerary with city-specific Hotel TBD anchors, no fabricated selected
  hotel/rate, and a clear final-summary and persistent workspace gap. Missing inventory
  does not trigger an indefinite completion-repair loop or a request to choose a hotel.
  Such a draft is not booking-ready; date, geography and journey-integrity checks remain.
- A missing inventory provider, empty room inventory, or provider failure triggers
  one bounded hotel-specific Places fallback within the hotel search. One suitable
  grounded property is enough for a recommendation; unverified room price,
  occupancy, refundability and date availability remain explicit. Research results
  carry city, dates, status, candidate count and reason into the next saved update.
  Each Hotel TBD shows its matching reason, or explicitly says research is not
  recorded. A city-specific placeholder cannot borrow a name-only hotel in another
  city. Hotel research gaps never extend the completion repair loop.
- A transient model read/protocol failure retries only that model invocation, once.
  Previously executed tools are not replayed. SSE publishes text from successful
  agent responses, discarding failed-attempt fragments while progress and tool
  events continue. Repeated failure preserves the existing interrupted-turn path.
  Request completion and recovery-attempt outcomes are measured independently;
  closing an unfinished SSE response records an interrupted request.
- Submitted party counts and relationship are persisted with the trip, used for
  whole-party budgets and provider occupancy, and shape lodging, pace, transport,
  meal timing, accessibility, and age-appropriate experiences.
- A clear whole-trip request for another destination asks for confirmation before
  the new-trip workflow. Merely naming another place or modifying a component
  stays in the active trip (EB-PLAN-CTX-001).
- The Assistant batches hotel research for every overnight city in one parallel
  tool phase and accepts usable results when another city-specific query fails.
- While planning is active, the top command bar beside the trip selector shows
  the same friendly current phase and overall elapsed time as Assistant, including
  the typical 2–4 minute full-build expectation. It remains visible while answer
  text streams, then reports loading, authoritative completion, or failure. Stop,
  unmount, and active-trip changes clear in-flight status.
- Research is followed by one enriched full-plan persistence pass rather than
  repeated full-itinerary rewrites.
- Present the itinerary once, after planning and the workspace refresh finish.
  Intermediate tool-call prose stays out of the answer; progress remains visible
  and Send remains unavailable until the panes load. The final answer covers every
  saved day in order, then states assumptions and gaps. Missing days take precedence
  over enrichment; a partial two-day save cannot satisfy an eight-day build. A
  stopped run identifies missing days honestly and never implies background
  itinerary completion. Background guide/photo loading does not build missing days.
  New research between saves resets the consecutive no-progress guard; two
  unproductive saves against unchanged evidence still stop the loop. Chronology
  rejection reports cascading earliest times together, avoiding one-stop retries.
  Returning to Planner reuses the workspace response when available and otherwise
  performs a bounded itinerary fetch. A request that never settles leaves the
  loading state after 30 seconds, reports the failure, and offers Retry.
  Bookings/Home return navigation must display a received itinerary under React
  Strict Mode. Seed consumption occurs with committed state updates; repeated
  renders cannot mark an unapplied payload as consumed. Remounts reuse the payload,
  while a subsequent explicit revision still fetches fresh itinerary data.
  Proof: `tests/test_graph_policy.py`, `tests/test_itinerary_completion.py`,
  `tests/test_trip_reliability.py`, `frontend/src/components/ChatPanel.test.tsx`,
  and `frontend/src/components/ItineraryPanel.test.tsx`.
- A planning turn normally uses at most ten tool phases. A first planning turn
  that reaches that semantic budget permits bounded initial repairs for
  journey edges, named meal coverage on substantial days, and positive
  cost evidence when the traveller requested a budget. Lodging gaps after provider
  and place research remain explicit TBDs; they cannot extend the repair loop. Weather and other
  enrichment may remain deferred. Later turns stop at the budget and summarize
  the best persisted itinerary and any unresolved details honestly.
- Unexpected graph recursion exhaustion returns the persisted best-effort plan
  instead of discarding useful side effects behind a generic retry error.
- If a failed turn also cannot persist its interrupted transcript, the client
  warns that trip changes may still have applied instead of hiding the partial-save failure.

**Executable proof:**

- [`tests/test_trip_reliability.py`](../tests/test_trip_reliability.py) - bounded model fault injection, SSE fragment isolation, tool non-replay, hotel evidence, and completion/recovery denominators
- [`tests/test_trip_plan.py`](../tests/test_trip_plan.py) - `test_lodging_research_is_saved_and_city_results_are_merged`
- [`tests/test_parallel_tools.py`](../tests/test_parallel_tools.py) - `test_hotel_fallback_uses_successful_result_from_parallel_batch`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `keeps timely build progress in the top bar until the refreshed itinerary is ready`
- [`frontend/src/components/ChatPanel.test.tsx`](../frontend/src/components/ChatPanel.test.tsx) - `shows immediate and friendly progress while a turn is running`
- [`frontend/src/components/ChatPanel.test.tsx`](../frontend/src/components/ChatPanel.test.tsx) - `keeps progress visible while answer text streams`
- [`tests/test_parallel_tools.py`](../tests/test_parallel_tools.py) - `test_new_trip_does_not_rewrite_incomplete_researched_plan_twice`
- [`tests/test_parallel_tools.py`](../tests/test_parallel_tools.py) - `test_trip_agent_ends_with_summary_at_tool_phase_budget`
- [`tests/test_graph_policy.py`](../tests/test_graph_policy.py) - `test_a_broad_new_trip_must_still_save_before_the_phase_budget_traps_it`
- [`tests/test_graph_policy.py`](../tests/test_graph_policy.py) - `test_weather_can_remain_deferred_when_first_turn_core_plan_is_complete`
- [`tests/test_sse_tool_summary.py`](../tests/test_sse_tool_summary.py) - `test_best_effort_plan_reply_reports_saved_plan_gaps`
- [`tests/test_usage.py`](../tests/test_usage.py) - `test_stream_surfaces_partial_turn_save_failure`
- [`tests/test_chat_turn.py`](../tests/test_chat_turn.py) - JSON/SSE lifecycle conformance for replay, caps, limits, interrupted saves, completion, and destination switches

### EB-PLAN-002 - Recommend a fitting trip shape

**Trigger:** Start a new trip with or without an explicit duration.

**Expected:**

- Preferences load first, then the duration advisor runs before automatic creation.
- Explicit dates or duration remain authoritative. Otherwise creation uses an
  auditable recommendation derived from destination scope, likely matching places,
  daily capacity, desired free time, and learned pace outcomes.
- The recommendation is persisted with the trip. Accidentally sparse full days
  must be rebalanced with meaningful choices or labeled as intentional leisure;
  the planner does not add filler or silently shorten fixed dates.
- Cross-user aggregate insight is ignored unless its cohort and confidence pass
  deterministic privacy gates.

**Executable proof:**

- [`tests/test_planning_intelligence.py`](../tests/test_planning_intelligence.py)
- [`tests/test_trip_kickoff.py`](../tests/test_trip_kickoff.py) - `test_direct_mode_uses_party_defaults_after_duration_advice`
- [`tests/test_trip_persistence.py`](../tests/test_trip_persistence.py) - `test_create_trip_persists_planning_recommendation`

### EB-PLAN-003 - Keep long planning turns visibly active

**Trigger:** Submit a new-trip build, itinerary modification, or planner review.

**Expected:**

- Chat immediately shows a friendly phase, one overall elapsed clock, and a typical
  2–4 minute expectation for full builds. Real tool events produce timely flight,
  hotel, attraction, routing, review, and save updates without exposing tool names.
- The common command bar mirrors current work even when the Assistant pane is hidden.
  After two minutes it still shows the expected range and says not to refresh.
- Planning completion first reports that the refreshed itinerary is loading. A new
  itinerary is declared ready only after the trip view loads and invites inspection.
- Existing-trip changes summarize the refreshed authoritative mutation. Proposal-only
  reviews say the itinerary is unchanged; failed reloads retain the prior view and
  never claim that the new itinerary is ready. A rejected trip mutation receives one
  bounded correction attempt and is never narrated as successfully saved.

**Executable proof:**

- [`frontend/src/components/ChatPanel.test.tsx`](../frontend/src/components/ChatPanel.test.tsx) - `shows immediate and friendly progress while a turn is running`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `keeps timely build progress in the top bar until the refreshed itinerary is ready`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `summarizes an itinerary modification after its refreshed view loads`

### EB-PLAN-004 - Enforce the environment spend ceiling before planning

**Trigger:** Submit a new-trip request or another model-bearing Assistant turn.

**Expected:**

- Every model-bearing turn holds a pessimistic INR estimate against the
  environment-wide daily, ISO-week, and calendar-month spend ceilings before the
  model runs, and that hold is reconciled to measured spend when the turn ends.
  Concurrent turns each consume capacity, so they cannot collectively exceed a
  ceiling that none of them individually breaches.
- Ceilings cover Azure OpenAI and Google Cloud together and are denominated in
  INR. A billable call with no price estimate is charged the rolling P95 for its
  category rather than zero.
- A completed request replay consumes no capacity and is served before the hold
  is taken.
- Reaching any ceiling returns HTTP 429 with a reset time, without invoking the
  model or providers. Saved trips, transcripts, and preferences remain unchanged.
  All three windows reset automatically.
- No per-trip or per-turn call budget constrains a turn. The agent makes whatever
  calls a quality itinerary needs; an unoptimized flow surfaces as a flagged
  anomaly in the owner-only dashboard rather than as a truncated itinerary.
- The owner-only System Health view shows spend against each ceiling, cumulative
  and average cost per trip, and the twenty most recent trips with their cost,
  turn count, and per-provider call breakdown.

**Executable proof:**

- [`tests/test_cost_ledger.py`](../tests/test_cost_ledger.py)
- [`tests/test_release_workflow.py`](../tests/test_release_workflow.py) - `test_the_spend_ceiling_is_identical_in_every_environment`
- [`tests/test_limits_derivation.py`](../tests/test_limits_derivation.py)
- [`frontend/src/ops/OpsDashboard.test.tsx`](../frontend/src/ops/OpsDashboard.test.tsx) - `switches between business and system health insights`

## Public entry

### EB-PUBLIC-001 - Open the public landing route

**Trigger:** Navigate directly to `/`, including after entering the planner workspace.

**Expected:** The public landing experience opens regardless of authentication or
prior visits. Choosing Plan mine or Skip to the app changes the address to
`/planner` while preserving `/` in browser history. Back returns to the landing
experience, and Plan mine carries its request into the Assistant as before. The
legacy `/welcome` and `/welcome/` addresses replace themselves with `/`.

**Executable proof:**

- [`frontend/src/publicEntry/Root.test.tsx`](../frontend/src/publicEntry/Root.test.tsx)

### EB-PUBLIC-002 - Render one internally consistent regional demo

**Trigger:** Open the public entry with a supported display country/region and
currency, or change the display country while the public entry is visible.

**Expected:** The page renders a bundled regional artifact immediately, then may
replace it only with one complete, schema-valid artifact from `/public/demo-run`.
Trip and decisions always come from the same version. Cosmos failure, a missing
manifest, or invalid remote content leaves the bundled artifact visible. Routes,
entities, hotels, and money remain compatible with the selected market; India
starts in Mumbai and contains no London or Portuguese-route entities. A supported
country/region takes precedence over a stale currency during preference changes,
and the matching bundled artifact replaces the prior one immediately. Country
selects the market; the display currency only re-prices that market's money, so
India with USD still shows the Rajasthan run with dollar amounts. Every
regional artifact stores four to six complete days with matching completion
receipts.

**Executable proof:**

- [`tests/test_public_demo.py`](../tests/test_public_demo.py)
- [`frontend/src/publicEntry/PublicEntry.test.tsx`](../frontend/src/publicEntry/PublicEntry.test.tsx)

### EB-PUBLIC-003 - Keep profile and workspace entry actions separate

**Trigger:** Select the profile chip in the public-entry masthead.

**Expected:** The profile chip opens the complete shared Account settings hub
without leaving `/`. Choosing any settings destination, including Travel
Profile, stays on `/`. Entering the planner happens only through Plan mine
or the separate Skip to the app action.

**Executable proof:**

- [`frontend/src/publicEntry/PublicEntry.test.tsx`](../frontend/src/publicEntry/PublicEntry.test.tsx)
- [`frontend/src/components/AccountSettingsController.test.tsx`](../frontend/src/components/AccountSettingsController.test.tsx)

### EB-PUBLIC-004 - Open the planner workspace directly

**Trigger:** Navigate directly to `/planner`, the permanent address of the main
app workspace.

**Expected:** The workspace opens immediately for every visitor without consulting
the saved-trip list. Plan mine and Skip to the app navigate to `/planner`, and
`/planner/` behaves the same as `/planner`. A local audit inspection link also
targets `/planner` and opens its exact record-backed representative trip. If the
record cannot be resolved, the link remains intact for diagnosis instead of
canonicalizing to an empty workspace. When both record and saved-trip IDs are
present, the immutable audit record wins so a stale local copy cannot replace
the evidence that produced the finding.

**Executable proof:**

- [`frontend/src/publicEntry/Root.test.tsx`](../frontend/src/publicEntry/Root.test.tsx)
- [`frontend/inspector/src/report.test.ts`](../frontend/inspector/src/report.test.ts)
- [`tests/test_request_security.py`](../tests/test_request_security.py)

## Planner workspace

### EB-BOOKING-001 - Research, lock, export and report external bookings

**Trigger:** Open Bookings directly from the workspace toolbar, adjust a saved alternative, export
an intention, or record a purchase made through any provider/offline.

**Expected:**

- Opening/reloading reads saved evidence only. Explicit flight/hotel research
  retains the existing intention and exposes refreshed alternatives separately.
- Booking research prefills explicit trip party counts, ages and currency, and
  lets the traveller select the saved flight or stay whose city and dates apply.
  Hotel searches retain matching saved room allocation and nationality. Unknown
  allocation/profile assumptions are visible; missing nationality or child ages
  must be supplied before hotel research. Each child and infant needs one age.
- Whole-party flight and all-night stay caps are independent; known over-cap
  choices fail without a write. Missing fees/party/baggage/freshness/currency remain
  unverified. Same-property room variants are not collapsed into one product.
- Before saving, show before/after product, price, terms, affected day schedule,
  category totals and conflicts. Stale/cross-trip commands are rejected atomically.
- Lock creates a reversible intention, never a booking or price hold. Changes to
  relevant context require review. A link click never records a purchase.
- Packet formats carry trip/revision, selected versus proposed items, alternatives,
  source/expiry and provider handoff gaps. Unknown links are copyable checklists;
  product-page links make no exact-rate guarantee. Exports omit private references.
- Actual reports update existing units, preserve intended versus actual, accept
  unknown paid amounts without inventing zero, and reject duplicate confirmations.
  Old coordinates and product-specific terms cannot masquerade as the new product.
  Timing/cost mismatches are previewed and retained as review warnings.
- Reported hotel dates reconcile linked overnight anchors. Uncovered nights show
  Hotel TBD without stale booking/place identity; checkout covers the morning,
  not that night's lodging. Maps cannot close a route back to an uncovered stay.
  Extensions may restore that booking's unresolved anchors; unrelated stays,
  including repeat visits to the same property, remain intact and require review.
- Search defaults, quote occupancy checks and price totals share explicit party
  counts. Decimal ages never add passengers; unknown headcounts remain unverified.
- Keyboard confirmation and a 320px layout retain the same review step as desktop.

**Executable proof:**

- [`tests/test_booking_intent.py`](../tests/test_booking_intent.py)
- [`tests/test_calendar_booking_reconcile.py`](../tests/test_calendar_booking_reconcile.py)
- [`frontend/src/components/BookingPage.test.tsx`](../frontend/src/components/BookingPage.test.tsx)
- [`frontend/e2e/booking-intent.spec.ts`](../frontend/e2e/booking-intent.spec.ts)

Live account/redirect continuity and native device parity are not established by
mocked provider tests or Chromium mobile-width checks.

### EB-DEAL-001 - Compare and recheck exact finalized-trip offers

**Trigger:** Open a trip whose persisted decisions contain equivalent provider
offers, or a finalized unbooked trip whose recorded quote has expired.

**Expected:**

- Offers compare only when provider-neutral room/rate or flight-itinerary identity
  matches and all mandatory costs are known. Unknown fees suppress savings claims.
- A consented portal benefit applies only from numeric public terms and returns
  program/card labels plus the terms link; card numbers are never consumed or shown.
- Expired quotes for finalized unbooked items appear as explicit recheck work.
  Rendering performs no provider request. Selecting Recheck prices verifies an
  exact flight offer or re-searches a stay only with its original occupancy,
  nationality, dates, property, room, board, and refundability context.
- Recheck results report movement or unavailability, refresh quote provenance,
  and never replace the selected item. A stale client revision is rejected.
- Grounded forecast heat/rain and structured place or activity-provider duration
  evidence may add advisory effort notes. Missing evidence remains silent and
  effort never blocks.

**Executable proof:**

- [`tests/test_trip_cost_ledger.py`](../tests/test_trip_cost_ledger.py)
- [`tests/test_price_recheck.py`](../tests/test_price_recheck.py)
- [`tests/test_trip_guard.py`](../tests/test_trip_guard.py)
- [`tests/test_trip_view_verification_freshness.py`](../tests/test_trip_view_verification_freshness.py)
- [`frontend/src/components/TripSnapshot.test.tsx`](../frontend/src/components/TripSnapshot.test.tsx)

### EB-VERIFY-001 - Recheck itinerary place facts

**Trigger:** Expand Plan checks and select Recheck place facts.

**Expected:**

- The planner force-refreshes each unique hotel, attraction, and meal through the
  configured structured place provider, with bounded parallelism, and rebuilds
  the verification certificate from the refreshed cache.
- A successful check stores only stable place identity, operating status, and
  regular weekly hours. It reports material differences from the prior check;
  ratings, reviews, photos, and transient open-now state never appear as changes.
- One unavailable place does not abort the trip check or erase previously known
  facts. The certificate names places it could not refresh and says the last
  known facts were retained.
- When fresh web search is configured, the same explicit action performs one
  bounded search for seasonal, renovation, rehabilitation, or unusual closure
  notices. A result is shown only when it names an itinerary place and includes
  closure language. It remains a source-linked advisory and never becomes a
  deterministic contradiction or silently changes the itinerary.
- No provider refresh runs merely because the certificate rendered. Older trips
  without freshness snapshots remain readable and show no fabricated checked time.

**Executable proof:**

- [`tests/test_trip_freshness.py`](../tests/test_trip_freshness.py)
- [`tests/test_places_cache.py`](../tests/test_places_cache.py) - `test_refresh_details_preserves_known_facts_when_lookup_fails`
- [`frontend/src/components/TripVerificationCard.test.tsx`](../frontend/src/components/TripVerificationCard.test.tsx)

### EB-COST-001 - Authorize paid provider access only for approved flows

**Trigger:** Any server code attempts a paid Google Places, Routes, Static Maps,
or configured route-provider request.

**Expected:**

- Paid network access is denied by default. Credentials and capability flags do
  not authorize a call by themselves.
- A real HTTP user interaction or interactive CLI turn receives one named,
  shared `user_interaction` scope. Parallel work consumes the same per-turn
  Places ceilings.
- Corpus generation explicitly identifies a `corpus_generation` scope and still
  obeys its separate INR run and cumulative caps.
- Audits, tests (including HTTP `TestClient` requests), issue validation, stored-data rendering, and arbitrary
  background work receive no paid scope. Audit rendering uses only persisted
  facts, including coordinates, and cannot grant itself access by calling a
  reusable view builder.
- Known billable Google hosts are checked again in the shared HTTP runtime, so a
  new call site that omits its local gate is rejected before network access.
- Successful paid responses are cached at the lowest shared provider boundary,
  and cache lookup happens before paid-call budget consumption. Fresh cache hits
  consume neither provider quota nor the turn's allowance. Transient errors and
  empty provider results are not stored as successful responses.
- Cost settlement prices Tavily search by depth (basic $0.009, advanced or
  missing depth $0.018 including a 12.5% buffer over PAYG). Public Open-Meteo
  forecast, geocoding and archive hosts are nonbillable; customer hosts and
  unknown paid operations retain the unknown-cost fallback. These known calls
  must not turn a sub-rupee lookup into a whole-interaction INR 40/120 charge.
  The daily ceiling and concurrent reservations remain enforced. Google global
  list estimates and Azure token estimates remain conservative gross usage
  estimates, not invoices or estimates net of shared free monthly allowances.
- When Google Maps Platform refuses the key or project (401/403) four times in a
  row, further calls fail immediately during the breaker cooldown. Planning
  continues with places unverified and hotels TBD instead of waiting for quota.

**Executable proof:**

- [`tests/test_places_budget.py`](../tests/test_places_budget.py)
- [`tests/test_outbound_runtime.py`](../tests/test_outbound_runtime.py) - `test_request_denies_unscoped_paid_provider_before_network`
- [`tests/test_place_hours.py`](../tests/test_place_hours.py) - `test_check_place_hours_denies_unscoped_provider_call`
- [`tests/test_routing.py`](../tests/test_routing.py) - `test_google_routes_denies_unscoped_provider_call`
- [`tests/test_itinerary_export.py`](../tests/test_itinerary_export.py) - `test_static_maps_denies_unscoped_provider_call`
- [`tests/test_google_places_cache.py`](../tests/test_google_places_cache.py)
- [`tests/test_trip_view_api.py`](../tests/test_trip_view_api.py) - `test_corpus_header_selects_budgeted_provider_scope`
- [`tests/test_validation_harness.py`](../tests/test_validation_harness.py) - stored-fact render coverage

### EB-COST-002 - Fit one local trip burst before pacing overlapping work

**Trigger:** A local trip builds and warms its itinerary and destination guide.

**Expected:** A fresh quota window admits a representative burst of 80 Text
Search and 112 Photo Media calls without an application pacing wait. The local
limits are 90 and 120 calls/minute respectively; a second such burst in the
same window waits. Existing daily quotas, spend admission, and alert sensitivity
remain enforced. Canary and production retain their previous minute limits.
This capacity target does not guarantee unbounded itineraries or isolate one
trip from other processes sharing the Google project.

**Executable proof:**

- [`tests/test_places_cache.py`](../tests/test_places_cache.py) - `test_local_single_trip_burst_fits_but_overlap_waits`
- [`tests/test_limits_derivation.py`](../tests/test_limits_derivation.py) - `test_local_burst_tuning_preserves_other_environments_and_daily_limits`

### EB-OPS-001 - Inspect interaction cost and provider flow without trip content

**Trigger:** The verified owner opens API & Cost, selects a date range, or expands
a new-trip or trip-update row.

**Expected:** The selected inclusive range governs the full cost view. Creation and
update sections show cumulative and average known provider estimates, named trip totals,
and expandable interactions with provider/operation components. Service totals and
provider-versus-cache share use measured calls; cache savings remain estimates, cache
hits exclude other avoided calls, unknown-price calls remain visible, and shared Azure
infrastructure remains unallocated. System Health reports cache effectiveness by dataset.
Each interaction retains ordered content-free tool, provider, HTTP, cache, and storage
events under the same request ID. Local study-file failures never fail the interaction,
and hosted environments do not write local study artifacts.

**Executable proof:**

- [`tests/test_provider_usage.py`](../tests/test_provider_usage.py)
- [`tests/test_interaction_telemetry.py`](../tests/test_interaction_telemetry.py)
- [`tests/test_outbound_runtime.py`](../tests/test_outbound_runtime.py)
- [`frontend/src/api.test.ts`](../frontend/src/api.test.ts)
- [`frontend/src/ops/OpsDashboard.test.tsx`](../frontend/src/ops/OpsDashboard.test.tsx)

### EB-OPS-002 - Inspect current infrastructure, business activity, and trip interactions

**Trigger:** The verified owner opens or refreshes Operations, changes its inclusive
date range, or selects Business, Trips, or Infra.

**Expected:** Business reports durable consented unique visitors and page counts for
Welcome, Planner, and Operations, plus new trips, existing-trip updates, and chat turns
in the selected period. Trips shows one row for every persisted user trip with the
user ID, itinerary title, exact requested destination, first-build duration when it was
recorded, total iterations and chat turns, feedback, and last update. Infra queries the
latest Cosmos collection record counts during refresh and displays only an explicit
allowlist of selected runtime, data, AI, maps, analytics, cache, and provider settings;
keys, secrets, connection strings, and transcript content are never included.

**Executable proof:**

- [`tests/test_operations_reporting.py`](../tests/test_operations_reporting.py)
- [`tests/test_ops_infra.py`](../tests/test_ops_infra.py)
- [`tests/test_ops_dashboard.py`](../tests/test_ops_dashboard.py)
- [`frontend/src/analytics.test.ts`](../frontend/src/analytics.test.ts)
- [`frontend/src/ops/OpsDashboard.test.tsx`](../frontend/src/ops/OpsDashboard.test.tsx)

### EB-OPS-003 - Review offline trip evaluations without spending on providers

**Trigger:** The verified owner opens `/evals` directly or from the Evals link in the
Operations header, then selects Findings, LLM judge, Deterministic audit or Efficiency.

**Expected:** The page reads one committed report produced by
`scripts/dev/owner_evals.py` and never plans a trip or calls Google, Azure or any other
provider. Findings list ranked business-logic defects with evidence, impact, proposed
fix and prevalence. LLM judge shows every judged corpus trip against rubric
`itinerary-v1` as a score matrix, lowest overall first, and a selected row reveals the
original request plus each dimension's rationale and cited evidence; every citation
passed `evals.judge.validate` when the report was built. Deterministic audit shows
whole-corpus business-logic probes, the place-resolution identity rate, and the audit's
rules and largest finding groups when an audit was included. Anyone other than the
owner receives the same 404 as Operations, and the route is absent from the OpenAPI
schema. A missing or unreadable report renders empty sections, not an error.

**Executable proof:**

- [`tests/test_ops_dashboard.py`](../tests/test_ops_dashboard.py)
- [`tests/test_eval_probes.py`](../tests/test_eval_probes.py)
- [`frontend/src/ops/EvalsDashboard.test.tsx`](../frontend/src/ops/EvalsDashboard.test.tsx)

### EB-FEEDBACK-001 - Record lightweight trip feedback

**Trigger:** With an active trip, select the toolbar thumbs-up or thumbs-down action,
or open Rate and add optional stars or a comment.

**Expected:** One thumb tap is a complete saved submission. Stars and a comment may
amend that submission while its popover remains open. A later thumb tap creates another
append-only submission, and the quiet sent count never blocks repeat feedback. Desktop
keeps the compact control in the workspace toolbar; mobile keeps the thumbs pair directly
reachable without covering trip content. Deleting a trip deletes its feedback.

**Executable proof:**

- [`tests/test_trip_feedback.py`](../tests/test_trip_feedback.py)
- [`frontend/src/components/TripFeedbackControl.test.tsx`](../frontend/src/components/TripFeedbackControl.test.tsx)

### EB-STARTUP-001 - Show progress before planner code and data are ready

**Trigger:** Open `/planner`, including immediately after restarting local development.

**Expected:** The initial HTML shows an accessible startup status before React or
trip data arrives. Optional Google Fonts CSS does not block rendering. Route code
loads on demand: opening the planner does not import the public landing page or
operations dashboard. The route-loading fallback stays visible until the workspace
mounts, then the existing per-pane data-loading states take over. Vite warms the
entry and planner modules on startup to reduce cold transformation work.
This does not establish a fixed backend response-time guarantee.

**Executable proof:** `frontend/src/publicEntry/Root.startup.test.tsx` and
`frontend/src/publicEntry/Root.test.tsx`.

### EB-WORKSPACE-001 - Arrange visible desktop panes freely

**Trigger:** Toggle Itinerary, Map, Details, or Assistant from the desktop
command bar, use a pane-local Hide action, or resize a separator.

**Expected:** Every pane is independently visible or hidden, including an
all-hidden workspace. The command bar remains available to restore any pane, and
the chosen combination persists locally across reloads. Visible docked panes may
grow to all space not reserved for the minimum usable widths of visible siblings;
there is no separate maximum-width cap. Separators appear only between panes that
are currently shown and expose their actual adjustable range to assistive input.

**Executable proof:**

- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `lets panes use available width and allows every pane to be hidden and restored`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `supports every desktop pane visibility combination`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `docks Assistant as a bottom row that expands over the workspace`

### EB-WORKSPACE-002 - Keep expanded Assistant inside the viewport

**Trigger:** Expand the desktop Assistant, including when a new-trip request opens
the structured quick-setup card.

**Expected:** The composer remains at the bottom of the browser viewport, the
conversation fills the available area above it, and overflow scrolls inside the
transcript. No unused document area appears below the Assistant. User and Assistant
turns show their times; completed Assistant turns also show end-to-end response duration,
including after reload, trip switching, or guest-data import.

**Executable proof:**

- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `docks Assistant as a bottom row that expands over the workspace`
- [`frontend/src/components/ChatPanel.test.tsx`](../frontend/src/components/ChatPanel.test.tsx) - `renders persisted timestamp and duration from chat history`

### EB-TRIPS-001 - Delete selected saved trips

**Trigger:** Open the saved-trip menu, choose Delete trips, select one or more
trips, and confirm deletion.

**Expected:** Delete mode shows one checkbox per saved trip, Select all/Clear all,
the selected count, Cancel, and a count-aware delete action. Selecting one trip
deletes only that trip; selecting every trip offers Delete all. One confirmation
covers the selected set, each deleted trip also loses its related chat history,
and the workspace refreshes after the operation. Outside delete mode, selecting
a trip continues to switch to it.

**Executable proof:**

- [`frontend/src/components/TripSwitcher.test.tsx`](../frontend/src/components/TripSwitcher.test.tsx) - `deletes only the checked trip`
- [`frontend/src/components/TripSwitcher.test.tsx`](../frontend/src/components/TripSwitcher.test.tsx) - `selects and deletes all saved trips`

### EB-FOCUS-001 - Focus one itinerary occurrence

**Trigger:** Select a place stop in Itinerary, or invoke its Map action. The
identity is kind, place name, day, and stop position. For example, selecting
Jag Mandir at Day 2, Stop 1 identifies that occurrence rather than merely every
place named Jag Mandir. Transport terminal rows and markers invoke exact focus
and open the terminal as an inspectable place.

**Expected:**

- Map opens, selects the marker for that exact occurrence, and zooms to level 15.
- Details opens and shows that place, including itinerary-only places not already
  in the selected-place collection. Unfocused trip rendering uses cached metadata
  and at most one thumbnail per place; it does not fetch reviews. Exact focus may
  fetch one cached review-details result for the inspected place.
- Airport, railway-station, bus-stand, and other enriched terminal focus pans and
  zooms to the requested day occurrence at level 15 and opens Details with
  available Places photos, rating, reviews, address, summary, and website. The
  itinerary alias remains the focus identity when it differs from the
  provider-canonical terminal name.
- Timed train and bus journeys expose departure terminal, travel leg, and arrival
  terminal rows. Departure rows include configurable boarding buffers; terminal
  rows remain operational and non-bookable. Their timing labels identify railway
  stations and bus stands rather than describing every departure as an airport arrival.
- Itinerary, Map, and Details retain the same day and stop after the view refresh.
- Repeating the same action reapplies focus after manual map movement or filtering.
- A failed refresh leaves the previous usable view in place and reports the error.

**Executable proof:**

- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `keeps an itinerary-only stop focused in its map occurrence and details after refresh`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `preserves the itinerary day when focusing a repeated hotel`
- [`frontend/src/api.test.ts`](../frontend/src/api.test.ts) - `sends the exact itinerary occurrence with place focus`
- [`tests/test_trip_view_api.py`](../tests/test_trip_view_api.py) - `test_trip_view_preserves_exact_itinerary_occurrence`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `uses the requested occurrence day for a repeated hotel`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `zooms an airport like any exact itinerary stop`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `opens rich inspection for rail and bus terminal markers`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `opens airport details and keeps its exact map occurrence focused`
- [`tests/test_trip_view_places_gallery.py`](../tests/test_trip_view_places_gallery.py) - `test_airport_focus_exposes_place_details_and_terminal_occurrence`
- [`tests/test_trip_view_map_focus.py`](../tests/test_trip_view_map_focus.py) - `test_map_view_connects_flight_airports_to_destination_stay`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_timed_surface_transport_adds_terminal_buffer_stops`
- [`tests/test_trip_view_places_gallery.py`](../tests/test_trip_view_places_gallery.py) - `test_focus_zooms_single_item`
- [`tests/test_trip_view_places_gallery.py`](../tests/test_trip_view_places_gallery.py) - `test_unfocused_view_skips_reviews_and_limits_photos`
- [`tests/test_trip_view_places_gallery.py`](../tests/test_trip_view_places_gallery.py) - `test_focused_view_fetches_reviews_once`

### EB-FOCUS-002 - Focus a day or the whole trip

**Trigger:** Select a day scope or All days from the shared workspace day row.

**Expected:** Day focus clears exact-place focus and aligns Itinerary to that day
summary. The map details tile changes from any previously selected place to the
day title/destination with schedule and route context. Ordinary days fit their complete circuit. Transfer days keep the full
ordered inter-city geometry visible but fit the useful destination-local circuit,
or the origin-local circuit when no substantive destination stop remains. All
road-transfer days retain the full origin-to-destination drive in day focus so
the starting city or saved home area, on-route scenic or meal waypoints, and
destination stay remain visible. Every waypoint connector retains the same
dotted Drive treatment rather than reverting to a local taxi leg. Drive, car,
private-car, road-journey, and road-transfer labels with directional
endpoints all normalize to the same clickable route action; display wording
must not determine whether the route works. Grounded `distance_km` and
`duration_min` values are persisted on the transfer stop and remain authoritative
in Itinerary and Map; a waypoint route allocates those exact totals across its
ordered drive legs instead of replacing them with straight-line estimates. All
days clears exact-place and day focus, fits all circuits and dotted flight arcs
between every airport pair, aligns Itinerary to the trip summary, and marks Trip
Snapshot as selected. The selected day summary receives the same exclusive
aggregate-selection treatment. Trip Snapshot itself invokes All days. Neither
action requests place Details. A newly created or selected trip always starts in
All days even when its day numbers overlap the previously viewed trip. Ordinary
content refreshes preserve a deliberate day selection. Focus controls paint
before map overlays are reconstructed, and rapid focus changes discard
superseded queued redraws so the latest requested item, day, route, or All days
scope wins.

Selecting an inter-city flight or transport row is a route action rather than
place focus. A first-class Drive or Bus journey opens Map on its own stable road circuit and
frames only that circuit's ordered source, intermediate stops, destination,
legs, and authoritative route metrics. Scenic and meal waypoints receive distinct
route markers, and the selected-route context summarizes those breaks plus total
time and distance. Destination-local activities after arrival/check-in and other
unrelated stops or legs from the same
day remain outside the focused circuit. Legacy transport rows without a circuit
identity continue to frame the full ordered day route. Neither action opens
place Details or replaces destination-local framing for ordinary day-header
focus.

**Executable proof:**

- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `gives a map day chip the same aggregate circuit focus as an itinerary day header`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `shows all circuits and returns itinerary focus to the trip summary`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `maps a Trip Snapshot click to the shared All days focus`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `restores All days after an externally focused day`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `defers and cancels superseded overlay redraws`

### EB-DURATION-001 - Add or reduce a trip day

**Trigger:** Choose Add a day or Reduce a day beside the itinerary's Day by day
heading, optionally select `Replan the whole itinerary`, and apply the change.

**Expected:** The Assistant immediately performs one coherent trip update without
asking a follow-up question. With the option unchecked, existing days remain stable
where practical; the return date, relevant hotel stay, departure/return transport,
and day summaries move by one day, and stops move only to ease or preserve a sensible
schedule. With the option checked, the planner may redistribute the complete itinerary
over the new duration. Reduce a day is unavailable for a one-day itinerary.

**Executable proof:**

- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `offers minimal day changes by default and an explicit whole-trip replan`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `sends coherent add and reduce day requests through the Assistant`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `defaults a newly selected trip to All days even when its day numbers overlap`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `marks the focused day circuit as selected`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `uses Trip Snapshot as the selected All days map control`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `frames an itinerary day circuit without converting it into place focus`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `frames the complete inter-city route without opening place details`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `fits every endpoint in the requested inter-city route`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `fits only the ordered points in the requested drive circuit`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `summarizes a focused road circuit and its useful breaks`
- [`frontend/src/components/map/overlaySync.test.ts`](../frontend/src/components/map/overlaySync.test.ts) - `renders only the selected drive circuit pins, legs, and labels`
- [`frontend/src/components/map/overlaySync.test.ts`](../frontend/src/components/map/overlaySync.test.ts) - `renders a selected bus road circuit from its own ordered breaks`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `derives aggregate day context instead of a stale place selection`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `draws all flight arcs and focuses a repeated airport alias on its requested day`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `routes legacy drive and toy-train rows to the complete day route`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `forwards a first-class drive circuit when its travel row is clicked`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_drive_labels_share_transport_normalization_and_route_endpoints`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_northeast_drives_keep_waypoints_and_hotels_in_map_circuits`

### EB-ITIN-001 - Read a multi-city transition day chronologically

**Trigger:** View an itinerary day that checks out from one hotel, travels to
another city, and checks in at a different hotel.

**Expected:** Check out, every journey stop, destination check-in, and remaining
destination plans appear once in one ordered transition spine. The two hotels
remain distinct `H1` and `H2` endpoints. A repeated return to the destination
hotel, including harmless locality spelling, abbreviated property names, and
generic Hotel/Resort variants,
shares one `H`
identity and appears after the final plan as a compact chronological endpoint carrying
its incoming travel and return time, without duplicating stay controls or hotel
details. When a persisted transfer day omits its origin stay, the prior day's
active hotel is its first endpoint. Mode metadata such as `car` normalizes the
saved leg into a clickable inter-city route even without a model-authored `Drive:`
prefix. Hotel identity resolution precedes fuzzy partial-name matching, so an
aliased stay remains both endpoints of an ordinary day's map circuit even when
other selected hotels share generic name fragments. The itinerary does not pair the hotels as cards or split the day into
Journey and After check-in sections.

**Executable proof:**

- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `shows a multi-city transfer as one chronological spine without changing stop identity`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `keeps the hotel return endpoint independently addressable`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `treats a trailing hotel locality as the same stay`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_timed_road_transfer_estimates_destination_hotel_check_in`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_road_transfer_estimates_duration_arrival_and_hotel_check_in`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_road_transfer_without_checkout_estimates_duration_but_not_check_in`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_untimed_road_transfer_does_not_invent_hotel_check_in`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_transfer_day_starts_from_prior_rameswaram_hotel`

### EB-ITIN-002 - Use conservative local transfer modes

**Trigger:** Estimate a local route from straight-line distance without verified
public-transit evidence.

**Expected:** Legs up to 1.5 km may be shown as Walk. A 3 km leg is shown as Taxi,
and Metro is never inferred from distance alone. A longer leg never takes less
time than a shorter one: each mode band starts at the previous band's upper-edge
duration, so a 1.6 km taxi shows 20 min (the 1.5 km walk), not 4. The validator
and the trip rebalance share this estimate, so a tidy clustered day is never
traded apart to "save" travel.

**Executable proof:**

- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_a_longer_local_hop_never_takes_less_time`
- [`tests/test_trip_rebalance.py`](../tests/test_trip_rebalance.py) - `test_it_leaves_a_good_plan_alone`

- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_local_route_uses_taxi_for_three_kilometres`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_local_route_keeps_short_walks_walkable`
- [`tests/test_trip_view_verification_freshness.py`](../tests/test_trip_view_verification_freshness.py) - `test_local_route_does_not_invent_unverified_metro_service`

### EB-ITIN-003 - Do not invent a hotel return without an outing

**Trigger:** View an itinerary day whose only planned stop is the hotel.

**Expected:** The hotel appears once as a `Stay` row. The day does not show a
separate departure or return endpoint because the traveler has no planned outing.

**Executable proof:**

- [`tests/test_trip_view_itinerary_rendering.py`](../tests/test_trip_view_itinerary_rendering.py) - `test_structured_hotel_only_day_does_not_add_return_endpoint`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `shows one stay row without a return for a hotel-only day`

### EB-ITIN-004 - Return after an arrival-day outing

**Trigger:** Arrive by inter-city transport, check in to the destination hotel,
then visit one or more local places that day.

**Expected:** The local plan ends with a separate return to the destination
hotel, as every ordinary day does. When the route can be grounded the row carries
its incoming travel and estimated return time; when it cannot (a stay still TBD
has no coordinates) the row is shown without a travel leg, timed as an estimate
from the end of the last outing, rather than dropped.
A bare arrival/check-in does not add a return, and inter-city travel after the
hotel does not invent one. The
destination check-in time is estimated from any grounded arrival terminal -
airport, railway station, or bus stand - plus its exit buffer and the timed
transfer to the hotel, so a mid-day check-in is not left blank.

**Executable proof:**

- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_arrival_day_local_outing_returns_to_destination_hotel`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_arrival_day_return_without_route_coordinates_invents_no_leg`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_structured_itinerary_preserves_arrival_and_departure_flights`
- [`tests/test_trip_view_verification_freshness.py`](../tests/test_trip_view_verification_freshness.py) - `test_arrival_hotel_time_requires_airport_transfer_evidence`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_train_arrival_estimates_destination_hotel_check_in`

### EB-ITIN-005 - Keep daily hotels synchronized across views

**Trigger:** View a non-transfer day whose itinerary carries forward the active
hotel while its prose mentions other selected hotels as alternatives, or replace
a city-specific hotel through Assistant in a multi-city or regional trip.

**Expected:** Itinerary and Map use the same rendered hotel for that day's route.
Prose-only hotel alternatives do not replace or join the active stay. A genuine
multi-hotel transfer day keeps its distinct hotel endpoints. A replacement hotel
is valid when its city is evidenced by the itinerary even if the trip destination
is a broader region, and a successful save updates selected hotels and itinerary
hotel anchors together.

**Executable proof:**

- [`tests/test_trip_view_map_focus.py`](../tests/test_trip_view_map_focus.py) - `test_map_view_uses_rendered_stay_over_prose_hotel_alternatives`
- [`tests/test_trip_view_map_focus.py`](../tests/test_trip_view_map_focus.py) - `test_map_view_carries_forward_hotel_after_transition`
- [`tests/test_trip_plan.py`](../tests/test_trip_plan.py) - `test_update_trip_plan_accepts_hotel_in_evidenced_itinerary_city`

### EB-ITIN-006 - Include complete round-trip transport

**Trigger:** Create or enrich a trip whose origin differs from its destination,
including a nearby trip such as Bangalore to Mysore.

**Expected:** The arrival day includes a flight or explicit road, bus, or train
journey from origin to destination before check-in. The departure day includes
the corresponding journey back to origin after checkout. The itinerary names
the mode and endpoints; destination-local taxi travel does not count as either
inter-city edge. A road journey that starts the day renders the saved home area
or origin city as a separate `O` endpoint, labels the drive as departing from
that origin, formats long durations in hours and minutes, and includes planned
snack/rest breaks using saved or inferred driving preferences. Its insight says
  that the same taxi or self-drive vehicle continues through authored waypoints
  and calls out scenic breaks. Four hours or more of driving across a day requires
  a named restaurant meal within the journey, with a saved time and at least
  20 minutes for the meal. Driving between meals cannot exceed four hours;
  splitting the drive into legs or adding dinner after arrival cannot satisfy
  coverage. Missing journey clocks remain unresolved. Planning researches and
  saves the stop instead of assigning the gap to the traveller as a toolbar warning.
  An explicit meal remains a separately focusable itinerary waypoint.
  Every planned meal must evidence every applicable saved dietary restriction;
  negated or explicitly unverified text cannot establish a dietary match.
For Drive and Bus transfers, worthwhile researched scenic and named meal breaks
are explicit ordered stops before the destination terminal/check-in. A fixed bus
service includes only real scheduled or feasible breaks and never implies a
private detour. The itinerary and Map use the same order, while destination-local
sightseeing begins after arrival and remains outside the road circuit.
Natural labels such as `Bagdogra to Gangtok drive` and `Drive to Darjeeling`
remain clickable route actions without requiring a `Drive:` prefix. Saving an
incomplete plan returns an actionable correction.

**Executable proof:**

- [`tests/test_trip_plan.py`](../tests/test_trip_plan.py) - `test_planning_completion_requires_round_trip_intercity_transport`
- [`tests/test_trip_plan.py`](../tests/test_trip_plan.py) - `test_create_trip_plan_defaults_origin_from_saved_home_area`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_city_origin_drive_includes_origin_and_rest_break`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_northeast_drives_keep_waypoints_and_hotels_in_map_circuits`
- [`tests/test_graph_policy.py`](../tests/test_graph_policy.py) - `test_first_turn_researches_a_meal_for_a_long_road_day`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_bus_transfer_builds_separate_road_circuit_with_route_breaks`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_mode_tagged_gangtok_flights_expand_with_both_airports`
- [`tests/test_trip_persistence.py`](../tests/test_trip_persistence.py) - `test_prompt_requires_grounded_ordered_road_breaks`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `shows a road-trip city origin as a non-bookable O marker`

### EB-ITIN-007 - Filter itinerary structure across panes

**Trigger:** Toggle Flights, Inter-city Road, Inter-city Train, or Hotels beside
the Itinerary pane title.

**Expected:** Itinerary and Map immediately show the union of all selected
categories. An empty selection shows the complete trip. Unmatched itinerary days
disappear without renumbering days or stop identities, and Trip Snapshot remains
visible. Map results retain complete selected journey endpoints, connectors, and
road waypoints while excluding unrelated places, suggestions, local taxis, and
synthetic hotel connectors. Flight mode is sufficient to retain mapped arrival
and departure days when a legacy leg omits its optional inter-city marker. A
filter change clears stale place/route focus and returns Map to All days.
Selecting another trip clears the filters.

**Executable proof:**

- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `shares unioned itinerary filters with the map`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `filters by union while preserving the original stop position`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `keeps both airport endpoints when filtering to flights`
- [`frontend/src/lib/itineraryFilters.test.ts`](../frontend/src/lib/itineraryFilters.test.ts) - `keeps selected transport endpoints and complete drive waypoints on the map`
- [`frontend/src/lib/itineraryFilters.test.ts`](../frontend/src/lib/itineraryFilters.test.ts) - `keeps arrival and departure flight days when legacy legs omit intercity`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `shows arrival and departure days for legacy flight legs`
- [`frontend/src/components/map/overlaySync.test.ts`](../frontend/src/components/map/overlaySync.test.ts) - `does not invent fallback connectors for an explicitly filtered day`

### EB-ITIN-008 - Save a day in the order its journeys allow

**Trigger:** Save an itinerary in which a stay being left (a check-out, a "start from
hotel", or the previous night's hotel) is listed after the day's first departing drive,
train, flight or ferry, or in which the trip ends with the journey home while a selected
stay checks out a day later.

**Expected:** On every save the stay moves to just before that departure and drops a time
that falls after it; an arrival check-in, and a return to the hotel the day set out from
after a later journey, stay where they are. A selected stay then checks out on the day the
trip ends with its journey home, and a priced stay is re-totalled from its nightly rate.
Times that run backwards are never re-sorted; the chronology check rejects them back to
the agent with the exact conflict.

**Executable proof:** [`tests/test_day_order.py`](../tests/test_day_order.py)

### EB-ITIN-009 - A repair never moves a stop to the wrong side of a journey

**Trigger:** A save-time repair (closed day, opening hours, travel feasibility) or the
Rearrange action needs to re-time or move a planner-owned stop on a multi-city trip,
for example a London sight scheduled too close to the morning train to Paris.

**Expected:** Each stop belongs to the city the plan's own journeys put it in: before
"Train: London to Paris" is London, after it is Paris, and the next day starts where
this one ended. A stop may only be placed where the traveller is in that city, so a
London sight is never re-timed after the train or moved onto a Paris day, and a hotel
row that names the city being left moves before the departure. This holds when the
stop has no cached coordinates. When the plan does not say where a stop is, a
multi-city trip keeps it on its own day. A journey frees the traveller at its
timetabled local arrival, not at departure plus duration.

**Executable proof:**

- [`tests/test_trip_rebalance.py`](../tests/test_trip_rebalance.py) - `test_a_london_stop_is_never_rescheduled_after_the_train_to_paris`
- [`tests/test_trip_rebalance.py`](../tests/test_trip_rebalance.py) - `test_placement_rejects_the_far_side_of_a_journey_for_a_known_city`
- [`tests/test_trip_rebalance.py`](../tests/test_trip_rebalance.py) - `test_a_train_frees_the_day_at_its_timetabled_arrival`
- [`tests/test_day_order.py`](../tests/test_day_order.py) - `test_a_hotel_naming_the_city_being_left_moves_before_the_train`

### EB-ITIN-010 - Flights carry their real landing time and land on the right day

**Trigger:** Save or view an itinerary with a flight, including a long-haul flight
across time zones or one that lands after midnight.

**Expected:** A flight row without a local `arrival_time` or `duration_min` is a
completion gap the agent must fill from the offer or timetable. Chronology and
travel-feasibility checks release the traveller at the local arrival time, so
Bangalore 09:00 to London 15:00 allows a 16:30 visit. Sightseeing listed after a
journey that lands after midnight is rejected with an instruction to move it to the
next day. The view estimates a missing duration from the two airports' distance,
never shows the 90-minute default for a flight whose airports are known, and shows
no duration rather than a wrong one when only two local clocks are known.

**Executable proof:**

- [`tests/test_trip_guard.py`](../tests/test_trip_guard.py) - `test_a_flight_without_its_landing_time_is_a_coherence_gap`
- [`tests/test_trip_guard.py`](../tests/test_trip_guard.py) - `test_sightseeing_after_an_overnight_arrival_must_move_to_the_next_day`
- [`tests/test_trip_guard.py`](../tests/test_trip_guard.py) - `test_a_flight_frees_the_traveller_at_its_local_arrival_not_its_duration`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_a_long_haul_flight_without_a_duration_is_not_shown_as_ninety_minutes`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_a_flight_with_only_local_clocks_shows_no_invented_duration`

### EB-PLAN-006 - A new trip-wide fact is applied to every day

**Trigger:** After an itinerary is saved, the traveller states a fact about the whole
trip ("we will be driving in my own car", travelling with kids, vegetarian, a slower
pace) or asks for an edit ("change", "move", "add", "replace").

**Expected:** A stated fact forces an itinerary update in the same turn, with the saved
itinerary in hand and an instruction to rewrite every affected stop, note, summary,
transfer, hotel and cost and to record the fact in `trip_constraints`. An edit request
may research first, and both run the same completion checks as any planning save. Once
the trip says it travels by the traveller's own car, every remaining taxi, cab or
rickshaw in a stop name, note, insight, title or summary is a completion gap naming the
exact rows, local legs between stops show Drive instead of Taxi, and road guidance says
to keep driving their car. A plain question forces nothing.

**Executable proof:**

- [`tests/test_graph_policy.py`](../tests/test_graph_policy.py) - `test_a_new_trip_wide_fact_forces_a_whole_trip_update`
- [`tests/test_graph_policy.py`](../tests/test_graph_policy.py) - `test_a_plain_question_about_a_saved_trip_forces_nothing`
- [`tests/test_graph_policy.py`](../tests/test_graph_policy.py) - `test_stale_taxi_rows_after_an_own_car_fact_keep_the_turn_open`
- [`tests/test_trip_facts.py`](../tests/test_trip_facts.py)
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_an_own_car_trip_drives_its_local_legs_instead_of_taking_taxis`

### EB-PLAN-007 - A full day is a full day

**Trigger:** Save a full sightseeing day (no inter-city journey, not labelled leisure,
arrival or departure) whose visits start late or end mid-afternoon.

**Expected:** The day is reported as sparse when its visits start after 11:00 or end
before 09:30 plus the profile's active minutes plus 30 (16:00 at a balanced pace), or
around the traveller's saved day start and end. A local "Taxi: Hotel to X" row does not
make a day a travel day. The agent adds meaningful nearby stops or labels the rest.

**Executable proof:**

- [`tests/test_planning_intelligence.py`](../tests/test_planning_intelligence.py) - `test_a_full_day_that_ends_mid_afternoon_is_sparse`
- [`tests/test_planning_intelligence.py`](../tests/test_planning_intelligence.py) - `test_a_local_taxi_row_does_not_excuse_a_day_from_the_density_check`

### EB-ITIN-011 - Measure every leg the map can pin

**Trigger:** View a day whose stop resolves to a differently spelled provider place
("South Bank" answered as "Southbank Centre") or a flight whose airport has an official
name ("Bangalore Airport" as Kempegowda International).

**Expected:** The itinerary accepts a lookup by the same identity rule the map pins by,
and every terminal the map pins, so the travel leg into and out of the stop is shown
wherever the map shows both ends. Opening hours and other place facts keep the strict
name check.

**Executable proof:**

- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_a_leg_is_measured_wherever_the_map_would_pin_both_ends`

### EB-ITIN-012 - The day's travel adds up the legs the day shows

**Trigger:** View a day whose travel is a road trip written as `Drive: A to B` rows,
for example a car day trip from the hotel to Dhanushkodi and back.

**Expected:** `Day's travel` totals every leg the rows show, the drive legs included,
with their mode, instead of only the local hops between drive rows. A drive whose legs
cannot be measured adds its saved `distance_km` and `duration_min`. Unresolved local edges, including hotel departure and return, are counted separately.
A partial subtotal says `known legs only` and names the unresolved transfer count;
a day with no measurable legs says `Travel unresolved`, never `0 min · 0 km`.
Resolved provider aliases accepted by Map contribute both travel and rating evidence;
opening-hours evidence retains its stricter identity check.

**Executable proof:**

- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_a_car_day_trip_counts_its_drives_in_the_days_travel`

- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_unresolved_day_travel_retains_only_known_legs`

### EB-ITIN-013 - Read a place row in three lines

**Trigger:** View an itinerary place row (attraction, activity or meal) that has Google
rating evidence and a planned visit.

**Expected:** The first line is the place name with a compact must-visit badge, the
0–100 score shown as `X.Y/10` and coloured by band: 9+ must visit, 7–9 good to visit,
5–7 may visit, below 5 optional. Hotels, journeys and terminals carry no badge. The
second line is the timing role and stop type (`Arrive · attraction`). The third is the
timing line: visit duration, then `Leave by HH:MM`. The exported Trip Book prints the
same score as `Must-visit X.Y/10 (band)`.

**Executable proof:**

- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `shows the compact brief and agenda metadata`
- [`frontend/src/components/ItineraryStopRow.score.test.ts`](../frontend/src/components/ItineraryStopRow.score.test.ts)
- [`tests/test_itinerary_export.py`](../tests/test_itinerary_export.py) - `test_exported_stop_shows_the_same_ten_point_must_visit_score`

### EB-PLAN-005 - Answer every explicit ask and keep each day's story honest

**Trigger:** A first planning turn saves an itinerary for a request that says "include the
flights", asks to verify entry requirements or advisories, names places with "covering A,
B and C" or "trip to A, B and C from" (a named circuit such as Char Dham expands to its
parts), or whose itinerary has a day summary naming another day's stop or a drive of
250 km or more averaging over 75 km/h door to door.

**Expected:** Each becomes a completion gap the agent must repair before presenting the
plan: select the flights, save the entry check as `visa`, plan the named places, rewrite
the summary from that day's stops, or give the drive a realistic duration (beyond nine
realistic hours, a train, flight or overnight split). An ask that genuinely cannot be met
is recorded in `dropped_requests` with a reason the reply repeats; an "A or B" choice is
met by either, and region phrases such as "northern Italy" are not checked by name.

**Executable proof:** [`tests/test_request_asks.py`](../tests/test_request_asks.py)

### EB-MAP-003 - Never buy or pin a place the stop does not name

**Trigger:** A stop is named with a clock time, an activity or gap ("Lunch break", "Work
meetings", "Meetings (User's location)"), a copied sentence, or a place whose Google
search returns a business named after the destination rather than the stop.

**Expected:** Names that cannot be places cost no Places request and are map labels, not
pins. A search asks for several candidates in the same single billed request and keeps the
one named like the stop. A cached result that shares no word with the stop (other than an
explicit airport) is kept, so it is never bought twice, but it is never shown, pinned or
used for coordinates.

**Executable proof:** [`tests/test_places_cache.py`](../tests/test_places_cache.py) -
`test_activity_labels_and_clock_times_are_not_bought`,
`test_lookup_prefers_the_candidate_named_like_the_stop`,
`test_a_result_sharing_no_word_with_the_stop_is_kept_but_never_shown`

### EB-EXPORT-001 - Export a layered Trip Book

**Trigger:** Choose Trip Book in export preview, print, PDF, or email.

**Expected:** The packet opens with contents and a document-readiness summary,
then a trip brief and executable day spreads. Numbered day-circuit insets match
agenda order, with hotel endpoints marked `H`. Essentials, confirmations, and
entry documents follow the days. Optional place context is last and names its
source. Missing paperwork is visible before the appendix. Emergency numbers are
omitted unless they already exist on the trip. Identity numbers stay out of the
printable file. Standard (including the older `detailed` alias) keeps itinerary
panel facts without Trip Book contents. PDF download uses the same HTML layout
as preview. Checked stop photos appear in the PDF, not only in HTML preview.
Download PDF and Send show independent progress. Email includes the PDF and a
trip URL. Generating a PDF or email never stalls the rest of the app: other
requests keep answering while it runs. A browser print that hangs is abandoned
within about a minute and the ReportLab fallback is returned, rather than
retrying every browser in turn.

**Executable proof:**

- [`tests/test_itinerary_export.py`](../tests/test_itinerary_export.py) - `test_layered_trip_book_orders_control_then_days_then_appendices`
- [`tests/test_itinerary_export.py`](../tests/test_itinerary_export.py) - `test_detailed_export_does_not_gain_trip_book_contents`
- [`tests/test_itinerary_export.py`](../tests/test_itinerary_export.py) - `test_pdf_embeds_map_place_photo_and_details`
- [`frontend/src/components/ExportModal.test.tsx`](../frontend/src/components/ExportModal.test.tsx) - `offers Standard and Trip Book with budget and photo checkboxes off`
- [`frontend/src/components/ExportModal.test.tsx`](../frontend/src/components/ExportModal.test.tsx) - `does not mark email as sending while a PDF download is in progress`
- [`tests/test_itinerary_export.py`](../tests/test_itinerary_export.py) - `test_embed_packet_images_uses_places_bytes_when_url_fetch_fails`
- [`tests/test_itinerary_export.py`](../tests/test_itinerary_export.py) - `test_html_to_pdf_stops_after_a_hung_browser`
- [`tests/test_email_export_idempotency.py`](../tests/test_email_export_idempotency.py) - `test_pdf_and_email_exports_render_off_the_event_loop`

### EB-MAP-001 - Distinguish multiple hotels in one day

**Trigger:** View a day whose ordered map route contains two or more distinct
hotels.

**Expected:** The unique hotels are labeled `H1`, `H2`, and so on in route order
in both Itinerary and Map. A repeated return to the same hotel does not create
another number. A direct hotel-to-hotel leg is dotted in the day's circuit
color. A day with one unique hotel retains the plain `H` marker. Equivalent
hotel spellings share one geocoded pin and all of its day/stop occurrences;
selecting the hotel zooms to that pin for the requested occurrence.

**Executable proof:**

- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `numbers two hotels in their same-day route order`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `matches an abbreviated hotel alias only at its requested occurrence`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `keeps different hotel endpoints as explicit checkout and checkin rows`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `distinguishes local, road, bus, rail, and flight route geometry`

### EB-MAP-002 - Distinguish inter-city transport on the map

**Trigger:** View a mapped inter-city flight, road transfer, bus, or train leg.

**Expected:** Its connector is dotted and carries a small transport glyph at its
midpoint in All days, selected-day, and individual-route focus. Selected-day route
labels remain offset from that midpoint so they do not cover the glyph. Flight
connectors are blue with an airplane, road connectors are black with a car or bus
as applicable, and train connectors are gray with a train. Local route legs retain
their day color and do not gain an inter-city transport glyph. A road trip that
starts from a city/home-area point connects that `O` endpoint to the first
destination place; both endpoints remain in the day circuit and route focus.
Clicking a route-shaped drive or toy-train itinerary row frames the complete
dotted day route, including for legacy rows persisted with a generic kind.
Local travel before, between and after transfers remains represented. An unresolved
flight or rail gap splits the path into separately drawable segments; it must not
erase earlier local edges or fabricate a ground bridge. Itinerary travel totals
sum local sections independently and do not offer a single Google Maps route
across separated sections. A missing hotel coordinate remains a visible evidence
gap; route rendering does not repair historical schedule or geography errors.


**Executable proof:**

- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `distinguishes local, road, bus, rail, and flight route geometry`
- [`frontend/src/components/MapPanel.test.ts`](../frontend/src/components/MapPanel.test.ts) - `draws all flight arcs and focuses a repeated airport alias on its requested day`
- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `routes legacy drive and toy-train rows to the complete day route`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_map_view_connects_city_origin_to_hotel_for_road_trip`
- [`tests/test_trip_reliability.py`](../tests/test_trip_reliability.py) - complete return-drive circuits and preserved segments across unresolved flights

### EB-STATE-001 - Keep planner surfaces synchronized

**Trigger:** A focus, selection, trip mutation, identity change, or overlapping
refresh updates shared planner state.

**Expected:** Itinerary, Map, Details, and Assistant use one current trip revision
and focus owner. A stale or aborted response cannot overwrite a newer trip,
identity, mutation, or focus state. Focus-only navigation does not reload or
rebuild unrelated itinerary data. An intercity route exposes the same ordered
terminals and connections in Itinerary and Map in both directions; an all-days
map separates outbound and return paths that reuse the same terminal pair.
Destination Guide remains scoped to the current trip destination rather than
inventing guide content for the home city or a connection airport.

**Executable proof:**

- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `keeps the removed place focused when an older refresh resolves later`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `does not reload itinerary data for focus-only navigation`
- [`frontend/src/App.test.tsx`](../frontend/src/App.test.tsx) - `shows an already-loaded focused place before its refresh completes`
- [`tests/test_trip_view_journeys_transfers.py`](../tests/test_trip_view_journeys_transfers.py) - `test_connecting_round_trip_keeps_itinerary_and_map_terminals_in_sync`
- [`frontend/src/components/map/routeDerivations.test.ts`](../frontend/src/components/map/routeDerivations.test.ts) - `separates outbound and return while keeping both attached to the terminals`

## Account settings

### EB-ACCOUNT-001 - Keep account destinations in one hub

**Trigger:** Open Account settings from the welcome page, workspace, or another
application page and choose Profile and sign-in, Travel Profile, Travel documents,
Analytics preferences, or Privacy and data.

**Expected:** Every entry point opens the same Root-owned Account settings hub
without navigating away from the current page. The destination opens inside the
hub rather than as a detached settings surface. Travel Profile and Analytics
remain editable there. When analytics is configured and no choice exists,
first-run consent still appears separately; revisiting Analytics in Account does
not recreate that prompt.

**Executable proof:**

- [`frontend/src/components/AccountSettingsController.test.tsx`](../frontend/src/components/AccountSettingsController.test.tsx)
- [`frontend/src/components/AccountSettingsHub.test.tsx`](../frontend/src/components/AccountSettingsHub.test.tsx) - `presents the five shared account destinations`
- [`frontend/src/components/AccountSettingsHub.test.tsx`](../frontend/src/components/AccountSettingsHub.test.tsx) - `keeps travel profile and analytics inside the account settings hub`
- [`frontend/src/components/AnalyticsConsent.test.tsx`](../frontend/src/components/AnalyticsConsent.test.tsx) - `shows the bottom prompt only for first-run consent when analytics is configured`

### EB-ACCOUNT-002 - Apply supported display currencies to itinerary costs

**Trigger:** Change Display currency to a supported currency such as CNY while an
itinerary is visible in the workspace.

**Expected:** Visible itinerary and trip-summary costs immediately re-render in
the selected currency using the shared display conversion table. The selector
offers only currencies that table can convert, so a selection never silently
falls back to the source currency.

**Executable proof:**

- [`frontend/src/components/ItineraryPanel.test.tsx`](../frontend/src/components/ItineraryPanel.test.tsx) - `updates itinerary costs when the display currency changes to CNY`
- [`frontend/src/lib/displayPreferences.test.ts`](../frontend/src/lib/displayPreferences.test.ts)

### EB-ACCOUNT-003 - Choose country, language, and currency from fixed lists

**Trigger:** Open Account settings and set Country or region, Language, or
Display currency.

**Expected:** Country and language are chosen from fixed standard lists rather
than typed as free text, and currency offers only convertible currencies. A
previously typed country such as `India` maps onto its standard entry instead of
being lost. Country and language decide the regional example trip, dates, and
distance/temperature units; currency independently decides money, so either can
change without disturbing the other. Interface text remains English.

**Executable proof:**

- [`frontend/src/lib/displayPreferences.test.ts`](../frontend/src/lib/displayPreferences.test.ts)
- [`frontend/src/publicEntry/PublicEntry.test.tsx`](../frontend/src/publicEntry/PublicEntry.test.tsx) - `keeps the country trip while pricing it in the chosen currency`

### EB-ACCOUNT-004 - Recover from an expired Google session

**Trigger:** Open the planner after the Google session cookie has expired or been
removed while the browser still stores the prior `google-*` identity.

**Expected:** A successful anonymous `/auth/me` response clears the stale display
identity, establishes a fresh guest identity, and reloads the workspace instead of
repeatedly sending unauthorized saved-trip, trip-view, and map requests. A transient
auth endpoint failure does not sign the user out. Signing in with Google again restores
the same account and its persisted trips.

**Executable proof:**

- [`frontend/src/auth/authSession.test.ts`](../frontend/src/auth/authSession.test.ts)

## UX Labs

### EB-LAB-001 - Preserve every Lab review and implementation

**Trigger:** Open any Lab, inspect an option, revise its handoff notes, choose any
lifecycle state, and save or re-save the handoff.

**Expected:** Every option and lifecycle state remains selectable through visible
state buttons at any time;
choosing an option does not silently change state. Every save appends an immutable
handoff version containing the selected option, exact notes, state, version number,
and recorded time. Existing single-record selections migrate to handoff version 1,
including Lab 20's saved Option B. Discarding changes state without deleting review
history. Agent-side implementation, park, discard, completion, and reopen actions
append the same choice, exact notes, resulting state, version number, and time. When
an agent implementation is saved as Implemented - To be reviewed, a
separate immutable implementation record links to its handoff version and preserves
the agent's implementation evidence. Every implemented version remains visible under
What was implemented with its selected option, exact saved notes, version number,
recorded time, and implementation summary. Handoff and implementation versions are
shown newest first. One final summary lists every implemented
option and its notes. Saving shows an explicit confirmation naming the selected option
and saved handoff version and cannot remain indefinitely in a Saving state.
Lab implementation sandboxes retain an explicit Lab ID. Ambiguous handoff notes or
scope are resolved with the owner in that sandbox chat before implementation.
After each coherent changed iteration reaches a healthy sandbox run, its concrete
change and validation summary append another Implemented review version; startup
alone does not create history. Verified promotion requires the exact sandbox commit
to have a healthy recorded iteration, then appends a Completed version before the
sandbox is discarded.
The permanent Lab number appears explicitly in the detail page's top header area
and in its HTML filename. The top area shows the authoritative lifecycle status, includes its state
date when recorded, updates after a save, and reports unavailable state rather
than guessing.

**Executable proof:**

- [`frontend/labs/src/shared/DecisionCapture.test.tsx`](../frontend/labs/src/shared/DecisionCapture.test.tsx) - `keeps every option browsable after loading an implemented choice`
- [`frontend/labs/src/shared/DecisionCapture.test.tsx`](../frontend/labs/src/shared/DecisionCapture.test.tsx) - `starts a re-implementation handoff without losing the completed direction`
- [`frontend/labs/src/shared/DecisionCapture.test.tsx`](../frontend/labs/src/shared/DecisionCapture.test.tsx) - `shows exact notes and a final summary for every implementation version`
- [`frontend/labs/src/shared/DecisionCapture.test.tsx`](../frontend/labs/src/shared/DecisionCapture.test.tsx) - `allows any state without requiring owner-entered implementation evidence`
- [`frontend/labs/feedback-plugin.test.ts`](../frontend/labs/feedback-plugin.test.ts) - `turns an existing Lab 20 choice into auditable version one`
- [`tests/test_record_lab_implementation.py`](../tests/test_record_lab_implementation.py) - `records implementation against latest handoff`
- [`tests/test_record_lab_implementation.py`](../tests/test_record_lab_implementation.py) - `records each successful implementation iteration`
- [`tests/test_record_lab_implementation.py`](../tests/test_record_lab_implementation.py) - `sandbox records linked iterations and both promotion paths`
- [`frontend/labs/src/shared/LabNavigation.test.tsx`](../frontend/labs/src/shared/LabNavigation.test.tsx) - `shows the permanent Lab number in detail-page navigation`
- [`frontend/labs/src/shared/LabScope.test.tsx`](../frontend/labs/src/shared/LabScope.test.tsx) - `shows authoritative status in the top area and updates after a save`


### EB-TRACE-001 - Reconstruct a planning turn privately

**Trigger:** Build or edit a trip in local, canary or production with `TRIPPLANNER_FLIGHT_RECORDER=1` explicitly enabled in the environment profile
and the backend restarted. The checked-in profiles set it to `1` in local only and
`0` in canary and prod; `TRIPPLANNER_FLIGHT_RECORDER_VERBOSE` is `0` in all three.
The code default, with no value set, remains off.

**Expected:** Model/tool/API metadata, shared provider attempts, semantic logs and
saved revisions share trace identifiers and UTC times. Model/provider attempts keep
durations, errors and retry counts. Normal success does not duplicate prompt,
tool-result or workspace-response bodies. Failed HTTP attempts keep bounded request
and response excerpts; `TRIPPLANNER_FLIGHT_RECORDER_VERBOSE=1` enables the same
bounded body capture for successful HTTP calls. Each body is capped at 64 KiB;
omission/truncation is explicit, and sensitive documents/credentials remain excluded.
Streaming is unchanged. Recording uses a bounded asynchronous queue and batches;
overflow is reported and prioritizes failure evidence, never blocks trip work or
drops financial accounting. A process crash may lose unflushed diagnostic events.
The local recorder spool keeps files for 180 days within a 500 MiB cap, pruned at
most once a minute, so it can briefly exceed the cap; Cosmos recorder data expires
after 180 days. Failed uploads retain pending files within that budget. The separate
interaction study store keeps its seven-day / 50 MiB retention. Export detects corrupt chunks, reads legacy and batched formats,
and includes research preceding trip identity assignment. Browser SDK internals are
outside this contract.

**Executable proof:** `tests/test_flight_recorder.py`.


### EB-TRACE-002 - Skip optional recorder work

**Trigger:** Run with `TRIPPLANNER_FLIGHT_RECORDER=0` (the default), or without
an explicit truthy value. Configure it in `config/environments/<environment>.env`
and restart the backend to apply changes consistently to cached clients/graphs.

**Expected:** No recorder model/tool callbacks or recording HTTP clients are
installed. ASGI and shared provider requests bypass recorder capture, including
failure-body parsing. No diagnostic serialization, enqueue, worker startup or
automatic local trip archive occurs. `TRIPPLANNER_FLIGHT_RECORDER_VERBOSE=1` and
`TRIPPLANNER_DEBUG_STORE=1` cannot override the master flag. Normal logs, alerts,
usage/cost accounting and primary trip persistence continue. Existing recorder
history is retained and remains inspectable. Enabling the master flag restores
EB-TRACE-001; hosted environments still prohibit the local raw trip archive.

**Executable proof:** `tests/test_flight_recorder_flag.py`, `tests/test_debug_store.py`.


### EB-OPS-LOAD-001 - Operations reporting must not stall the workspace

**Trigger:** Open or refresh Operations on a local database with large usage
batches, or before any consented analytics event has been saved.

**Expected:** Operations opens without waiting for a historical usage scan.
Local emulator overview and usage snapshots survive backend restarts and remain
visible while expired snapshots refresh in the background. A timestamp identifies
the saved figures; failures retain the last good report and show an error instead
of replacing it with zero totals. On the first-ever range without a saved usage
report, Business/Trips are usable while that section prepares independently.
Requests for the same range share one calculation; trip names are applied per
response without duplicating global ledger scans across signed-in/local sessions.

Overview snapshots are scoped by database, user and range; global usage snapshots
by database and range. Memory is bounded to eight snapshots and disk to 32 files
under `TRIPPLANNER_HOME/operations/usage-reports`. Snapshots become eligible for
background refresh after 60 seconds; the timestamp remains the actual successful
calculation time, not the time the page was opened. The dashboard transfers only
creation/update interaction drilldowns that it renders, retaining all provider,
service, cost, token and cache totals; the source ledger is unchanged.

The local acceptance target is useful dashboard content within 2.5 seconds and
snapshot API p95 below 1 second with the existing local dataset, including a
backend restart with persisted snapshots and expiry. These are measured local
service objectives, not a claim of a production SLA or field Core Web Vitals.
The one-time first overview inventory may require a short database read; usage
history rebuilding is never awaited by page navigation.

An absent product-events collection means no saved analytics events. Other database
failures remain errors. Synchronous reporting and usage reads run in the HTTP
worker pool so health and workspace requests remain responsive. The dashboard
permits one refresh at a time, cancels stale range reads, bounds its request wait
to 45 seconds, and shows Retry after a failed initial fetch. Pending usage is
checked every three seconds; normal refreshes remain every 30 seconds.

**Proof:** `tests/test_ops_dashboard.py`, `tests/test_operations_reporting.py`,
`tests/test_operations_usage_report.py`, `tests/test_provider_usage.py`, and
`frontend/src/ops/OpsDashboard.test.tsx`.

### Locality and itinerary timing (2026-09-14)

Saved stop coordinates are authoritative for itinerary distances as well as map pins
and feasibility checks. Unresolved stops are looked up in their stop/day city, not
the combined multi-city destination; a different provider business is not accepted
as the requested stop. Unknown locations break the measured route instead of
silently connecting the stops on either side. Hotel/rest visits retain their
saved order; an added final hotel return never inherits an afternoon visit time.

A drive row states departure and arrival; allocated road segments count its travel
once. Local travel estimates use the same calculation in rendering and validation.
Check-in time and accumulated lateness carry forward. The UI and export distinguish
planned card times from earliest possible arrival and explicitly label next-day
arrivals. Day travel totals include explicit drives. Known overlapping durations
remain validation failures even when coordinates are unavailable. These checks feed
the existing graph completion gate; saved invalid plans are not silently repaired
by reading the itinerary.

### Incremental offline trip evaluation (2026-09-18)

An explicit trip JSON input uses the same offline evaluator families as corpus
trips. Repeating unchanged inputs reuses results and retains known failures without
reporting them as new. Changed requests, preferences, plan/evidence, ratings or
implementation invalidate the relevant results. The CLI defaults to active
artifacts; historical, superseded and regression evidence remains available by
explicit selection. Obsolete artifacts are classified deliberately, never inferred
from age alone. Exclusions, missing evidence and evaluator errors cannot establish
a fix. Fix verification requires linked failed/passing receipts on a clean declared
fix commit; regenerated evidence also identifies that commit as its producer.
A fresh recurrence remains actionable even if the symptom was previously accepted.
The default offline audit never regenerates trips or invokes judge models; the separately authorised judge option is described below.

**Proof:** `tests/test_incremental_evaluation.py`; operational commands and reusable
boundaries are owned by `docs/CODEMAP.md`.

### Whole-itinerary advisory model assessment (2026-09-18)

The explicit audit judge option can score stored corpus or supplied user trips
using an independently configured OpenAI/Azure model. Normal audits stay offline.
Judge preview reuses results without network access; new calls require both spend
opt-in and a finite INR budget. Refusals, invalid output, missing usage or unresolved
evidence cannot become passing results. Subjective scores supplement deterministic
checks, never replace completion gates, retire findings or verify code fixes.

Evidence-backed scores use a versioned eight-dimension rubric; dimensions with insufficient evidence
remain unscored, and incomplete coverage withholds the overall score. Human
comparison binds to exact artifact and rubric identities and reports its measured
coverage without claiming calibration. Model/rubric/input changes invalidate reuse;
price or budget edits do not repurchase existing assessments. Original trip data
is never repaired or regenerated by judging. Persisted spend reservations survive
uncertain failures and enforce the local judge cap across runs.

**Proof:** `tests/test_itinerary_judge.py`; commands, provider/profile requirements,
cost scope and limitations are in `docs/CODEMAP.md`.

## Developer setup

### EB-DEV-SETUP-001 - Reuse installed machine prerequisites

The Windows and macOS setup launchers discover installed tools before invoking
a package installer, including standard application locations outside PATH.
Python must resolve to 3.13. Existing package registrations with unavailable
CLIs stop with repair guidance. Setup never explicitly upgrades an existing
prerequisite. Missing extensions alone are installed, including recognizing
companions installed earlier in the same run. Application lockfile restoration
and verification remain separate from machine-tool detection.

Executable proof: `tests/test_machine_setup.py`; actual Windows host validation
is required in addition to the mocked PowerShell checks run on macOS.


### Cosmos authentication and operator inspection

Hosted app deployments use the environment database's managed identity grant.
Identity-mode reads/writes never fall back to a stored account key and do not
create databases/containers or change TTL/index policies. IaC owns hosted schema;
local emulator initialization remains supported.

`python -m tripplanner.cosmos_debug` requires explicit endpoint, database, tenant,
application user ID and trip ID. It uses the signed-in Azure CLI identity and
only point-reads that user's trip, plus its transcript when `--include-chat` is
requested. It does not initialize application storage, query/list unrelated data,
or write. Azure Data Reader grants enforce read-only permissions independently
of the app's Contributor identity. See the deployment runbook for provisioning
and the distinction between container-level RBAC and user/trip request limits.


### Azure account migration preserves source resources

When source preservation is enabled (the default), retirement fails before
stopping or deleting source resources. Bulk orchestration excludes retirement.
Final cutover may freeze source writers, but retains their resources. Full Cosmos
copy checks every discovered source container, backs up existing target records,
preserves per-container expiry and fails on target-only data rather than deleting
it. Changing a run manifest invalidates checkpoints; completed traffic cutover
blocks recopying the old source over the live target.


### Deployment failures preserve the actionable cause

When a canary or production prerequisite fails, the command exits nonzero after
printing failed-stage/total timings and closing its transcript. The terminal keeps
the original exception, including GHCR scope and credential-refresh guidance;
cleanup must not replace it with `ScriptHalted`. A missing package-write credential
continues to block image publication and production promotion.

Executable proof: `tests/test_release_workflow.py` —
`test_deployment_failure_cleanup_preserves_the_actionable_cause`.


### EB-DEPLOY-PHOTO-001 — Photo smoke does not gate on cached CDN signatures

Hosted smoke authenticates an isolated guest and reads the Paris destination
overview. It validates both photo arrays and every returned photo URL as an
absolute, credential-free HTTPS Google photo URL. Missing production photos
or malformed/unsupported URLs fail. An empty canary photo cache is reported
as skipped; canary is not assumed to have Places disabled. Signed CDN URLs
are not fetched, so provider-expired signatures cannot block deployment.
Maps JavaScript authorization still runs live in a browser. This is API-contract
evidence, not proof of current photo rendering; check the gallery during bake.
Regression: `frontend/scripts/destination-photo-contract.test.mjs`.
