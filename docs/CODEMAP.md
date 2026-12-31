# Code Map

This document answers four questions: where behavior is owned, which contracts
must remain stable, how data flows, and which commands validate a change. Product
intent belongs in [PRODUCT.md](PRODUCT.md); capability status belongs in
[REQUIREMENTS.md](REQUIREMENTS.md); observable interaction contracts belong in
[EXPECTED_BEHAVIORS.md](EXPECTED_BEHAVIORS.md); durable failure lessons belong in
[ENGINEERING_LEARNINGS.md](ENGINEERING_LEARNINGS.md).

## System Shape

```text
React web / Expo mobile / CLI
             |
        FastAPI + SSE
             |
   one LangGraph trip agent
             |
 phase-selected tools and provider clients
             |
 local JSON or Azure Cosmos DB persistence
```

See [architecture diagrams](development/architecture-diagrams.md) for the system, code,
chat-turn, agent-loop, data and storage views.

The project has one trip agent. Do not add router or personal-assistant agents.
The Assistant builds the itinerary; Details and Map mutate the same persisted
trip through shared API contracts.

Flight-only follow-ups are identified by `graph_policy.is_flight_followup`.
`graph.py` binds flight-relevant tools, adds scoped instructions and stamps
`_edit_scope=flights` into update arguments. `tools/trip_planner.py` rejects
unrelated selections and intermediate-day rewrites and skips whole-trip repair
on that path. Repeated no-op/rejected saves terminate through the policy's
`stopped_for_no_progress` result and a final model call without tools.

Hotel searches return structured `hotel_research` alongside fallback `candidates`
or normalized live offers. `graph.py` attaches current-turn evidence to the next
non-flight update as `lodging_research`; `tools/trip_planner.py` merges it by city.
The itinerary and completion-gap projection expose matching date/city reasons.
The SSE adapter publishes successful `trip_agent` outputs rather than partial
model stream events, so retrying a model invocation cannot duplicate displayed text.
Only terminal outputs without tool calls enter the answer. `useChatStream.ts`
holds that answer and the busy state until `onTurnComplete` reloads the workspace;
the final reply replaces buffered text in one update. `graph_policy.py` prioritizes
missing date-range coverage over research and scopes stalled-save detection to
the latest research batch. `trip_validation._itinerary_time_errors` propagates
earliest corrected times so a rejected circuit can be fixed in one resubmission.
Hotel completion tracks city-specific attempts and requires bounded selection
when property candidates exist. `update_trip_plan` rejects unselected route
alternatives and prepares road endpoints plus day-locality place metadata inside
the authorized mutation. `map_pins` registers both driving cities; `day_journey`
uses the destination city when a stay is unresolved. `trip_rebalance._place`
prevents cross-city relocation and refuses ambiguous cross-day moves on multi-city
trips. `trip_guard.city_track` derives each insertion point's city from the plan's own
city-to-city journeys (carried across days); `choose_placement(city=...)` rejects a
window on the far side of a journey as `I2`, and `trip_guard.occupied_until` releases
the traveller at a journey's local `arrival_time` for chronology, feasibility and
placement windows. Explicit drives are exempt from the local-leg distance inference cap.
`day_journey.py` retains completed local path segments when an unresolved transfer
resets the active path; `map_view.py` builds legs separately for each segment.

## Runtime Ownership

| Path | Owns |
| --- | --- |
| `src/tripplanner/graph.py` | Agent/tool loop, model invocation and telemetry, and model-facing tool-result budget |
| `src/tripplanner/model_recovery.py` | One retry for transient model read/protocol failures at the invocation boundary, never the graph/tool boundary; recovery events and sampled metrics |
| `src/tripplanner/hotel_research.py` | Current-turn hotel tool evidence, city/date research persistence payload and lodging concerns; rates and availability stay distinct from property recommendations |
| `src/tripplanner/graph_policy.py` | Pure forced-tool and completion-requirement precedence, semantic tool-phase budget, conservative whole-trip intent, creation/resume confirmation eligibility and departure-notice text. `latest_user_changes_trip` treats a trip-wide fact or an edit on a saved trip as planning intent; a stated fact (`latest_user_states_trip_fact`) also forces a full-itinerary `update_trip_plan` via `trip_wide_change_requirement` |
| `src/tripplanner/tools/trip_facts.py` | Pure trip-wide facts read from the plan (`local_road_mode`: own car from `local_transport`, `trip_constraints`, notes or the preference snapshot) and `fact_conflicts`, the rows/notes/summaries that still contradict them; feeds core and planning completion gaps and persistence warnings, and the view's Drive legs |
| `src/tripplanner/state.py` | Shared graph state and merge behavior |
| `src/tripplanner/prompts.py` | Agent instructions, dated prompt assembly and compact current-trip facts supplied by the graph on every model call; full itinerary detail remains behind get_trip_plan |
| `src/tripplanner/workflow.py` | Trip-planning workflow helpers |
| `src/tripplanner/agents/trip_agent.py` | Phase-selected tool sets and the exhaustive read/trip-write/profile-write/external-write capability registry used by proposal-only mode |
| `src/tripplanner/chat_turn.py` | Transport-neutral replay/admission, departure-notice snapshot, cap and conversation-limit decisions, interrupted-turn persistence, final transcript persistence, passive learning, and completion telemetry shared by JSON and SSE chat |
| `src/tripplanner/api.py` | FastAPI assembly, hosted identity boundary, JSON/SSE chat transport, production SPA mount |
| `src/tripplanner/web/http_context.py` | Shared request-identity helpers used by HTTP routers |
| `src/tripplanner/web/trip_http.py` | Trip workspace HTTP routes: view, mutate, export, share, and history |
| `src/tripplanner/web/account_http.py` | Preferences, documents, privacy, guest migrate, and auth HTTP routes |
| `src/tripplanner/web/ops_http.py` | Owner ops, analytics ingest, and usage HTTP routes; synchronous reporting/usage use the worker pool so database latency cannot block the API event loop |
| `src/tripplanner/web/runtime_routes.py` | Independent health, public demo (including ETag), provider readiness, and tool metrics routes; registered before the SPA catch-all |
| `src/tripplanner/public_demo.py` | Validated bundled regional demo fallback, Cosmos active-manifest reads, ETags, and atomic monthly refresh |
| `src/tripplanner/chat_interactions.py` | Validated prefilled Assistant input requests |
| `src/tripplanner/planning_intelligence.py` | Pure trip-duration, personal day-capacity, and sparse-itinerary policy |
| `src/tripplanner/place_facts.py` | The only reading of cached place facts: weekday schedules, business status, place identity, and the unknown/false distinction the invariants depend on |
| `src/tripplanner/authorship.py` | Per-stop ownership: which stops the traveller chose and a rebalance may not move |
| `src/tripplanner/web/holidays.py` | Public-holiday calendar per country and year; an unreadable calendar stays unknown |
| `src/tripplanner/web/trip_verification.py` | The certificate: which checks ran, which failed, and which could not be evaluated |
| `src/tripplanner/web/trip_freshness.py` | Explicit itinerary place-fact recheck, stable before/after snapshots, and source-linked seasonal or renovation closure advisories |
| `src/tripplanner/tools/trip_rebalance.py` | Whole-trip arrangement search over legal slots, priced in minutes of regret |
| `src/tripplanner/tools/trip_history.py` | Active and saved-trip persistence facade, stable trip IDs, history numbering, listing, and deletion across local JSON and Cosmos |
| `src/tripplanner/trip_models.py` | Tolerant typed contracts for persisted trips, partial mutations, revisions, and mutation outcomes |
| `src/tripplanner/trip_repository.py` | Canonical versioned trip storage, conditional Cosmos retries, local per-trip locking, and active-pointer compatibility |
| `src/tripplanner/request_state.py` | Lazy request-scoped snapshots for active trips, preferences, and transcripts, with copy isolation and read-your-writes updates |
| `src/tripplanner/tools/itinerary_edit.py` | Pure itinerary placement, timing, rebalancing, leg settling, and repair helpers |
| `src/tripplanner/web/trip_repair.py` | Repair pass: clears the planner's own contradictions, reports the ones it may not touch |
| `src/tripplanner/platform_planning_insights.py` | Privacy boundary for versioned cross-user aggregate planning priors |
| `src/tripplanner/tools/trip_shape.py` | Read-only model tool exposing auditable trip-shape recommendations |
| `src/tripplanner/request_identity.py` | Signed web, native, and guest principal resolution |
| `src/tripplanner/request_limits.py` | Chat/replay rate limits, concurrency, and workspace exclusion |
| `src/tripplanner/cost_ledger.py` | The one cost control: environment-wide INR spend ceilings (daily/ISO-week/calendar-month) across Azure OpenAI and Google Cloud together, enforced from measured per-call cost with reserve-then-reconcile admission so concurrent turns cannot collectively breach a ceiling none of them breaches alone; unpriced billable calls are charged the rolling P95 rather than zero. The single window document is kept exact rather than sharded: every mutation in the process goes through one group-committing writer that applies all queued mutations to one read and writes once, with ETag re-read and jittered retry across processes. Also writes the per-trip cost documents (provider/operation breakdown, LLM turns, cache savings, anomaly flag) the operations dashboard reads |
| `src/tripplanner/cost_model.py` | Cached `config/cost-model.json` loader and the single sanctioned USD->INR boundary; free-pool shares and quota-sizing inputs for `scripts/derive_limits.py` |
| `src/tripplanner/limits_config.py` | Every runtime limit in one place: the INR spend ceilings, anti-abuse admission rates, and presentation caps. Deliberately holds no per-trip or per-turn call budget -- the agent makes whatever calls a quality itinerary needs and the ceiling bounds the money |
| `src/tripplanner/cli.py` | Local command-line experience |
| `src/tripplanner/config.py` | Pydantic environment settings |
| `src/tripplanner/caching.py` | Shared memory/Redis backend and environment-wide TTL policy for disposable runtime caches; stable and volatile regions have independent no-expiry overrides |
| `src/tripplanner/places_budget.py` | Default-deny paid-provider execution **authorization** for explicit user-interaction and corpus-generation scopes; reusable view builders, audits, tests and background work cannot create a scope and so cannot spend. `route_may_spend` extends that to HTTP: a `GET` is a projection of a trip that already exists and gets no scope, so re-opening the planner cannot buy anything, while mutations, exports, shared-trip reads and an explicit corpus-generation header keep theirs. Per-scope call ceilings were retired in favour of the INR ceiling in `cost_ledger.py`; counts remain as telemetry and parallel workers share one thread-safe scope |
| `src/tripplanner/tools/google_places.py`, `place_hours.py`, `routing.py`; `src/tripplanner/web/itinerary_export.py` | Lowest shared paid-Google cache boundaries for successful Places queries/reviews, hours payloads, Routes responses, and Static Maps images; reads precede paid-budget consumption so direct and graph callers share results |
| `src/tripplanner/models.py` | Core trip and itinerary models |
| `src/tripplanner/json_store.py` | Atomic local JSON replacement and Windows-lock retry |
| `src/tripplanner/http_client.py` | Outbound HTTP runtime: pooled connections and TLS reuse, per-endpoint latency budget, circuit breaking (including Google Maps 401/403), `outbound_call` telemetry with Google's refusal code, and a second default-deny check for known billable Google hosts. Every remote dependency goes through it |
| `src/tripplanner/circuit_breaker.py` | Pure per-endpoint breaker state machine (closed/open/half-open) |
| `src/tripplanner/concurrency.py` | Shared bounded fan-out for independent remote work; a failed branch degrades to `None` |
| `src/tripplanner/web/trip_view.py` | UI-independent trip view-model facade and display semantics |
| `src/tripplanner/web/itinerary_view.py` | Structured itinerary assembly; geocoding still resolves through `trip_view._place_coords`; optional `route.unresolved_legs` counts unmeasured adjacent local transfers separately from the known numeric subtotal, which web labels as partial or unresolved |
| `src/tripplanner/web/place_guide.py` | Destination-guide discovery pool, paging, gallery item shaping, and the revision-claimed guide/gallery warms -- the one read-triggered path still allowed to spend, and so at most once per trip revision per process |
| `src/tripplanner/web/destination_overview.py` | Destination-level photos, attractions, reviews, and news overview |
| `src/tripplanner/web/map_view.py` | Interactive-map view-model assembly from resolved pins |
| `src/tripplanner/web/day_journey.py` | Transfer-day journey model: path, terminals, inter-city edges, map framing |
| `src/tripplanner/web/chat_store.py` | Conversation and replay persistence |
| `src/tripplanner/web/trip_feedback.py` | Append-only trip feedback persistence and trip-scoped deletion |
| `src/tripplanner/web/travel_documents.py` | Traveller document field vault: allowlist, identity-number masking, and persistence. Never stores a file |
| `src/tripplanner/web/document_readiness.py` | Deterministic passport, visa, insurance, and permit checks against the active trip; silent unless the trip is known to cross a border |
| `src/tripplanner/web/place_country.py` | Resolves a free-text place to its country via Open-Meteo geocoding, cached per string |
| `src/tripplanner/web/document_extract.py` | Single-pass field extraction from a photo or pasted text; keeps nothing |
| `src/tripplanner/web/external_operations.py` | Idempotency ledger for outbound provider writes |
| `src/tripplanner/decisions/booking_intent.py` | Pure purchase grouping, category feasibility, intent fingerprints, isolated adjustment candidates and external-booking reconciliation |
| `src/tripplanner/web/booking_http.py` | Authenticated active-trip/revision binding, serialized preview/apply, explicit research and booking snapshot routes; saves through `tools/trip_planner.py` |
| `src/tripplanner/web/booking_export.py` | Cache-only redacted booking-intent packets shared by HTML/PDF/JSON/email/share; no provider calls |
| `src/tripplanner/decisions/booking_defaults.py` | Read-only projection of saved party, ages, currency and per-flight/per-stay search context, with explicit assumptions |
| `src/tripplanner/party.py` | Shared explicit adult/child/infant counts and optional headcount for search defaults, quote compatibility, pricing and budget projection; age numbers are excluded |
| `src/tripplanner/decisions/booking_stays.py` | Per-night reconciliation after an actual hotel report; identity-scoped gaps, checkout-only anchors and recovery without overwriting unrelated stays |
| `frontend/src/components/BookingPage.tsx`, `frontend/src/bookingApi.ts` | Responsive `/bookings` research/review/lock/report surface and revision-bound API; direct toolbar navigation, saved search target selection and existing ExportModal delivery |
| `src/tripplanner/web/itinerary_email.py` | Itinerary email composition handoff, ACS/SMTP delivery, provider usage telemetry, mail-client fallback, and durable idempotency orchestration; `api.py` retains identity and HTTP adaptation |
| `src/tripplanner/persistence.py` | Local JSON persistence boundary |
| `src/tripplanner/storage_cosmos.py` | Cosmos implementation and conditional replacement; hosted managed identity gets IaC-owned database/container proxies without schema mutation |
| `src/tripplanner/cosmos_debug.py` | Separate Azure CLI authenticated reader for an exact user/trip; optional transcript, point reads only, no application settings import |
| `src/tripplanner/secondary_cache.py`, `cache_merge.py` | Optional cache-only Cosmos client and shared timestamp-aware merge policy; fixed Places/global-tool partitions, fail-open reads, asynchronous tool writes, and ETag retries |
| `src/tripplanner/trip_events.py` | Durable trip event ownership |
| `src/tripplanner/about_me_store.py` | Preference profile persistence |
| `src/tripplanner/export.py` | Export composition |
| `src/tripplanner/web/itinerary_trip_book.py` | Lab 5 Option B layered Trip Book HTML: contents and readiness, trip brief, executable days with numbered circuit insets, then essentials, documents, and optional place context |
| `src/tripplanner/web/itinerary_pdf.py` | PDF bytes from the same export HTML via Chromium/Edge print-to-PDF when available; stop photos are inlined as data URIs (Places media fallback) before print, distinct images fetched concurrently; each print attempt gets a private `--user-data-dir`, discarded output, and a process-tree kill on timeout, and one hung attempt (or a 60s total deadline) ends the browser path; ReportLab keeps the day/stop structure and can embed the same photo bytes. `build_export_html` warms place details, stop photos and day static maps concurrently (paid scope only) before the serial render. The `/trip/export.pdf` and `/trip/export/email` routes run this work via `asyncio.to_thread` |
| `src/tripplanner/flight_recorder.py`, `flight_callbacks.py`, `flight_http.py`, `flight_middleware.py`, `diagnostic_retention.py` | Opt-in via the central `TRIPPLANNER_FLIGHT_RECORDER` environment flag (code default off; on in the local profile only, verbose off in every profile); bounded private diagnostic metadata and failure excerpts; asynchronous 25-event batches, 180-day retention (local spool and Cosmos `flight_recorder` TTL), 500 MiB local spool cap checked at most once a minute, and integrity-checked legacy/batch export; successful model/tool/workspace payloads are omitted by default |
| `src/tripplanner/observability/` | Shared runtime telemetry, independent of harness execution and evals. `__init__.py` preserves the existing event/logging API and process-wide observer state; `context.py` owns run correlation; `evidence.py` owns serializable event evidence. Low-level successes still reach observers/ledgers while human logs omit successful per-cache/per-storage noise |
| `src/tripplanner/debug_store.py` | Internal implementation of the Trip Flight Recorder: opt-in local-only history of real trip revisions gated by the master recorder flag for investigation and emulator restore; never active in hosted mode |
| `src/tripplanner/harness/` | Harness engineering: scenario execution (`runner.py`), event collection (`evidence.py`), stored-trip audit orchestration (`audit.py`), acquisition/deduplication (`corpus.py`, `sources/`), accepted-finding policy (`baseline.py`), paid generation (`generation/`, `budget.py`), and report assembly/persistence (`report.py`, `audit_report.py`). Retains immutable `audit/reports/` history and inspection provenance aliases |
| `src/tripplanner/evals/` | Evaluation criteria and scoring: pure trip input contracts, deterministic plan/guard/render/metamorphic evaluators, human-rated gates/taste dimensions, findings/grouping, rule registry, corpus observations and operational metrics. `python -m tripplanner.evals` and existing public plan-eval imports remain supported. No LLM judge is implemented by the ownership refactor |
| `src/tripplanner/harness/corpus.py` `scope_places` | Gives each generated-final and emulator record only the stored place facts its plan can look up (names in its text plus derived airport, railway-station and bus-stand endpoints), so incremental receipts no longer serialise and hash the whole shared cache; audit results are unchanged |
| `src/tripplanner/tools/day_order.py` | Pure save-time day repairs called from `trip_planner._save_active_trip`: moves a stay being left (including a hotel naming the city a city-to-city journey leaves) to before the day's first departure and checks a selected stay out on the day the trip ends with its journey home; reports (never re-sorts) backward times. Shared with the eval probes |
| `src/tripplanner/tools/request_asks.py` | Deterministic explicit-ask detection over the traveller's words (`graph_policy.trip_request_text`): include flights, verify entry requirements, and named places or circuits must be met or listed in the trip's `dropped_requests` with a reason; added to first-turn core completion gaps. `trip_validation` adds summary-drift and implausible long-drive gaps to both gap tiers |
| `src/tripplanner/evals/probes.py`, `evals/trip_text.py` | Pure whole-corpus business-logic probes (placeholders, unpriced trips, out-of-order stops, stays after departure, summary drift, unused nights, implausible drives, sandbox fares) and place-resolution identity over the committed place cache; pointer-annotated trip text and the per-plan place subset for judge packets. Probes are rule candidates, not registered audit rules |
| `scripts/dev/owner_evals.py`, `src/tripplanner/evals/owner_report.json`, `corpus/evals/` | Offline owner evaluation report: `packets` reconstructs each corpus trip's request from the deterministic generation matrices and writes judge evidence plus readable trip text; `publish` validates `corpus/evals/judgements/*.judgement.json` with `evals.judge.validate`, runs the probes, folds in a `trip_audit.py --json` summary and the curated `corpus/evals/findings.json`, and writes the packaged report that `GET /ops/evals` serves to the owner (`frontend/src/ops/EvalsDashboard.tsx` at `/evals`). Never plans or calls a provider |
| `src/tripplanner/pricing.py`, `scripts/runtime_evidence_gate.py` | Shared versioned provider price catalog, independent of the harness; Azure OpenAI longest-prefix matching preserves model-specific prices. The unchanged hermetic comparison gate consumes harness reports for six representative scenarios, material round reduction, bounded p95 latency, no quality regression and successful degradation |
| `src/tripplanner/validation/` | Compatibility adapters only. Existing submodule imports resolve to canonical harness/eval modules and share their state; `findings.py` re-exports finding definitions and baseline helpers from their separate owners. New callers use canonical paths |
| `src/tripplanner/harness/generation/market_catalog.py`, `india_heuristic_matrix.py`, `india_outbound_matrix.py` | Deterministic weighted India-domestic and India-outbound corpus scenarios; exact dedupe, destination-aware durations, audience priors, and evidence posture from `docs/research/india-*-2026-08.md` |
| `src/tripplanner/ops_metrics.py` | Content-free rolling request, model, chat-turn, timed-operation, product-funnel, engagement, and acquisition aggregates for the hidden owner dashboard |
| `src/tripplanner/operations_reporting.py` | Durable owner-dashboard reporting: allowlisted page analytics, inclusive date ranges, cross-user trip/chat/feedback joins, and non-secret infrastructure configuration snapshots |
| `src/tripplanner/operations_usage_report.py` | Local dashboard last-good snapshots: bounded memory/disk, atomic persistence, background refresh after expiry, database/range/user isolation, strict failure preservation, freshness metadata and compact rendered-only interaction drilldowns; hosted reporting keeps its synchronous query behavior |
| `src/tripplanner/provider_usage.py`, `usage_attribution.py`, `interaction_telemetry.py` | Content-free provider/model ledger and interaction timeline; one bounded hosted document per attributed interaction retains ordered semantic events, aggregated low-level counts, attempted-call detail, unit-counted cache rollups, new-trip/update classification, and request, trip, audit, automation, and background attribution while measured calls/tokens stay distinct from versioned catalog cost estimates, cache savings, and unknown-price calls. Each interaction also emits one operational flow summary; local summaries may name a bounded set of Places cache/provider decisions, while hosted ledgers and summaries remain content-free. Local development additionally writes one fail-open study artifact under `TRIPPLANNER_HOME/trip-telemetry/interactions/`; hosted environments never write it |
| `src/tripplanner/error_analysis.py` | Local and canary failure classification and reports |
| `src/tripplanner/critics.py` | Deterministic quality checks |
| `src/tripplanner/providers/` | Normalized travel provider clients, capability registry, TTL/fallback runtime, and non-secret readiness status |
| `src/tripplanner/tools/` | LangChain tools and stable agent/provider boundaries |
| `scripts/mac/` | macOS `.command` launchers mirroring Windows root, user, sandbox, canary, and production entry points |
| `scripts/dev/emergency-control.ps1` | Extensible cross-cloud emergency orchestration; status by default, explicit provider/environment scope, preflighted approvals, and delegation to allowlisted provider controls |
| `scripts/dev/apply-runtime-config.ps1` | Common owner-facing registry for read-only drift status and approved same-image runtime synchronization across canary and production |
| `infra/azure/set-google-runtime-access.ps1` | Guarded Google runtime synchronization for canary and production; coordinates profile desired state and GCP Service Usage with a verified same-image Container Apps revision, without an image build or Bicep deployment |
| `infra/migration/` | Approval-gated cloud account migration. Cross-platform one-click launchers compose target provisioning, exact Cosmos transfer, validation, and billing-discovered in-place Google moves from checked-in non-secret manifests and resumable target-derived run IDs; the phase orchestrators separately own DNS cutover and explicitly approved source retirement |
| `scripts/dev/multiagent_core.py` | Pure multiagent coordination logic: `owner:ready` eligibility, issue-body plus chronological-comment handoffs, comment-aware footprint collisions, attempt numbering, audit fingerprints, leases, and `/planner` audit links carrying immutable record IDs |
| `scripts/dev/multiagent.py` | Multiagent runtime: dedicated Coordinator publication, post-publish sandbox sync, full GitHub issue-thread intake, autopilot workers, remote-verified attempt SHAs, validated `origin/master` baselines, slots, supervision, batch integration, and audit proposals with representative trip/UX evidence plus opt-in exact-day screenshots on the `audit-evidence` branch |
| `scripts/dev/full-2way-sync.ps1` | Owner-invoked convergence across every local branch and attached worktree; preserves visible WIP, uses temporary worktrees for standalone branches, replays recorded conflict resolutions across every lane type, and retains `sbx` as the registered-sandbox-only scope |
| `scripts/prod-cache-sync.ps1`, `scripts/prod_cache_sync.py` | Owner-triggered, merge-only cache exchange between local `tripplanner-cache` and production; fixed shared/global partition allowlists, destination TTL policy, original evidence timestamps, fail-safe overlapping per-source watermarks, ETag writes, RU/byte/delta JSON reports, and an explicit production-write approval gate |
| `scripts/dev/resolve-all-recorded-conflicts.ps1` | Manual all-worktree recovery: finds pending merges in primary, sandbox, multiagent, and standalone-branch worktrees, delegates recorded `rerere` decisions to the canonical resolver, and aggregates genuinely new conflicts without starting, aborting, or publishing merges |
| `scripts/dev/build_corpus.py`, `scripts/dev/build-corpus.ps1` | Budgeted paid Trip Quality Corpus generation against the launcher checkout's running stack (primary `:8000`/`tripplanner-local`, or a registered sandbox's isolated API/database); the run cap combines measured model-ledger deltas with versioned catalog estimates for billable Google calls attributed to each unique turn, while preserving both components separately from authoritative provider billing; logical attempts use fresh corpus principals so failed chat/trip state cannot contaminate retries, one same-principal recovery turn repairs a completed empty draft, acceptance requires at least two stops per itinerary day, three consecutive completed barren turns stop with a failing exit, generation is serial unless `--workers` explicitly opts into concurrency, and every non-dry run commits and pushes its generated manifest, spend ledger, place cache, and trip files on the current branch; output reports accepted yield, richness, and the cost breakdown; `--country india` covers domestic destinations, while `--market india` alternates domestic and outbound Indian-traveler scenarios |

### Harness engineering, evals, and reusable boundaries

Milestone 1 of [#349](https://github.com/munishgoyal1/tripplanner/issues/349)
separates execution from judgment without changing scoring or spending behavior.
The remaining capability roadmap is in [brief 004](feature-briefs-backlog/004-auto-validation-harness.md).

- **Harness engineering** supplies the controlled environment around an execution:
  scenario selection, source adapters, budget admission, execution, evidence capture,
  baseline policy, and durable reports. An audit is one harness workflow.
- **Evals** define what is measured and how an output is assessed. They accept
  supplied inputs/evidence; they do not acquire a corpus or run the planner.
  Production guard logic stays in `tools/trip_guard.py` and related domain owners;
  deterministic eval adapters reuse it. `graph.py` still owns runtime completion.
- **Observability** explains runtime behavior through logs, events, metrics and
  correlation. **Tracing** is the ordered model/tool/request execution evidence,
  including the existing opt-in private flight recorder; it does not judge quality.
  Full recorder relocation and a new tracing backend are outside this milestone.

Dependency direction:

```text
harness -> evals -> supplied contracts / shared event evidence
harness -> shared observability and pricing
runtime telemetry/accounting -> shared observability and pricing
trip-specific eval adapters -> production domain guards and view builders
```

Neither evals nor runtime telemetry/accounting imports the harness or legacy
validation adapters. The explicitly invoked local audit-inspection HTTP route
may call `harness.audit`; this does not place auditing in ordinary trip execution.
`observability.context.RunContext` / `run_scope` own correlation, with
`harness.context.HarnessContext` / `harness_scope` as compatibility names. Existing
usage attribution still classifies that scope as an audit. `HarnessEvent` and
`HarnessEvidence` retain their public names/serialization under
`observability.evidence`; the subscribing collector lives in `harness.evidence`.
These are prospective extraction boundaries, not a published generic library.

Behavior and migration contracts:

- Existing `tripplanner.evals` public exports and module CLI remain stable.
  Lazy plan-eval exports avoid loading production critics just to use an input
  contract. Legacy `validation` adapters remain during caller migration.
- Preserve report versions, fields, rule IDs and the registry's serialized
  `evaluated_in` identities. Those legacy module paths still resolve and contribute
  to historical rule fingerprints; a directory move must not invalidate comparison.
- Corpus files, baselines, ratings, and immutable audit history stay in their
  existing locations. Offline audits stay provider-denied; paid generation remains
  explicit and budgeted. Incremental reuse is implemented below; judge calls remain later milestones.
- `tests/test_harness_boundaries.py` protects dependency direction, shared legacy
  module state, context restoration, runtime import isolation and module CLI.
  Existing eval, audit, pricing and report tests continue exercising compatibility
  paths. The changed-path selector knows the new owners.

Potential reusable horizontals, for a later in-repo package or separate repository:

| Candidate | Present owner | Extraction prerequisite |
| --- | --- | --- |
| Execution correlation | `observability/context.py` | Make initiator/attribution policy explicit; current run scopes imply Tripplanner audit attribution |
| Event evidence and collection | `observability/evidence.py`, `harness/evidence.py` | Inject observer subscription instead of importing the application event bus; stabilize a generic versioned event schema |
| Scenario runner and evidence report | `harness/runner.py`, `harness/report.py` | Separate the `plan_quality` trip adapter, inject timing/release metadata and evaluator collection |
| Operational evaluators | `evals/operational.py` | Document event vocabulary and inject provider rates; Google/Azure conventions are application adapters |
| Finding grouping and accepted baseline | `evals/findings.py`, `harness/baseline.py` | Parameterize identities/provenance and keep acceptance policy separate from evaluation results |
| Provider pricing | `pricing.py` | Separate reusable rate matching from provider-specific catalog data; never conflate estimates with invoices |

Trip shapes, preferences, geography/itinerary rules, view-model checks, market
matrices, emulator adapters, and existing `evals/contracts.py` are Tripplanner
domain code. Keep them out of a generic core. A second real consumer should drive
the extraction API; milestone 1 does not add a framework, packaging dependency,
judge abstraction, or speculative plugin system.

Tools use `@tool`. Keep provider HTTP details behind the existing client or tool
boundary. Checked-in `config/environments/local.env`, `canary.env`, and
`prod.env` own complete non-secret runtime profiles with matching key sets.
Ignored `.env`, `.env.canary`, and `.env.prod` files are secret overlays;
`.env.example` documents that secret-only surface. Local runtime loads its
profile plus `.env`; hosted deployment scripts load their profile plus matching
secret overlay and pass non-secrets as Container Apps environment variables
while secrets become secret references. `CACHE_TTL_SCALE` adjusts normal
runtime cache lifetimes, and the named search/fare TTL settings provide precise
overrides before that scale is applied. `CACHE_STABLE_FOREVER=1` bypasses both
for Places facts, reviews, routes, country resolution, visa data, and other
stable tool results. `CACHE_VOLATILE_FOREVER=1` independently does the same for
prices, availability, weather, events, web search, FX, and provider caches.
`CACHE_WARM_EVERYTHING=1` expands the Places warm manifest and durable payload
to all available fields, photo references, and signed photo URLs; it changes
surface only, so each entry still follows its stable or volatile TTL policy.
`GOOGLE_PLACES_PHOTO_URL_CACHE_TTL_SEC=15552000` retains resolved photo URLs for
180 days by default in all profiles, subject to `CACHE_TTL_SCALE`; explicit photo
refresh still bypasses the cache. This controls local reuse, not the provider's
URL validity period, so a provider-expired URL can require earlier refresh.
Photo resolution serializes overlapping requests for the same place; a failed
refresh preserves existing URLs without advancing their freshness timestamp
and pauses repeat resolution for 30 seconds. Full-warming mode schedules a
durable write after successful photo resolution, under its existing cache policy.
Trip view loads and successful switches attach their resolved trip ID to the
shared usage batch, including worker-thread provider calls and cost settlement.
Google HTTP 429 attempts remain failures in usage telemetry but carry zero
estimated spend and `billing_status=quota_rejected`.
`SECONDARY_DURABLE_CACHE_ENABLED=1` adds a cache-only durable fallback after a
primary durable miss. Its endpoint, database, emulator guard, authentication,
and enablement are independent settings. Fresh shared Places and global tool
hits retain their evidence timestamps and are promoted into the primary cache;
provider results write through to both. Secondary failures open a short local
circuit and never fail an application request. The local profile enables the
emulator database `tripplanner-cache`; canary and production explicitly disable
the feature. User-scoped tool rows and all application data are structurally
excluded.
The production cache synchronizer moves that eligible surface only on owner
request. It merges `places_cache/_shared` and, when enabled by each destination,
`tool_cache/_global_`; user-scoped tool rows and application data never cross
this boundary. Places metadata, reviews, and photos resolve freshness
independently, while tool rows retain an explicit `cached_at`. Copying never
refreshes evidence timestamps or deletes a destination-only entry.
The first successful apply bootstraps from complete snapshots. Subsequent runs
query an overlap behind each source/container `_ts` watermark and point-read only
candidate IDs. The checkpoint is replaced atomically only after every planned
write verifies without an optimistic-concurrency conflict; any partial failure
retains the previous watermark so retrying can repeat work but cannot omit it.
Paid Google Places access requires
both `ENABLE_GOOGLE_PLACES=1` and `GOOGLE_PLACES_API_KEY`; a copied key alone
must never activate billable requests.
Paid base Maps, Google Routes fallback, and Static Maps export similarly require
`ENABLE_GOOGLE_MAPS=1` plus their existing browser or server key. The profile
flags are the sole desired state; `infra/gcp/set-google-places-access.ps1` and
`set-google-maps-access.ps1` synchronize project-level Service Usage and retain
deployment-free emergency off controls. For hosted application behavior,
`infra/azure/set-google-runtime-access.ps1` applies those same flags to canary or
production with a same-image Container Apps revision, verifies readiness and
latest-revision traffic, and never runs a full infrastructure deployment.
Every Azure OpenAI client construction requires `ENABLE_AZURE_OPENAI=1`; endpoint
and key presence alone never permits model spend. The default is fail-closed.
`infra/azure/set-azure-services-access.ps1` owns the profile desired state while
also blocking or restoring the selected OpenAI account's public network access.
Profile changes require a local restart or hosted deployment before application
processes observe them; cloud network enforcement is immediate.

Runtime cache policy is unified, but physical storage is intentionally tiered.
Provider, FX, route, country, and comparison regions use `caching.py`; read-only
tool results and structured Places facts retain specialized Cosmos/local durable
stores while honoring the same `Settings.cache_ttl()` policy. Corpus place facts
are validation evidence, not a runtime cache, and frontend memoization remains
browser-local. Do not describe those persistence and client-state boundaries as
one physical cache backend.

## Frontend Ownership

| Path | Owns |
| --- | --- |
| `frontend/src/publicEntry/Root.tsx`, `publicEntryState.ts` | The `/` public-entry route, `/planner` workspace route, legacy `/welcome` redirect, browser-history transitions, and page-independent account-controller mounting; route modules load on demand behind a visible startup status, with a pre-React HTML fallback and nonblocking optional fonts |
| `frontend/src/publicEntry/publicDemoRuns.json`, `demoRun.ts` | Ten self-contained regional public-demo artifacts, deterministic mapping, whole-artifact API replacement, and display-currency presentation |
| `frontend/src/App.tsx` | Web application composition; authoritative trip refresh, pane/resize state, and panel body ownership |
| `frontend/src/hooks/useWorkspaceTripMutations.ts` | Serialized new/reset/add/remove coordination, conflict retry, duplicate-removal suppression, stale identity/epoch rejection, and authoritative mutation response application |
| `frontend/src/components/ChatPanel.tsx` | Assistant transcript presentation, composer, trip-input UI, and transcript loading/cache coordination |
| `frontend/src/hooks/useChatStream.ts` | Assistant SSE lifecycle, progress timing, cancellation, retry state, trip-input requests, and workspace turn-status publication |
| `frontend/src/workspaceState.ts` | Canonical web trip revision, identity, and focus reducer |
| `frontend/src/components/CanvasPaneFrame.tsx`, `DetailsPaneShell.tsx`, `AssistantModalShell.tsx` | Render-only desktop pane frames and controls |
| `frontend/src/components/DesktopToolbar.tsx`, `MobileWorkspaceShell.tsx`, `AccessibleSheet.tsx` | Responsive workspace chrome plus reusable mobile dialog focus containment, Escape/backdrop dismissal, and focus restoration |
| `frontend/src/components/TripFeedbackControl.tsx` | Toolbar thumbs, optional rating/comment popover, and sent-count presentation |
| `frontend/src/lib/notices.ts` | Global notice channel: id-keyed upsert, tone priority, and success auto-expiry |
| `frontend/src/lib/chatTurnLabels.ts` | Assistant transcript date and duration labels |
| `frontend/src/components/map/mapInspect.ts` | Map pin inspectability and overlay-draw scheduling |
| `frontend/src/components/StatusBar.tsx` | Render-only toolbar and mobile presentation of the single active notice |
| `frontend/src/lib/displayPreferences.ts` | Display country, language, and currency storage; fixed standard option sets, legacy-value migration, locale derivation, and money/unit formatting |
| `frontend/src/components/AccountSettingsController.tsx`, `accountSettings.ts` | Page-independent account/settings ownership, auth and privacy actions, destination routing, and reusable open command |
| `frontend/src/components/AccountSettingsHub.tsx` | Account/settings render surface; delegates persisted destinations to existing auth, preferences, documents, analytics, and privacy boundaries |
| `frontend/src/components/TravelDocumentsVault.tsx` | Travel-document capture, review, reveal, and deletion. The trip surface only shows the gap badge |
| `frontend/src/components/ExportModal.tsx` | Itinerary download dialog: Standard or Trip Book, budget/photo checkboxes, preview, PDF, and email |
| `frontend/src/components/MapPanel.tsx` | Google Maps instance lifecycle, UI state, Places interaction, focus coordination, and compatibility re-exports |
| `frontend/src/components/map/` | Google Maps SDK loading, map icon generation, focus matching, day and dedicated-drive route derivation, Google-place candidate conversion, React-independent overlay synchronization, and viewport mutation |
| `frontend/src/components/ItineraryPanel.tsx`, `ItineraryStopRow.tsx` | Itinerary loading, mutation, day composition, and stop-row presentation ownership |
| `frontend/src/components/` | Production UI components and pane interactions |
| `frontend/src/components/map/placeIdentity.ts` | Conservative hotel identity shared by itinerary and map labels |
| `frontend/src/lib/itineraryFilters.ts` | Shared presentation-only classification and union filtering for Itinerary rows and Map geometry |
| `frontend/src/hooks/useWorkspaceFocus.ts` | Mutually exclusive place, identified drive/route, day-circuit, and all-days focus transitions and repeat-action tokens |
| `frontend/src/hooks/` | Web state synchronization and reusable client behavior |
| `frontend/src/lib/` | API client, mapping, formatting, and browser utilities |
| `frontend/src/ops/OpsDashboard.tsx` | Direct-only Business, Trips, API & Cost, Infra, and System Health views; one inclusive date filter governs business activity and cost; Infra refreshes Cosmos collection counts and allowlisted configuration without secrets; Trips joins every saved itinerary to its user, requested destination, first-build duration, iterations, chat turns, and feedback; server authorization remains authoritative |
| `frontend/src/types.ts` | Web-local types not owned by the shared client package |
| `frontend/e2e/` | Playwright end-to-end behavior |
| `frontend/labs/` | Isolated UX experiments only, never production runtime code |
| `mobile/app/` | Expo Router screens |
| `mobile/components/` | Native UI components |
| `mobile/providers/trip-provider.tsx` | Native trip context composition plus account and chat orchestration |
| `mobile/providers/use-saved-trip-lifecycle.ts` | Serialized saved-trip switch and new-trip lifecycle |
| `mobile/providers/use-trip-mutations.ts` | Serialized select, deselect, and booking mutations through authoritative refresh |
| `mobile/lib/` | Native platform helpers |
| `packages/tripplanner-client/` | Shared web/native request, response, event, identity, and SSE parsing contracts; platform adapters do not implement another event-stream parser |
| `packages/tripplanner-client/src/serialized-mutation.ts` | Shared FIFO client mutation serialization and failure recovery |

The React workspace has one owner for current trip revision, identity, selection,
and focus. Async reads must be aborted, revision-guarded, or identity-guarded so
stale responses cannot overwrite newer state. Web and native should share
contracts, not component implementations.

## API and Identity Contracts

- Hosted identity is derived from signed Google credentials, native bearer tokens,
  or guest capability credentials. Never trust a caller-supplied account ID.
- Guest trip access is capability-scoped. Account ownership and guest capability
  must not be conflated.
- Mutations use the persisted trip revision as an optimistic concurrency boundary.
  A stale write must fail rather than overwrite newer work.
- `/trip/workspace` returns Details, Map, and Itinerary projections built from one
  loaded plan snapshot. Focus-only navigation remains on `/trip/view` so it does
  not rebuild unrelated workspace projections.
- SSE event names and payloads are client contracts. Change producers, shared
  types, and consumers together.
- `/healthz` is the liveness/readiness surface used by deployment smoke.
- The production SPA is mounted by FastAPI; Vite is development-only.
- CORS allowlists and hosted redirect behavior come from environment-specific
  configuration.
- Native builds require an explicit `EXPO_PUBLIC_API_BASE_URL`; an unconfigured
  development build must never fall through to production.

## Persistence Contracts

Local JSON and Cosmos implementations remain selectable through configuration.
Hosted environments use Cosmos; direct local CLI use may retain JSON fallback.
`infra/main.bicep` injects `COSMOS_USE_MANAGED_IDENTITY=1` and the dedicated
user-assigned identity's `COSMOS_MANAGED_IDENTITY_CLIENT_ID`. Its database-scoped
Data Contributor assignment precedes app creation. `ManagedIdentityCredential`
is explicit; managed identity takes precedence over stale key/connection-string
values and never falls back. The scheduled demo job uses its system identity.
Only legacy key connections and the emulator initialize schema at runtime;
managed identity obtains existing proxies, with all TTL/indexing changes owned
by `infra/modules/cosmos-data.bicep`. See the deployment runbook for migration
and the independent container-scoped Data Reader debugging workflow.
The complete trip exists once at `trips/{trip_id}`. `users/active_trip` contains
only `{trip_id, revision}`; readers still accept legacy full active documents.
Every canonical mutation increments `revision`. Cosmos mutations replay semantic
callbacks after conditional-write conflicts, while stale detached saves fail as
HTTP `409 trip_conflict` instead of overwriting a newer trip. A request-scoped
snapshot reuses trip, preference, and transcript reads and is updated after writes.

Cosmos containers have explicit ownership:

| Container | Stores |
| --- | --- |
| `users` | Per-user documents: `active_trip` pointer, `preferences` (including About Me), `chat_{trip_id}` transcripts (`chat__general` before a trip exists), `chat_operations` replay records, `external_operations` idempotency ledger for outbound email, and `usage_{YYYYMM}` counters |
| `trips` | Persisted trip documents and revisions |
| `documents` | Traveller document fields; never a file |
| `shared_trips` | Share-link trip snapshots at a shared partition |
| `trip_feedback` | Append-only trip feedback submissions; one document per submission |
| `public_demo_runs` | Immutable regional public-demo artifacts and the shared `_public` active manifest |
| `places_cache` | Google Places details, shared across users at partition `_shared` |
| `trip_costs` | Cost ledger, partitioned by environment: the one `_windows_v1` document admission serialises on, plus one cost document per trip |
| `tool_cache` | Results of read-only tools, shared unless the tool is user-specific |
| `provider_usage` | Immutable content-free provider/model interaction batches, partitioned by environment with a 90-day TTL; nested call entries preserve provider, operation, model/SKU, tokens, estimated cost, cache hits/savings, and failures, while allowlisted ordered telemetry events preserve flow and reduce hosted writes to normally one per interaction. Indexes only `occurred_at`, `environment` and `interaction_id` (nothing queries the nested values), and Cosmos writes go through a background writer so a throttled write never holds the request; `provider_usage.flush` drains it at shutdown |
| `flight_recorder` | Opt-in diagnostic event batches, 180-day TTL |
| `audit_events` | Restricted audit records, 90-day TTL |
| `product_events` | Product analytics events, 90-day TTL |
| `alert_events` | Operational alert records |

Guest credentials are signed tokens and are not stored in a container.

Canary and production databases are isolated within the shared Cosmos account.
Local emulator data is also isolated and must never be reset automatically. Data
copy is not backup; use the guarded backup/recovery procedure for recoverability
evidence.

### Cached external data

Everything fetched from a provider lands in one of three places.

| Source | Store | Freshness | In the repository |
| --- | --- | --- | --- |
| Google Places | `places_cache` + in-process | Configured metadata/review/search/hour TTLs; photo URLs default to 50 min | Yes — `corpus/places.json` |
| Read-only tools (flights, weather, visa, events, search) | `tool_cache` + in-process LRU | per-entry `expires_at`, set per tool | No |
| FX rates | in-process only | 12 hours | No |

Only Places data is committed, because it is audit input rather than a
speed-up. Removing it silences eight rules — `I3`, `I4`, `I9`, `I11` and
`R1`–`R4` — and 605 of 1073 findings, and the audit then reports clean rather
than failing. Tool results are deliberately excluded: a frozen flight price or
weather window preserves something that is meaningless once stale, and no rule
reads them.

`infra/modules/cosmos-data.bicep` (and local `storage_cosmos` initialization)
gives the two cache containers a **30-day TTL**, the operational
`provider_usage` ledger a **90-day TTL**, and containers holding the user's own
data none. The TTL is a storage backstop, not
the freshness rule: Cosmos resets it on every write, so an entry still in use
never expires and only abandoned ones are reclaimed.

Two things follow that are easy to miss:

- **`corpus/places.json` is exempt from all of this.** It is in git, so it is
  kept indefinitely, including reviews. That is a deliberate choice made while
  the product is small, not an oversight.
- **The 30-day figure has not been checked against provider terms.** Google
  Maps Platform restricts how long Places content may be cached, and that limit,
  not our convenience, is the real ceiling. Revisit both points before the
  product carries real traffic.

#### The two durable copies

A lane's `places_cache` dies with its database, so places it paid Google for are
kept in two places outside it. The reviewable corpus is never read at request
time. The working central cache is the optional secondary durable lookup for
live local requests after a lane-cache miss.

| Copy | Where | Written by | Holds |
| --- | --- | --- | --- |
| Reviewable | `corpus/places.json`, in git | `corpus_cache.py --save`, and the sandbox discard | By default: grounded entries, reviews, and one photo reference, without signed URLs. With `CACHE_WARM_EVERYTHING=1`: every available entry and field, including all photo references and signed URLs |
| Working | `tripplanner-cache` on the emulator | Best-effort runtime read-through/write-through; `corpus_cache.py --sync` remains an explicit recovery/import utility | Shared Places and global tool-cache evidence, plus whatever no one has exported to git yet |

The split exists because the git file is 5 MB of tracked content and the sandbox
flows require a clean worktree — writing it on every stack start would leave the
primary checkout dirty. The emulator database can be written as often as we like.
`corpus_cache.py` with no arguments prints how many places the working copy holds
that the reviewable one does not, which is when `--save` is worth running.

## Tool and Provider Boundaries

| Area | Primary paths | Contract |
| --- | --- | --- |
| Destination discovery | `tools/destinations.py`, `tools/search.py` | Return grounded options with source context |
| Flights, hotels, activities, and tickets | Stable agent tools plus `providers/registry.py`, `providers/runtime.py`, and `providers/cache.py` | Cache before calls and label evidence/freshness. Explicit LiteAPI flight selection stops legacy Duffel/Amadeus fallback on empty/error; other modes retain ordered fallback. `tools_cache.py` isolates explicit LiteAPI flight/hotel results from retained legacy results. Places hotel metadata is not priced inventory |
| Item comparisons and overrides | `decisions/`, provider search tools, `web/trip_view.py`, and `frontend/src/components/DecisionPanel.tsx` | Persist candidates from the exact search response, rank with kind-specific deterministic rules, mutate through the active-trip owner, and keep opaque provider references out of display and share contracts |
| Currency normalization | `providers/fx.py` consumed by `decisions/rules.py` | Published ECB reference rates, cached; an unavailable rate drops the money term rather than comparing raw amounts across currencies |
| Trip cost evidence, recheck, and what-if | `decisions/trip_cost.py`, `decisions/price_recheck.py`, `decisions/budget_what_if.py`, provider registry, `web/budget.py`, and `web/trip_view.py` | Classify quote evidence; compare exact products only with known mandatory costs/FX; apply consented public benefit terms; explicitly verify stale exact flight offers or re-search exact-context stays; persist bounded observations without replacing selections |
| Advisory effort intelligence | `tools/trip_effort.py`, persisted weather, structured place/activity-provider evidence, and `web/trip_view.py` | Rank with physical, transit, logistical, circadian, and weather-exposure effort; emit at most grounded advisory notes and one pacing statement; never block or infer absent evidence |
| Gated provider candidates | `providers/registry.py` catalog plus disabled experimental adapters | Do not auto-enable without current approved API access and acceptable terms |
| Maps and geocoding | `tools/routing.py`, optional `providers/openrouteservice.py`, and frontend map utilities | Google Routes is primary; OpenRouteService is a coordinate-only free-tier fallback; keep coordinates and selected itinerary synchronized |
| Preferences | About Me extractor, apply logic, and store | Merge additively unless the owner explicitly removes data |
| Email/export | Export tool and external operation ledger | Retried requests must not duplicate delivery records |

Booking means grounded selection and verified handoff material. The application
does not purchase, pay, cancel, or manage provider orders.

Booking intent persists as backward-compatible `category_caps` and
`booking_intent.records[item_id]` alongside existing selections/decisions.
Selected items and repeated anchors receive `booking_item_id`; actual provider
references remain private in the record, never copied into itinerary stop notes.
GET `/trip/bookings` projects the existing document. POST uses the workspace
exclusive guard and per-user mutation lock, compares `trip_id`/`updated_at`, builds
a private candidate, and requires the exact command's preview token before one
authoritative save. Returning to `/planner` reloads all main trip surfaces.
`graph.py` keeps completion ownership; planning validation reads category gaps.
Quote/source time and lock/booking state are independent. Rechecks cannot change
selected intentions, and normal selection overrides cannot replace booked items.

### Outbound call rules

Every remote dependency is called through `http_client`. Never use `httpx.get`,
`httpx.post`, or a per-call `httpx.Client`: that rebuilds the TLS context per
call and opts out of the shared budget, breaker, and telemetry.

- The endpoint identity is the URL host, so a new provider is pooled, budgeted,
  breakered, and measured with no registration step.
- A latency budget belongs to the endpoint (`_ENDPOINT_POLICIES`), not to the
  call site. Pass an explicit `timeout` only for a call that is genuinely slower
  than its endpoint's normal work, and say why.
- `CircuitOpenError` subclasses `httpx.HTTPError`, so an open circuit degrades
  through the same path as an unreachable provider.
- Independent remote work is composed with `concurrency.run_parallel`, not run
  in sequence. Sequential fallback within one capability stays sequential.

## Key Data Flows

### Assistant turn

```text
POST /api/.../messages
  -> authenticate account or guest capability
  -> apply admission and workspace limits
  -> load trip and conversation
  -> stream graph events over SSE
  -> execute phase-eligible tools
  -> persist trip/conversation changes
  -> emit revision-aware client events
```

### Detail or map edit

```text
user action
  -> shared client request with expected revision
  -> API authorization and validation
  -> persisted mutation
  -> revised trip view
  -> one workspace state update
```

### Preference update

```text
conversation or explicit edit
  -> extract structured preference
  -> merge stated scalars and additive lists, preserving concurrent edits
  -> persist About Me profile
  -> apply only at relevant planning boundaries
```

`tools/passive_learning.py` queues background extraction in the user's preference
document and drains up to four pending messages per sweep; failures retry on later
turns. `tools/profile_suggestions.py` owns automatic-save receipts and conditional
Undo as well as optional suggestions. `chat_turn.py` supplies recent conversational
context on completed and interrupted turns; background workers use separate request
snapshots. `graph_policy.py` enforces draft creation/persistence before refinement.

## Repository Map

| Path | Purpose |
| --- | --- |
| `.github/copilot-instructions.md` | Durable coding-agent rules and canonical pointers |
| `devconfigs/` | Portable, secret-free developer settings, apply logic, and configuration history |
| `docs/README.md` | Documentation index and ownership |
| `docs/PRODUCT.md` | Product intent and interaction rules |
| `docs/REQUIREMENTS.md` | Current capabilities, gaps, and roadmap |
| `docs/ENGINEERING_LEARNINGS.md` | Durable lessons from observed failures |
| `docs/feature-briefs-backlog/` | Owner-approved active milestone scope |
| `docs/roadmap/` | Candidate and deferred ideas |
| `docs/ux-experiments/` | UX Lab decisions and lifecycle records; `LAB_SELECTIONS.json` is the tracked canonical handoff and implementation history |
| `docs/operations/deployment-flow.md` | Canonical canary, production, monitoring, and rollback runbook |
| `docs/operations/backup-recovery.md` | Guarded backup and restore drill |
| `docs/operations/gcp-billing-guardrails.md` | Reproducible Google Cloud budget, quota, and billing-shutoff setup |
| `docs/operations/azure-billing-guardrails.md` | Reproducible Azure budget and alert setup, including hard-cap limitations |
| `infra/billing-guardrails.json` | Owner-facing cloud service state, budgets, quotas, account identifiers, local Maps browser key with no HTTP referrer restriction, and hosted canary/prod browser-key HTTP referrers |
| `infra/{gcp,azure}/apply-billing-guardrails.ps1` | Idempotent cross-platform guardrail provisioning scripts |
| `infra/gcp/set-google-places-access.ps1` | Immediate no-deployment Places Service Usage control and central desired-state apply |
| `infra/azure/set-azure-services-access.ps1` | Reversible Azure usage and serving-only control for `local`, `canary`, `prod`, or all allowlisted Tripplanner resource groups; disable is immediate, enable is approval-gated, shared Cosmos changes only with a full `all`, and no resource or data is deleted |
| `scripts/dev/emergency-bringdown.ps1` | Reversible canary/production serving stop over the Azure control's serving-only mode; status by default, immediate down, approval-gated up, and no dependency or data changes |
| `infra/show-billing-status.ps1` | Read-only month-to-date spend report for both clouds |
| `infra/gcp/billing-shutoff/` | Cloud Function that detaches billing when the global GCP budget breaks |
| `docs/development/new-machine-setup.md` | Canonical one-click Windows/macOS environment recreation and manual sign-in steps |
| `docs/development/parallel-agent-development.md` | Sandbox lifecycle and promotion workflow |
| `infra/` | Azure IaC and approval-gated operational scripts |
| `scripts/README.md` | Developer workflow and utility script ownership |
| `scripts/win/user/` | Windows owner-facing run and prompt-log launchers |
| `scripts/win/user/sandbox/` | Windows owner-facing sandbox launchers (new, run, serve, stop, update, promote, discard, list) |
| `scripts/win/user/testing/` | Windows owner-facing suite-health launcher (full pytest + vitest run against the known-failure baseline) |
| `scripts/win/canary/` | Windows owner-facing launcher for the canary deployment |
| `scripts/win/prod/` | Windows owner-facing launchers for the approval-gated production deployment and rollback |
| `scripts/mac/` | macOS launcher equivalents with the same subfolder layout and base names |
| `scripts/dev/` | Local stack, feature sandbox, prompt-log, and UI snapshot engines |
| `scripts/` | Local setup, smoke, migration, and diagnostic helpers |
| `scripts/win/Setup-Tripplanner-Dev.cmd` | One-click full Windows developer environment setup |
| `scripts/mac/Setup-Tripplanner-Dev.command` | One-click full macOS developer environment setup |
| `scripts/dev/lib/setup-tool-detection.ps1` | Shared Windows install-location discovery and fail-closed winget installed-package checks |
| `tests/` | Python unit and integration tests |
| `docs/reference/` | Indexed owner inputs, decision history, and dated technical snapshots |

## Validation Commands

Run the narrowest command that exercises the changed ownership boundary.

```powershell
# Explain and select tests for all changes relative to the branch baseline
python scripts/dev/test_selection.py --base origin/master

# Select the executable proofs for one reported behavior
python scripts/dev/test_selection.py --behavior EB-PLAN-001

# Direct Python target during the development loop
.venv\Scripts\python.exe -m pytest -q tests/test_graph_policy.py

# Python integration tier
.venv\Scripts\python.exe -m pytest -q -m integration

# Python complete suite (fixed worker count avoids the oversubscription
# `-n auto` hits when several sandboxes/dev stacks are already running;
# kept low because higher counts flake timing/iteration-budgeted tests
# under real concurrent load)
#
# NOT a local gate: the complete suites are suspended from merge/promote/sync by
# config/environments/local.env and run periodically on master through
# scripts/dev/suite-health.ps1. See docs/development/testing.md.
.venv\Scripts\python.exe -m pytest -q -n 2

# Python lint
.venv\Scripts\python.exe -m ruff check src tests

# Frontend typecheck and unit tests
npm --prefix frontend run typecheck
npm --prefix frontend run test:unit

# Frontend ownership-specific or complete tests
npm --prefix frontend run test:labs
npm --prefix frontend run test:inspector
npm --prefix frontend run test:all

# Frontend production build
npm --prefix frontend run build

# Shared client is source-only; validate it through its frontend/mobile consumers.
# Mobile typecheck and lint
npm --prefix mobile run typecheck
npm --prefix mobile run lint

# Documentation/patch hygiene
git diff --check
```

Use focused pytest targets or frontend tests during iteration. Workers use
the fail-closed selector and server-free validation unless the owner explicitly
authorizes stack changes. Sandbox promotion, multiagent integration, branch
convergence, and release remain complete-suite publication gates. The detailed
workflow is [development/testing.md](development/testing.md).
MasterAgent in the primary workspace owns local stack lifecycle and manual-test health.

## Deployment and Operations

The release procedure is [operations/deployment-flow.md](operations/deployment-flow.md).
Infrastructure topology and script ownership are in [infra/README.md](../infra/README.md).

`frontend/scripts/hosted-maps-smoke.mjs` owns the live Maps authorization smoke
and authenticated destination overview read. Its `destination-photo-contract.mjs`
helper verifies photo payload/URL shape without requesting expiring CDN links;
`destination-photo-contract.test.mjs` runs with Node's built-in test runner.

The non-negotiable gates are:

- Image publication is manual.
- Canary builds and tests an immutable Git-SHA image.
- Production promotes the exact canary-tested image without rebuilding.
- Production requires the exact `APPROVE_PROD_DEPLOYMENT` phrase and owner approval.
- Rollback activates a prior revision and does not undo data writes.
- Azure OpenAI data-plane API version is `2024-10-21`; `2024-11-20` is a model
  snapshot, not a valid API version.

## Change Routing

| Change | Start here | Also verify |
| --- | --- | --- |
| Agent/tool behavior | `graph.py`, owning tool, nearby tests | Prompt and SSE effects |
| API or identity | `api.py`, shared client contract | Web/native consumers and authorization tests |
| Trip display semantics | `web/trip_view.py` | Web/native rendering and persisted revision |
| Web interaction | Owning component/hook | `App.tsx` state ownership and e2e behavior |
| Native interaction | Owning screen/provider | Shared client compatibility |
| Persistence | Persistence interface and selected implementation | Both local and Cosmos behavior |
| Azure resources | Owning Bicep/script | Dry run, canary flow, environment isolation |
| Product scope | `PRODUCT.md` or owner-edited feature brief | Requirements baseline after implementation |
| Capability status | `REQUIREMENTS.md` | Append dated decision when relevant |

Update this map only when ownership, contracts, repository structure, or canonical
commands change. Do not turn it into a release diary or duplicate feature status.

### Incremental evaluation and corpus lifecycle

The audit CLI defaults to active artifacts and reuses completed evaluator results.
`harness/incremental.py` executes selected families from `evals/suite.py`;
`harness/results.py` persists content-addressed inputs/evidence, checksummed immutable
execution receipts and replaceable cache pointers; `harness/lifecycle.py` owns
artifact selection and evidence-linked fix verification. A case is a stable logical
scenario, an artifact is its exact input snapshot, and a result is one evaluator
execution. These identities are deliberately separate.

`python scripts/dev/trip_audit.py --input path/to/case.json` evaluates only the
specified file (repeatable); it does not discover databases or other trips. A bare
plan is accepted, or an envelope with `case_id`, `plan`, `places`, `request`,
`preferences`, `final_reply`, `steps`, and `generation`. Use a stable `case_id` for
successive versions of one user trip. `places` uses existing `name|city` facts;
`generation.generated_by_commit` records the actual producer commit. Missing
request, trace or producer metadata is not invented.

Use `--evaluator plan`, `human`, `render`, or `metamorphic` (repeatable) to select
families, `--force` to rerun, and `--selection active|historical|regression|all`
to select artifact lifecycle states. `--all` still means display known findings.
The direct Python audit API retains uncached/all behavior unless a `state_root`
is supplied; the inspector retains that compatibility path.

Lifecycle lives in `corpus/evaluation-lifecycle.json`. Mark an artifact using
`--set-state historical --artifact <report-artifact-id> --reason "obsolete output"`.
Superseded state also requires `--superseded-by <successor-artifact-id>`; regression
state keeps useful failures opt-in. Debug intermediate revisions default historical;
other artifacts default active until explicitly classified. An old producer SHA
alone never retires a current user trip. Exclusion preserves original evidence and
cannot establish that a defect is fixed.

Private state defaults to the audit report root's `audit/state/` (override with
`--state-root`). Inputs may contain user data; state is ignored by Git and has no
automatic retention cleanup. Keys include exact input, applicable evidence/ratings,
evaluator settings, schema, Python source content, installed package versions,
Python/platform and effective settings digest. Only the digest of settings is
persisted. Source hashing is intentionally conservative: Python edits invalidate
all families; documentation-only commits do not. Human rating changes invalidate
only the relevant human evaluation. Corrupt receipts and execution errors rerun;
missing evidence remains explicit and never becomes a pass.

Reports retain cached failures, execution/reuse/error/insufficient counts, excluded
artifacts and occurrence status. A known occurrence does not trigger another new
finding exit (exit 0 means no new actionable findings, not a passing trip). New or
recurring findings exit 1; errors/empty source input exit 2. Partial runs cannot
claim resolution. Coverage counts require a completed selected family; missing
stored coordinates for itinerary stops conservatively make geographic families
incomplete. This is stored-evidence coverage, not factual verification against a
live provider. Reports compare only matching corpus, selection and evaluator
input/configuration identities; code changes may therefore be non-comparable.

After a preventive fix, evaluate on the clean fix commit and retain both result
IDs. Use `--verify-fix "<rule>|<symptom>" --before-result <id> --after-result <id>
--verification-kind replay --fix-commit <full-sha> --issue <url>` (one command).
Replay requires the same case/artifact/evaluator, unchanged evidence/ratings and changed implementation;
`regenerated` requires a different artifact explicitly produced by that fix commit.
Both require unchanged evaluator configuration and a fully passing after receipt.
Use `--force` if a reused result predates the commit to certify. Verification links
evidence without repairing trips or closing issues. A fresh recurrence bypasses
an accepted baseline; the original regenerated-away failure stays historical.

Reusable candidates added here: canonical hashing, atomic receipt persistence,
cache validation and execution accounting. Extract these only after injecting the
application source/settings fingerprint and stabilizing generic result schemas.
Trip case adaptation, stop coverage, lifecycle defaults and finding policy remain
application-owned. LLM judging, paid refresh, finer dependency fingerprints and
cross-process execution locking remain later work. Proof:
`tests/test_incremental_evaluation.py` plus existing audit and boundary tests.

### Whole-itinerary model judging (milestone 3)

`evals/judge.py` owns rubric `itinerary-v1`, strict structured assessments,
JSON Pointer/quote validation, conservative abstention, derived overall scores
and human comparison. `harness/judge_transport.py` owns the independently
configured OpenAI/Azure Chat Completions structured-output adapter;
`harness/judging.py` owns execution, result reuse, local locking and spend
reservations. Normal audits and the inspector remain offline. The optional CLI
judge is not part of graph completion gates and cannot certify a preventive fix.

The eight dimensions reuse existing human concepts: scenario/preference fidelity,
budget evidence, destination specificity, memorable moments, narrative coherence,
meal quality, intentional free time and repetition. Each score is 1–5 with anchored
meaning, rationale and checked evidence references. Missing original intent forces
fidelity/budget abstention. Missing evidence yields `unverified`, not a pass.
Only budget applicability can be `not_applicable`. The overall score is the equally
weighted mean of scored dimensions, and is absent if any dimension is unverified.
Receipt pass/fail is advisory (any score <=2 means fail), never a production gate.
Quote validation establishes that cited text exists, not that a model's reasoning
or the underlying trip facts are correct. Prompt isolation reduces instruction
injection risk but does not prove immunity.

Create a private JSON profile with these fields (replace every placeholder and
zero rate before use; zero pricing is rejected):

```json
{
  "provider": "azure",
  "model": "YOUR_JUDGE_DEPLOYMENT",
  "model_revision": "ACTUAL_PINNED_MODEL_VERSION",
  "api_key_env": "AZURE_OPENAI_API_KEY",
  "endpoint_env": "AZURE_OPENAI_ENDPOINT",
  "api_version": "2024-10-21",
  "input_usd_per_million": 0,
  "output_usd_per_million": 0,
  "price_reference": "YOUR_CURRENT_PROVIDER_PRICE_SOURCE_AND_DATE",
  "cumulative_cap_inr": 100,
  "max_completion_tokens": 4096,
  "max_input_bytes": 100000
}
```

For direct OpenAI use `provider: openai`, an accessible structured-output model
ID and `api_key_env: OPENAI_API_KEY`. Azure can reuse existing credentials with
an independently selected deployment; a second API key is not intrinsically
required. Model/API compatibility is checked by the provider, with unsupported
requests reported as errors. No strongest-model default or quality claim is baked
in. Pin the actual model snapshot/deployment version and update `model_revision`
when it changes; a moving alias cannot guarantee cache freshness across provider
updates. Profile JSON rejects unknown fields, including inline API keys.

From the project root, preview with the same corpus selection or explicit inputs:

```text
python scripts/dev/trip_audit.py --input path/to/trip.json --judge-profile path/to/judge.json
python scripts/dev/trip_audit.py --selection active --judge-profile path/to/judge.json --allow-judge-spend --judge-budget-inr 20
```

The first command reads cached judgements and estimates missing work without a
model call. The second explicitly authorises calls within INR run/cumulative caps;
use `--input` there too to restrict a live calibration run. `--force` only permits
new calls when spend is also authorised. Low advisory scores do not alter audit
finding exit semantics; errors or unfinished live work due to caps return exit 2.
Judgements appear in `evaluation.judge` in JSON and dated report markdown, with
per-artifact overall scores, coverage, returned model, request ID, usage, cost,
executed/reused/pending/error counts. Current inspector UI does not render these
new scores; UI consolidation remains milestone 5.

Judge state is separate under `<state-root>/judge/`. It retains exact prompt,
rubric, inputs, outputs and checksum-protected receipts. These are private data,
ignored by Git under the default audit/state path. Never commit custom state roots
or credentials. Reuse depends on exact artifact/evidence, scoring profile, rubric,
judge implementation and SDK/schema versions. Human ratings, budget caps and price
updates do not invalidate a judgement; cached costs preserve their original rates.
Application changes outside the judge do not invalidate unchanged judge evidence.

An exclusive local lock serializes judge runs sharing this state root. The local
`judge-spend.json` reserves a conservative UTF-8-byte/token bound plus protocol
headroom and the output-token ceiling before calling. SDK retries are disabled.
Known token usage reconciles at the supplied rates; missing usage and uncertain
errors retain the reservation. Pricing and FX are estimates, not provider invoices;
keep rates current. The sanctioned `cost_model.usd_to_inr` conversion is used.
Caps apply to this local judge ledger (including multiple profiles), independently
of runtime and corpus-generation ledgers. Keep one stable state root: deleting or
changing it resets local accounting. The persisted cap never silently increases;
raising it requires an explicit ledger policy edit after reviewing spend. Corrupt
ledgers stop execution. After a process crash, verify that no judge process is
active before removing its stale `judge.lock`; preserve outstanding reservations.
Distributed execution/account-wide billing limits are not implemented here.

Human comparison is optional and does not call a model. Pass
`--judge-human-ratings path/to/ratings.json` with `rubric_version: itinerary-v1`
and `ratings: {"<exact-artifact-id>": {"<dimension-key>": 1}}` (scores 1–5).
This is deliberately separate from legacy logical-trip human gates, which can
span artifact versions. Reports show paired count, mean absolute error and
>=2-point disagreements. No paired human evidence means `not_calibrated`;
`compared` is not certification of judge reliability. Score a representative
human reference set before relying on a cheaper judge or comparing stronger ones.
Step judging and automated model routing remain milestones 4 and 5.

Reusable candidates: structured assessment contracts, versioned rubric identity,
evidence citation validation, paired-score comparisons and reserve/reconcile
execution. Extraction still needs generic input schemas, currency/transport
injection and a second consumer; trip rubric and applicability rules stay local.
Tests: `tests/test_itinerary_judge.py`, incremental evaluation and boundary suites.
No paid calls are required for those tests. Design references:
[Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
and [evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices).


### Azure migration safety and data-copy boundaries

`infra/migration/common.ps1` owns source-retirement guards, manifest-bound resume
checks and per-subscription CLI credential routing. Azure copy phases call
`scripts/cosmos_copy.py --all-containers` for schema-checked full discovery,
per-container expiry preservation, a target-before snapshot and exact content
verification. This mode never deletes source or target items; target-only data
blocks exact migration. Legacy backup/recovery has its separate fixed-container
format. See `infra/migration/README.md` and issue #362 for the pending return
migration and the required live inventory/other-data/cutover checks.
