# Engineering Learnings

Durable architectural and travel-domain lessons learned while building tripplanner.
This is a joint working log for decisions that should shape future features and
fixes. Keep entries concise, generalizable, and tied to observed behavior.

## How to find the lesson you need

121 entries and growing, append-only, newest at the tail. Do not read it
top to bottom, and do not skim only the recent entries — the lesson that applies
to the file you are editing is as likely to be three years old as three days.

**Search by bare module or symbol name, not by path.** Entries name things the
way the code does — `trip_view`, `graph_policy`, `_place_coords`, `http_client` —
and no entry contains a full `src/tripplanner/...` path:

```powershell
Select-String -Path docs/ENGINEERING_LEARNINGS.md -Pattern "trip_view" -Context 2,8
```

Do this before changing an unfamiliar module. Several entries exist precisely
because someone rediscovered the hard way what one of them already recorded.

Entries are dated `## YYYY-MM-DD - Title`. Append at the tail; never renumber,
reorder, or rewrite an existing entry — `.gitattributes` sets `merge=union` on
this file so concurrent appends from different lanes both survive.

## 2026-08-05 - Split Modules at the Substitution Boundary

- A module can only be split where its callers do not reach inside it. Tests
  substitute `_place_coords`, `_airport_pin`, `_maps_browser_key` and
  `get_settings` on `trip_view`'s own namespace, so any extracted module that
  called them directly would silently bypass the substitution. The facade must
  resolve those dependencies itself and pass the resolved values in; the
  extracted module then does pure assembly and needs no test seams of its own.
- Prefer in-module helper extraction when a function's dependencies are mostly
  private helpers of the same module. Moving `build_itinerary` to a new file
  would have required importing a dozen private names across a new boundary;
  decomposing it in place into named steps removed the same complexity with
  none of the coupling.
- Duplicated accumulation is a reliable dead-code signal. The per-day coordinate
  list was built twice and the first result was unconditionally discarded before
  use — visible only once the enclosing 371-line function was read end to end.
## 2026-08-05 - A Shared "Last Run" Log Is a Lock, Not a Log

- Every entry-point script wrote its transcript to one fixed `logs/last-run/<script>.log`.
  That held while runs were serial. The moment a sandbox could be served in the
  background, its transcript stayed open for hours and every other invocation of the
  same script lost its log to a file lock — including the runs most likely to need
  diagnosing.
- Key the transcript by whatever makes the run distinct, not by the script name:
  sandbox runs by slug plus verb, the dev stack by API port. The canonical stack keeps
  its original name so existing habits and docs still point at the right file.
- Anything reaching a filesystem path before validation must be sanitised there.
  The sandbox slug names the log file before `Assert-Slug` ever sees it.

## 2026-08-05 - Verify Against a Running Endpoint, Not Just the Suite

- A blocking runner is not servable. `dev-spa.ps1` holds the terminal on
  `npm run dev` and tears the stack down in its `finally`, so the sandbox
  workflow could create an environment nobody could probe without a second
  window. Wrapping the existing runner in a detached process and waiting on its
  endpoints beat modifying the runner to background itself.
- Probe local dev servers by name, never by literal `127.0.0.1`. Vite binds
  `::1` only while uvicorn binds `127.0.0.1`, so a hardcoded IPv4 health check
  reported a perfectly healthy SPA as down. `localhost` lets the resolver try
  both families.
- Readiness budgets must match the slowest first-run path. A fresh sandbox
  installs frontend dependencies before Vite binds, so a timeout tuned to a warm
  start reports a false failure on exactly the run that matters most.
- Unit tests proved the refactored view-model assembly was consistent; only the
  live endpoints proved the day routes, legs, schedules, and hotel anchors it
  produces are still complete. Both are needed.

## 2026-08-05 - Recovery Belongs in the Flow That Broke

- A recovery step that exists only as a separate command is a step the owner has
  to notice, remember, and run. The conflict resolver was already scripted and
  non-interactive, yet every routine conflict still stalled a sync until someone
  invoked it by hand. Automation is not finished when the capability exists; it
  is finished when the failing flow calls it.
- Retry on state, not on an error message. The all-worktrees launcher aggregates
  per-lane errors into its own summary, so matching `SYNC_CONFLICT_PENDING` in
  the exception text silently missed the very case that needed help. Asking git
  whether unresolved markers exist works no matter who rewrapped the message.
- Automatic retry must be narrow enough to stay honest. A retry that fires on any
  failure would re-run a merge whose validation gate just failed and eventually
  let it through. Retrying only when a conflict is actually pending keeps the
  test gate authoritative, and Copilot stays denied `git push` so it can never
  publish what it edited.

## 2026-08-05 - Keep the Run Before the One That Failed

- Every launcher transcript was written with `Start-Transcript -Force`, so each
  run destroyed the only record of the previous one. Debugging a sync usually
  means comparing the failing run against the last good one, which is exactly the
  file the failing run had just overwritten.
- Two generations of history are cheap and enough. Rotating `<name>.log` to
  `.1.log` and `.2.log` costs nothing and removes a whole class of "please run it
  again so I can see the error" round trips.

## 2026-08-05 - A Gate Must Reproduce the Environment It Judges

- Integration validation ran pytest in a fresh merge worktree, where git-ignored
  local configuration like `.env` does not exist. Settings-dependent tests failed
  there and passed everywhere else, so the gate reported confident regressions
  that no commit had caused. Seed a validation sandbox from the primary checkout.
- A false regression is worse than a noisy one: it blocks the merge and, on the
  next clean pass, writes phantom ids into the baseline that then mask real
  failures. Verify a suspected regression against the same code in a known-good
  checkout before attributing it to the change under test.
- The bisect that matters is environment versus code. Swapping only `src` between
  the two trees, holding the test file and working directory constant, disproved
  the code theory in one run and pointed straight at the missing config.

## 2026-08-05 - A Merge Driver Only Helps Once It Is Declared

- Append-only logs kept conflicting even though the repository already used Git's
  union driver, because the attribute named only two of the three files. Union is
  not a policy the tooling infers; it applies strictly per declared path. Confirm
  coverage with `git check-attr merge -- <path>` rather than assuming it.
- Union is correct only while every writer appends. The moment an agent edits or
  reflows an existing entry, union keeps both versions silently, which is a
  quieter and worse failure than a conflict. Pair the attribute with a written
  rule that entries are immutable once recorded.
- Structured documents that agents genuinely revise must stay conflict-visible.
  The safe test is whether two lanes' versions of the file are always meant to be
  concatenated; if not, the file does not belong in the union list.

## 2026-08-05 - An Empty Gate State Must Not Read as an Absent One

- A regression gate has three distinct states — no baseline, green baseline, and
  known failures — and collapsing the middle one into the first turns the gate off
  exactly when it should be strictest. The clean run seeds; the next real
  regression is then absorbed as "pre-existing" and never blocks.
- In PowerShell this happened silently: `return @($data.failures)` unrolls an empty
  array to `$null`, so a green baseline read back as "no baseline". Return `, $ids`
  when a collection's emptiness carries meaning.
- The visible symptom was a recurring warning about failures that already passed.
  The warning was the artifact; the real defect was a gate that had stopped
  blocking. Treat a nagging false warning as a signal to check what it guards.

## 2026-08-05 - Pin Every Package Source the Image Build Touches

- The corporate network TLS-blocks the PyPI CDN (`files.pythonhosted.org`) while
  `pypi.org` itself still answers, so a package index that resolves is not proof
  that its downloads will. Verify the download host, not just the index.
- This is host-wide, not container-specific. Reproducing the failure on the host
  before blaming Docker avoids a long detour through image and cache theories.
- The build reached the same failure twice because only npm had been routed to
  the 1ES public mirror. When one ecosystem needs a mirror, route every ecosystem
  the image build touches; a partial fix reads as fixed until the next clean build.
- Read `logs/last-run/<script>.log` first. The canary transcript named the failing
  step immediately, but not the underlying tool output, so rerun the tool directly
  with plain progress to get the real error.

## 2026-08-05 - Reconcile Sync State With Git State

- A successful branch update can still fail while restoring a safety stash. That
  leaves unmerged index entries without `MERGE_HEAD`, so recovery must model stash
  conflicts separately and must not commit or push the restored local edits.
- A sidecar pending-state file is a recovery aid, not the source of truth. Before
  syncing or resolving, reconcile it with Git's unmerged indexes so interruption
  or stale metadata cannot make the resolver falsely report that nothing is pending.
- Concurrent tail appends to owner-authored chronological logs should use Git's
  union driver; semantic resolution adds risk without useful conflict information.

## 2026-08-05 - A Transcript Only Sees What PowerShell Writes

- `Start-Transcript` records the PowerShell host's own output. An unpiped native
  process inherits the console handles and writes past the transcript, so the
  failing output an operator reads on screen never reaches the log file.
- Stream long external tools through PowerShell (`Invoke-LoggedNative`) so their
  merged stdout and stderr land in the run log. Docker and the Azure CLI degrade
  to line-oriented output when they are not attached to a terminal, which is the
  better form for a log anyway.
- Redirecting native stderr with `2>&1` yields error records, so a caller running
  under `$ErrorActionPreference = "Stop"` terminates on the first progress line.
  Capture wrappers must relax that preference locally and check the exit code.
- A log without a start stamp, an outcome, and an elapsed time cannot answer when
  a run happened or how far it got. Emit those from the shared logging entry
  point, not per script.

## 2026-08-03 - Keep Display Identity Authoritative Across Surfaces

- Provider metadata may enrich authoritative itinerary places, but a first search
  result must not rename or relocate a stop without a plausible identity match.
- Aggregate day focus and exact-place focus are different selection states. Test
  viewport, itinerary highlight, and details-tile context together so one surface
  cannot retain stale place state after another moves correctly.
- Shared concepts need shared normalization and formatting. Exact hotel strings,
  pin IDs, and duplicate duration formatters create cross-surface regressions even
  when each component looks locally correct.
- Hotel aliases can differ by omitted locality as well as spelling or generic
  property words. Compare meaningful property-name tokens across every labeling
  surface while preserving fully qualified same-brand hotels in different cities.
- Persisted mode fields and display names are independent evidence. Normalize them
  once before deriving terminal expansion, clickability, or map edges; requiring a
  magic `Drive:` prefix makes valid saved car legs disappear from interaction.
- Parse transport wording before splitting route endpoints. Otherwise labels such
  as `Drive from A to B` create a fake `Drive from A` origin and only appear to
  work on days where a carried hotel later happens to replace that bad endpoint.
- Transfer chronology crosses day boundaries. If a later transfer omits its origin
  stay, carry the prior active hotel into both itinerary and map derivation rather
  than inventing a city origin in one pane or dropping the endpoint in the other.
- A transfer mode applies to an ordered journey, not only the first edge after its
  label. Preserve it through authored scenic and meal waypoints until the
  destination stay, and calculate guidance from that same complete path.
- Grounded route distance and duration are persisted domain data, not display
  labels. Preserve them through normalization and allocate the same exact totals
  across itinerary and map waypoint legs; independent geometric estimates make
  two correct-looking surfaces contradict each other.
- An inter-city road journey is independently focusable domain data, not a
  day-number display mode. Give every Drive or Bus circuit a stable identity,
  explicit scenic/meal waypoint roles, ordered pins and legs, and authoritative
  route metrics. Filtering a day route cannot reliably distinguish that journey
  from destination-local geometry.
- Build each road circuit from its own resolved endpoints, not from
  opportunistically tagged day-route legs. Reconstructing a circuit from legs that
  only get tagged when a following non-terminal place pin appears silently drops
  every journey whose destination is a terminal (hotel-to-airport departures) or the
  next transfer (chained drives), so the circuit never maps and never zooms.
  Resolve origin (prior place pin, carried stay, or parsed origin), on-the-way
  waypoints, and destination (next hotel, the next transfer's origin terminal, or
  parsed destination) directly for every road-transfer row.
- A focus fit must always be consumed. When a drive-circuit fit can fail because
  the circuit is missing or unbuilt, fall back to the day-route fit instead of
  leaving the pending focus set, or the map silently retries the same failure on
  every redraw and never frames the drive.
- Resolve typed hotel identity before generic partial-name matching. Shared words
  such as Hotel, Resort, or a locality can otherwise attach a day's circuit to a
  different selected stay and silently remove its real endpoints.

## 2026-08-03 - Require Native Environment Selection

- A hardcoded production fallback turns missing development configuration into
  real production traffic. Native builds must select their API environment
  explicitly and fail during startup when it is absent.
- Keep public endpoint selection in build configuration, not source code. Test
  normalization and missing-value behavior at the shared client boundary.

## 2026-08-03 - Long Agent Work Needs Two Completion Boundaries

- Token streaming alone does not reassure a user during multi-minute tool and model
  work. Surface truthful domain milestones, one total elapsed clock, and a measured
  expected range in both the initiating pane and persistent workspace status.
- Agent completion and usable-screen completion are different events. Report loading
  after the terminal SSE event, and declare success only after the authoritative view
  refresh succeeds; otherwise retain the prior view and report the reload failure.
- Restarting elapsed time on every subtask hides the true wait. Keep one turn start,
  change only the milestone label, and never fabricate percentage-complete estimates.

## 2026-08-03 - Treat Trip Shape as a Deterministic Product Decision

- A global date-range fallback silently becomes a duration recommendation. It can
  produce sparse plans that satisfy minimum itinerary completeness while feeling
  obviously worse than manual planning.
- Keep explicit duration authoritative, but derive flexible duration from ranked
  place workload, travel overhead, partial-day capacity, destination scope, and
  the traveler's learned daily capacity. Persist the evidence and reasons.
- Validate both maximum fullness and minimum usefulness. Exempt genuine transfers,
  partial days, and deliberate leisure; never solve sparsity with low-value filler.
- Personal outcomes and platform aggregates are different trust domains. Personal
  pace can learn from stated post-trip feedback. Cross-user insight must be
  anonymized, versioned, cohort-gated, confidence-gated, and tightly bounded.

## 2026-08-02 - Bound Semantic Work Before Framework Recursion

- Framework recursion limits count graph nodes, not meaningful planning work. A
  normal agent/tool alternation can exhaust the limit after twelve tool phases
  even when every tool succeeds.
- Enforce a smaller domain-level tool-phase budget that reserves a terminal model
  round. Unexpected framework exhaustion should summarize persisted side effects
  instead of returning a generic error.
- A parallel provider batch is usable when any subquery returns grounded choices.
  Triggering a fallback because one city failed adds research and synthesis rounds
  without improving successful cities.
- Log model latency, prompt size, tokens, tool phase, forced-gate reason, and
  remaining-gap count together. Tool-only timing can misattribute more than 90%
  of a slow planning turn.

## 2026-08-02 - Preserve Compose Identity When Moving Files

- Docker Compose derives its project identity from the Compose file directory
  unless a project name is explicit. Moving a file can make a healthy existing
  container look unrelated and cause fixed container-name collisions.
- Preserve both project and volume identities when relocating stateful Compose
  services. Validate the resolved project and confirm the existing container is
  discovered before running `up`.

## 2026-08-01 - Budget Parallel Research Before Synthesis

- A parallel research batch can succeed at every provider and still fail when
  all verbose tool results are replayed into the next model call. Diagnose the
  terminal model response separately from tool health.
- Keep full tool results in graph state for persistence and diagnostics, but send
  bounded copies to synthesis. Distribute the budget across every result so a
  multi-city plan does not discard one destination entirely.
- Pair context reduction with bounded provider retries. Retries alone prolong a
  token-bucket failure, while truncating stored state would destroy evidence.

## 2026-07-31 - Synchronize Rejected Placeholders

- Filtering a placeholder from a selected-items collection does not remove the
  same placeholder from a separately persisted itinerary.
- When one concrete replacement is unambiguous, synchronize placeholder anchors
  even if the prior selected-items collection was empty. A normal old-to-new diff
  cannot detect a placeholder that was deliberately rejected from that collection.
- Validate both normalized selections and rendered itinerary occurrences; either
  can look correct while the other retains stale planning data.

## 2026-07-31 - Never Recover Create With Update

- Treat an explicit whole-trip request for a destination different from the active
  trip as a creation boundary before running any itinerary-completion gates.
- A fallback updater must prove that the same operation created the object it is
  repairing. Never apply parsed output to whichever unrelated object happens to be active.
- Prompt instructions are insufficient for identity-changing writes. Deterministic
  orchestration must establish the destination-specific trip before enrichment begins.
- Diagnose cross-object corruption from persisted operation identity plus tool telemetry:
  a completed turn can be operationally healthy while every update targets the wrong object.

## 2026-07-31 - New Intent Must Preempt Old Completion Gates

- An active domain object does not imply that every planning message mutates it.
  Explicit new-object language must enter the creation workflow even from an old
  object's scoped conversation.
- Once a required structured kickoff has been answered, force the create mutation.
  Prompt guidance alone can leave the user chatting against the prior object.
- New-object routing must run before quality/completion gates for the old object;
  otherwise an incomplete old state can capture and mutate a clearly separate request.

## 2026-07-30 - Validate Geographic Identity Before Persistence

- Preference fit, price, and luxury do not compensate for a hotel in the wrong
  destination. Preserve searched locality on normalized offers and selected plans.
- A search destination is query context, not proof of a returned property's physical
  location. Validate actual city, address, and country evidence independently.
- Reject explicit hotel locality mismatches atomically at the mutation boundary;
  a late finalization warning leaves every live workspace surface showing bad data.
- Prompt instructions should retain provider evidence, but deterministic persistence
  validation owns the invariant when the model strips or misreads that evidence.
- A selected-hotel replacement is incomplete until the structured itinerary anchors
  change in the same write; chat confirmation and selection metadata alone do not
  update itinerary or map truth.

## 2026-07-30 - Keep Deterministic Gates Cheap

- Measure model rounds separately from tool execution. A 49.5-second planning
  turn with 1.17 seconds of tool work is an orchestration problem, not a reason
  to optimize persistence or provider code.
- When the graph forces one tool, bind only that tool's schema. Resending every
  unrelated schema adds context cost without giving the model any real choice.
- Handle a known primary-provider outage inside the provider tool when a
  grounded fallback has the same contract. Requiring the model to notice the
  failure and choose the fallback adds a full inference round.

## 2026-07-30 - Preserve Provider Evidence Semantics

- Keep place identity/reviews separate from date-specific inventory evidence.
- A provider's activity from-price is not an exact party total, and an operating
  schedule is not a held quote. Preserve those distinctions in normalized models.
- Return affiliate deep links unchanged; provider attribution parameters are data,
  not URLs for the application to reconstruct.

## 2026-07-30 - Complete Persisted Defaults Across Provider Failure

- Enforce required defaults from persisted state, not from whether the model
  happened to call a research tool. A complete itinerary with a placeholder
  hotel is still incomplete even when the first update succeeded.
- A forced provider call is not a completion guarantee. Inspect its result and
  deterministically route known unavailable, empty, or error outcomes to a real
  fallback before forcing the final persistence step.
- Regression tests for agent completion must cover the sequence boundary:
  immediate draft, missing required default, primary-provider failure, fallback
  research, and the final persisted replacement.

## 2026-07-28 - Enforce Persistence at the Agent Boundary

- Prompt instructions are not a completion guarantee. If a newly created
  domain object requires a second mutating tool call before it is useful, make
  that call a graph-level completion gate rather than relying on prose or a
  best-effort response parser.
- A fallback updater cannot recover a missing create operation, and format-based
  parsing cannot recover prose that does not match its headings. Test recovery
  from an empty workspace, not only with the update tool mocked.
- Keep request-level and child-operation timers in separate variables. A reused
  closure variable can corrupt terminal telemetry or fail before the transport's
  final completion event, preventing client invalidation even after persistence.
- Completion gates should evaluate persisted domain quality after research, not
  merely whether an update tool was called once. Require researched choices to
  replace the first cut, but cap corrective retries so missing provider data
  degrades honestly instead of creating an infinite agent loop.

## 2026-07-28 - Performance Evidence Has Distinct Layers

- A hermetic in-process benchmark is a regression tripwire, not production
  capacity evidence. Keep real routing, identity, thread offload, and admission
  while replacing network, provider, and persistence variability.
- Rebuilding map markers, routes, labels, and listeners is synchronous main-thread
  work even when the underlying data is already loaded. Schedule that work after
  the focus-state paint and cancel superseded frames so rapid navigation builds
  only the latest requested scope.
- Deferred rendering tests should assert final visible state and geographic
  bounds, not the exact number or ordering of intermediate viewport fits.
- Use a conservative percentile ceiling with warmups and repeated samples to
  detect gross blocking or accidental network access without optimizing CI noise.
- Production SLO telemetry, Cosmos RU/throttling metrics, and billing reports
  answer different questions. Correlate them before changing code or capacity,
  and optimize only the bottleneck supported by repeated evidence.

## 2026-07-28 - Replay Intent, Not Stale Snapshots

- An ETag protects only the state it was read with. Reading a fresh ETag and then
  attaching it to an older full-document snapshot still loses concurrent data.
- Model each read-modify-write operation as semantic intent that can be replayed
  against a fresh body after a conditional create or replace conflict.
- Append-only transcripts need the exact completed turn as their write unit.
  Inferring a suffix from a capped full-history snapshot becomes ambiguous once
  the retained window shifts under a concurrent writer.
- Idempotent conflict retries need operation identity separate from message text.
  A bounded fingerprint ledger suppresses exact retries while preserving two
  legitimate identical turns that started from different transcript bases.
- Request identity must survive transport failure and storage-bucket migration.
  Let the caller retain it, persist completed/interrupted operation state, and
  return a completed replay before applying admission rules for new model work.
- Trip-scoped dedupe cannot replay after another tab changes the active trip.
  Keep a bounded principal operation index, persist completion there first, and
  use its original request text to repair a missing transcript on replay.
- Replay-before-admission still needs an abuse and lifecycle boundary. Throttle
  storage lookups separately from model work and count lookup/repair as active
  workspace access so deletion or identity migration cannot race data recreation.
- Identity adoption must merge all durable conversation state, not just visible
  messages for the active trip: include general and saved-trip buckets,
  interrupted request metadata, and completed replay results.
- Cross-document moves are not atomic just because both writes are conditional.
  Copy every newly observed source suffix, then delete only the exact source ETag;
  on conflict, reread and replay before considering cleanup complete. If the
  destination append fails after identity state changes, reconcile the retained
  source into the now-active destination on the next request.
- Default-valued settings need explicit ownership metadata. Sparse clients must
  send only edited fields, and identity adoption must transfer ownership only for
  guest values that actually contributed to the merged result.
- Account-scoped native reads need the same abort/generation guard as trip reads;
  otherwise a response from the prior identity can overwrite the signed-in view.

## 2026-07-30 - Cancellation Is Not Replay

- User cancellation belongs at the streaming transport boundary. Abort the active
  fetch/read, let server disconnect cleanup release admission, and recover the
  composer without failure telemetry or a same-request retry affordance.
- Token paints and transcript hydration are asynchronous writers. A cancelled turn
  must cancel queued token work, and initial history restoration must finish before
  accepting a new turn so stale rows cannot replace newer visible state.
- Chat edits cannot imply rollback when a prior turn may have persisted itinerary
  mutations. Preserve the audit trail and send revised text under a fresh operation
  identity as a corrective turn.

## 2026-07-28 - Bound Idempotency to the Provider Write

- A completed-response ledger does not close the crash window after provider
  acceptance but before local completion persistence. Carry one caller-owned
  operation ID through the API and into the provider's idempotency primitive.
- Never fail over to a second write provider after an ambiguous first-provider
  result. The fallback can turn one logical request into two real side effects.
- Providers without idempotency support can only offer at-most-once claiming.
  Persist the claim before sending and surface uncertainty instead of silently
  retrying an operation whose outcome cannot be proven.
- Bind request IDs to a fingerprint of principal-owned target and payload. A
  repeated key may replay the same operation but must reject changed content.

## 2026-07-28 - Recovery Requires Offline Evidence

- A database-to-database copy is migration tooling, not a backup, when restore
  still depends on the source remaining readable. Materialize a portable
  artifact and prove recovery from that artifact alone.
- Validate checksums and item counts before the first target write, then compare
  exact restored content. A successful write loop is not recovery evidence.
- Recovery tooling must make the dangerous target impossible by construction:
  reject live environment names, same coordinates, nonempty targets, missing
  containers, and partial scopes before restoring anything.
- Report RPO as artifact age and RTO as measured restore duration. A manual
  drill proves recoverability but does not imply continuous point-in-time backup.
- Generated summaries must validate both their durable input digest and the
  user-editable summary state observed before generation, or late model output can
  overwrite a concurrent user correction.

## 2026-07-26 - Cross-Surface Interaction Consistency

- One conceptual action must have one owner-level behavior across every surface.
  A day click in Itinerary and a day click in Map both mean aggregate day-circuit
  focus: clear exact-place selection, activate that day, fit the full route, and
  place the itinerary at the start of the day-level summary.
- An all-days map action is aggregate trip focus: clear exact-place and
  single-day circuit state, fit every circuit, and place the itinerary at its
  trip-level summary. Model this as an explicit summary target, not a fake Day 0.
- Exact-place focus and aggregate day focus are mutually exclusive modes. Do not
  let a component invent a representative-place side effect for a day-level action.
- Selection styling must be exclusive and visually distinct from status styling.
  Warnings, booking state, and "In trip" state must not make multiple rows look
  selected; only the current exact occurrence receives the selected card/marker
  treatment.
- When adding an interaction available in multiple panes or form factors, verify
  the same acceptance matrix everywhere: owning state, map viewport, itinerary
  current row, Details context, desktop wiring, and mobile wiring.
- Prefer shared App/workspace handlers over parallel component-local semantics.
  Local state may render the action, but it must not redefine what the action means.
- A completed agent turn is a trip-content invalidation boundary. Refreshing
  Details directly is insufficient when Map and Itinerary subscribe to a shared
  revision token; advance that token in the same owner-level completion handler
  so all mounted panes request the persisted plan concurrently.
- Rendered itinerary arrays are zero-based, but persisted occurrence identities
  are one-based. Translate once at the navigation boundary so repeated-place
  move/remove actions target the exact backend stop.
- A multi-surface refresh is one logical request generation. Share one abort
  signal across its reads and commit results only while that generation is
  current; otherwise an older trip can overwrite a newly selected one.

## 2026-07-26 - Itinerary Chronology Is One Contract

- Persisted stop-array order, displayed visit times, itinerary numbering, and map
  circuit order are four views of the same schedule. Validate them together.
- Route optimization or cross-day reflow invalidates old time slots. Reorder meals
  and visits coherently, then recompute times with duration and transfer buffers;
  never preserve stale times on moved stops.
- Reject model-authored duplicate or backwards visit times atomically. A warning
  after saving is too late because every downstream view will faithfully render
  contradictory source data.
- Provider-canonical place names may not match itinerary text. Route completion
  must use authoritative occurrence day/stop identity, not global pin insertion
  order, so name enrichment cannot reorder a circuit.
- Preserve the itinerary source name beside the provider-canonical map name.
  Exact focus and repeated-terminal occurrences must resolve through that alias;
  deleting it at serialization breaks cross-surface identity after enrichment.
- Map occurrence indexes must come from the rendered itinerary when presentation
  expands one persisted stop into multiple rows. Mixing raw indexes with rendered
  click indexes makes valid exact-stop focus requests silently miss their pin.
- Explicit airport names are self-locating provider queries. Appending the trip
  destination can resolve an origin airport to an unrelated destination-region
  airport, and the cache key must use the same unbiased query context.
- Geographic distance does not prove transit capability. A 10 km urban leg may
  support Metro in one city and not another; use a conservative Taxi fallback
  until a route source explicitly establishes transit service.
- Airport schedules need separate flight, preflight, and post-arrival clocks.
  Keep persisted/provider flight timing authoritative, label derived timing as
  estimated, and apply configurable check-in/security and baggage/exit buffers
  before calculating the next itinerary stop.

## 2026-07-26 - Persisted Services Need Runtime-State Recovery

- A persisted database volume can retain process locks after an abrupt container
  stop even when its data is healthy. Readiness must distinguish stale runtime
  state from corrupt data instead of waiting repeatedly or resetting the volume.
- PostgreSQL lock cleanup is safe only after proving no server process exists.
  Remove the complete runtime lock set, restart once, and preserve all database
  files; never turn automatic local startup into automatic data deletion.

## 2026-08-05 - Atomic Panel Switch And One Notice Channel

- A panel that intentionally keeps prior content while refetching becomes the
  visible tear in an otherwise atomic trip switch. Reset such caches during
  render when the identity prop changes; an effect-based clear still paints one
  stale frame after every other panel has already swapped.
- Long workspace operations need a single global notice channel with explicit
  ids, tone-based priority, and outcome replacement. Per-surface banners cannot
  express in-progress state and compete for the same screen space.
- Hold a workspace lock only across the state flip. Building read-only view
  models inside the lock lengthens the window enough for unrelated requests to
  collide, and the client should still retry once on a 409 using Retry-After.

## 2026-08-05 - Per-Call HTTP Clients Dominated Trip Switch Latency

- A cold trip switch spent 14.1s server-side. Profiling attributed 6.7s of
  self-time to TLS context setup: warming one destination issues ~60 Places
  calls, and `httpx.get`/`httpx.post` build, verify, and discard a client per
  call. A process-wide pooled client with keep-alive cut that path to 0.05s and
  the live switch to 0.3-1.4s. Route outbound HTTP through the shared client
  rather than the module-level convenience functions.
- Best-effort persistence must never run on the request thread. A single stalled
  cache upsert against the local emulator added 65s to a switch that had already
  produced its answer. Hand durable cache writes to a background writer and
  expose an explicit drain hook so tests can still assert on the store.
- Measure through the running endpoint, not the profiler alone: the profile
  named the hot function, but only the live switch showed how much of the wall
  clock the user actually felt.

## 2026-08-05 - Render-Phase State Resets Need A State Tracker, Not A Ref

- Resetting derived state when a prop changes must compare against a `useState`
  tracker, not a `useRef`. A ref mutates immediately, but React can discard a
  concurrent render and replay it from the last committed state: the queued
  `setState` resets are thrown away while the ref keeps the new value, so the
  reset never fires again. Console tracing showed exactly that - the retry render
  saw the cleared value, and a later render was back to the stale one.
- Unit tests passed on the ref version because React Testing Library renders
  synchronously and never discards a render. The bug only appeared in the running
  app during a trip switch, so verify render-timing fixes live, not just in
  vitest.
## 2026-08-05 - Partition Agent Logs Instead of Merging Them

- The shared owner prompt log conflicted on almost every parallel task, and each
  conflict invoked the Copilot CLI resolver to re-derive an answer nobody
  disputed. A log with no semantic content should never cost a model call.
- Union merge is a safety net, not a design. It survives concurrent appends, but
  it cannot stop two lanes from allocating the same entry number, and prepending
  newest-first forces every lane to read the shared file before writing.
- Partitioning removes the merge entirely: one file per lane means two lanes can
  never touch the same file. Prefer that over any merge strategy for a new
  agent-written log.
- Tail-append plus a timestamp identifier makes a log write a pure append. No
  read, no counter, no coordination, so the cheapest write is also the one that
  cannot conflict.
- The real conflicts came from the one file that was left off the union list.
  When a strategy depends on an allowlist, the omission is the defect, so derive
  the allowlist from a single source and have the tooling read it.

## 2026-08-05 - Colliding Refactors Are Redone On The Merged Base, Not Picked

- Two sandboxes split the same 520-line `build_map_view` in different
  directions: lab 14 pulled out `day_journey` and deleted the pending-intercity
  state machine, while the refactor sandbox moved the whole body, state machine
  included, into `map_view`. Git offered ours-or-theirs, and both answers were
  wrong: ours reintroduced deleted code, theirs threw away the extraction.
- The resolution that works is to take the already-merged side as the base and
  re-perform the other side's mechanical move on top of it. Here that meant
  keeping `trip_view`'s facade, then rewriting `map_view` to plan journeys
  through `day_journey` and keep only the pure assembly. Same tests, same
  behaviour, no resurrected code.
- The signal to look for before merging is a semantic collision rather than a
  textual one: grep the incoming branch for identifiers the base branch deleted.

## 2026-08-05 - A Merge Reported As Done Is Not A Merge Verified

- Promotion printed the discard hint straight after `gh pr merge` returned 0, so
  the agent asked the owner to discard a sandbox it had never re-inspected. The
  CLI's exit code only says the request was accepted: branch protection can queue
  the merge, and the validation step runs long enough for an editor or formatter
  to dirty the worktree after the initial clean-tree check.
- The last step of promotion now asks git, not the tool that did the work: the
  worktree is clean, the branch is pushed, and `origin/<base>..HEAD` is empty.
  Anything outstanding throws instead of printing the discard hint.
- Discard refuses on the same three conditions unless `-Force`, so the
  destructive verb re-derives safety itself rather than trusting that whoever
  called it had already promoted. Both verbs share one function, which is what
  keeps the two answers from drifting apart.

## 2026-08-08 - A Partial Tool Payload Must Merge, Not Replace

- `update_trip_plan` wrote `plan[key] = val` for every key, so when the model
  resubmitted only the day it had edited, `day_wise_itinerary` lost every other
  day. The owner saw a three-day trip collapse to Day 1 after asking for a cheaper
  hotel, and the obvious suspect was a stray UI filter — the frontend was innocent.
- A tool argument that names a whole collection is a claim about the whole
  collection only when the model means it to be. `_merge_itinerary_days` now
  treats a strictly shorter incoming list whose day numbers are a subset of the
  planned days as a partial edit, replaces those days in place, and keeps the rest.
  A same-length or longer list, an unnumbered day, or a day the plan does not have
  still replaces outright, because those are the shapes that mean "the trip changed".
- The merge is announced back to the model in the tool reply, so a genuine
  shortening is not silently refused: it reads the note and resends the full list.
- The general rule for any destructive tool write: decide replace-versus-merge from
  the payload's relationship to the stored value, never from the fact that the key
  was present.
## 2026-08-06 - A Held Transcript Silently Files Output Under Another Name

- A served sandbox holds its `-Run` transcript open for hours. A second run of
  the same verb could not open the file, `Start-RunLog` returned `$null` without
  registering anything, and the nested `dev-spa.ps1` then opened its own
  transcript. The run was not merely unlogged: its output was filed under
  `dev-spa-8110.log`, so the log that was read while debugging belonged to a
  different script.
- Registration and transcription are now separate. `Start-RunLog` always records
  a marker in `$global:TripplannerRunLog`, with a `Transcript` flag saying
  whether a transcript actually opened, so the nested-script guard holds even
  when logging fails. A locked shared file falls back to `<name>.pid<id>.log`
  instead of dropping the transcript, and those private files are pruned after
  three days.
- A process that already redirects its own output must opt out rather than
  compete for the shared file. `TRIPPLANNER_RUN_LOG=0` is set for the detached
  sandbox runner, which writes to `logs/sandbox/<name>.log` regardless.

## 2026-08-06 - Sandbox Discard Safety Is Relative To The Base

- A promoted sandbox was synchronized forward to current `master`, while its
  remote sandbox branch stayed at the merged feature tip. Comparing `HEAD` only
  to that stale remote falsely classified ordinary `master` commits as unpushed
  sandbox work and blocked discard.
- Destructive safety asks the actual loss question: is the worktree dirty, or
  does `origin/<base>..HEAD` contain commits? A lagging sandbox remote is harmless
  when every local commit is already in the base.
- Promotion records verification evidence before automatic teardown. If any
  cleanup step fails, the registry entry and promoted status remain visible for
  retry instead of reporting success and orphaning hidden resources.

## 2026-08-06 - UX Lab Status Is Not In The Repository

- Lab lifecycle state is owned by the machine-local decision store at
  `%LOCALAPPDATA%/Tripplanner/ux-labs/selections.json`, written by the Labs dev
  server. `labRecords.ts` only carries the fallback default. Reading the
  committed file alone reported ten open labs when four were open, one parked and
  the rest completed.
- Run `pwsh -File scripts/dev/show-lab-status.ps1` before quoting which labs are
  open. It prints live state beside the committed default and flags drift.
- The record now carries one status field: `defaultDisposition` is required and
  the displayed label is derived from it. A free-text `status` string, a separate
  `completedLabs` array, and a card that fell back to `In evaluation` whenever
  no decision was saved were three independent ways for the same lab to claim
  three different states.

## 2026-08-06 — UX Lab state is not review history

A mutable current selection cannot prove owner review. Every handoff save must append immutable option, notes, state, and time evidence. Lifecycle state is independently selectable and must not erase history. Implementation evidence is a separate append-only record linked to the handoff version.

## 2026-08-07 - Isolation Is A Promotion Boundary, Not A Synchronization Boundary

- A sandbox is isolated in execution, data, ports, and the direction in which
  its changes flow. It should still receive `master` frequently so integration
  conflicts are discovered while the feature context is fresh.
- "Sync all to latest" means every registered branch is current locally and on
  its remote. After receiving its own remote head and `master`, a sandbox update
  pushes the resulting committed head; a rejected non-fast-forward push is a
  failure and is never repaired with force.
- Regular synchronization never promotes sandbox commits into `master`. Only
  the explicit promote workflow validates, opens and merges the PR, verifies
  containment, and tears down the isolated environment.

## 2026-08-07 - An Invariant Nobody Reads Back Is Not A Guard

- The trip guard shipped with a working temporal invariant that would have
  caught a stop scheduled on top of an intercity drive. Nothing called
  `validate_plan` on the result of a rebalance, so the mutation reported
  success anyway. Writing the rule and enforcing the rule are separate pieces
  of work; a guard layer is only as strong as the point where its output is
  read. Report only the violations the edit itself introduced, so inherited
  flaws do not turn the check into noise.
- Special cases written for the trip's arrival and departure legs quietly
  applied to every journey. A day trip is transport too, and skipping "all
  transport" when computing occupancy told the scheduler that the hours the
  traveller spends in a car are free. Scope an exemption to the specific
  entities it was reasoned about, not to their kind.
- A stop moved to a different day carries a clock time that was chosen against
  a different day's shape. Relocation must invalidate the time, otherwise the
  stale value silently competes with whatever the new day already does at that
  hour.
- Constants borrowed from one mode of travel leak into others. A two-hour
  pre-departure buffer is an airport rule; applied to a drive it generated
  confident, wrong warnings. Make the threshold a function of the thing being
  boarded.
- Unit tests passing is not evidence the itinerary looks sane. Both defects in
  this layer were found by a throwaway probe that printed every day's stops,
  and neither was covered by an assertion until after it was seen.

## 2026-08-07 - A Rebalancer That Deletes Is Not A Rebalancer

Automatic day-rebalancing removed a stop the traveller had explicitly chosen when
a day went over its cap, and said so only in a passing alert. A crowded day is a
smaller problem than a choice that silently disappears. Displacement must be
relocation: ask the placement guard for another legal day, and if none exists,
leave the stop where it is and say that plainly. Capacity heuristics may reorder
user intent; they may not discard it.

A regression test that passes against the pre-fix code is not a regression test.
The first version of the relocation test drove the change through the normal
selection path, where the day never actually reached its cap, so it passed on the
old code and proved nothing. Verify every new regression test by stashing the fix
and watching it fail for the reason you expect, then restoring.

A status line that replaces its label loses the record of what was done. During a
multi-minute build, swapping "Searching hotels" for "Working out routes" leaves
the user with a single word and no sense of progress. Accumulating the stages that
genuinely ran is more informative than inventing a plausible-sounding sequence,
and unlike a scripted narrative it cannot lie about what the model is doing.

A notice that expires on a timer is a notice the user may never read. Outcomes now
persist until something newer replaces them or the user dismisses them, and carry a
headline plus a detail line so a consequence can be explained without truncating
the outcome.
## 2026-08-07 - Bootstrap From Current Shared Contracts

- Package-manager names are not stable contracts. PowerShell moved from a removed
  Homebrew cask and archived tap to a Core formula, while Docker's cask token was
  renamed; machine setup must encode current package type and migrate sources that
  can shadow the replacement.
- A fresh worker branch may predate the machine-setup fix needed to install it.
  Bootstrap shared dependencies from the current primary lockfile, then install
  the worker's own editable source, so stale lane metadata cannot block setup.
- Treat built-in editor extensions as installed. VS Code can omit them from
  `--list-extensions`; attempting to install an obsolete companion extension can
  instead trigger a downgrade conflict with the built-in version.

## 2026-08-07 - Keep Repository Package Sources Public

- Repository defaults, container builds, and committed lockfiles must resolve
  through public ecosystem registries rather than organization-specific mirrors.
- A corporate network workaround is machine-local configuration, not a portable
  project default. Preserve standard overrides such as `PIP_INDEX_URL` for
  constrained environments without encoding their private infrastructure.
- Audit resolved lockfile URLs as well as installer flags. Package managers may
  retain an old tarball host even when regeneration is given a different registry.

## 2026-08-07 - Compose Operational Paths With Platform APIs

- PowerShell providers may accept a Windows backslash on macOS while native tools
  receive it literally. A successful `Test-Path` therefore does not prove that
  the same string is valid for `git -C`, `code`, or another native process.
- Use `Join-Path` and `System.IO.Path` separators in shared infrastructure and
  developer scripts. Keep Windows and macOS on one implementation when that is a
  local, low-complexity change; surface the tradeoff before adding platform forks.

## 2026-08-07 - Process Exit Precedes Windows Handle Release

- Stopping a process does not guarantee Windows has released every handle by the
  time the stop command returns. A single immediate recursive delete can leave an
  empty worktree directory and falsely turn successful promotion into manual cleanup.
- Retry a destructive cleanup against observable state for a short bounded window.
  Preserve the registry entry and final operating-system error when the path truly
  remains locked, so the same cleanup operation can be retried safely.

## 2026-08-08 - A Marketing Page Cannot Be More Capable Than Its Engine

- The Lab 22 entry page was hand-written and quietly promised a whole-trip total,
  beaten prices, and priced rail on every hop. None of those exist. Generating the
  page from a captured real run removed the claims automatically, because a number
  the engine never produced has nowhere to come from.
- Capture the run, then derive the page. A capture also becomes a regression test
  for the engine's own honesty: three defects surfaced only when a real run was
  rendered, including a receipt that named Amadeus for a search it answered from
  Google Places metadata.
- Prefer the tool's own words on a public surface. When the agent wrote "no live
  room rate available for these dates", the page's job was to show it, not to
  paraphrase it into a number.

## 2026-08-08 - A Fuzzy Geocoder's Top Hit Is Not Evidence

- Document readiness demanded passports for the whole family on a Bengaluru-to-Goa
  trip. The gate was right and the data was wrong: `resolve_country` took the
  geocoder's first row, and Open-Meteo answers "Goa" with Genoa in Italy and
  "Bangalore" with a village in Sindh. The places the traveller meant are absent
  from the results entirely, so no ranking could have recovered them.
- A search endpoint that matches loosely returns near-misses, not alternatives.
  Require the returned name to equal the query before treating the row as an
  answer, and rank what survives by significance rather than by the order the
  service happened to return.
- When the correct answer can be missing from the source, the only honest
  outcomes are a confident match or "unknown". Resolving to unknown was already
  safe here because the caller stays silent without both countries; the defect
  was that the resolver had no way to express doubt.
- Tightening a resolver silences its callers, so check what else depended on the
  loose answer. A bare "Bangalore" no longer resolves, which would have muted
  genuinely international trips, so the origin falls back to the home country the
  user declared - better evidence than a guess either way.
- The stubbed unit tests passed throughout, because they returned one row with a
  country and no name. A fixture simpler than the real payload cannot fail the
  way production does; the bug was only visible against the live service.

## 2026-08-09 - Workflow State Is Repository Data, Not Machine Data

- UX Lab choices, handoff notes, implementation evidence, and lifecycle states
  were written only under the operating system's local data directory. A new
  machine therefore fell back to stale committed defaults and silently presented
  completed Labs as in progress, while the exact history remained on the old host.
- Keep workflow history in one tracked canonical record. A machine-local file may
  remain as a draft cache or migration source, but reads must union its immutable
  histories into the canonical record and prefer newer top-level state without
  dropping older notes.
- A fallback default is not synchronization. Make every UI and script writer touch
  the tracked record so an unsaved lifecycle change is visible in `git status` and
  travels through the same commit, review, and merge path as the implementation.

## 2026-08-09 - A Hard Gate Must Fail Closed

- PowerShell directory-link types are platform-specific: use a junction on
  Windows and a symbolic link on macOS/Linux. Suppressing a failed Windows-only
  junction on macOS made frontend validation disappear while the merged tree was
  still published.
- A validation step described as a hard gate must add a blocking failure when its
  installed dependencies cannot be reused. A warning plus success is an implicit
  bypass and gives stronger assurance than the run actually earned.

## 2026-08-10 - A Fallback That Returns Early Is Not A Fallback

- `search_flights_duffel` called the registry provider and then returned
  unconditionally, including on an empty result. The documented Duffel fallback
  below it was unreachable for every environment with a provider key set, so a
  provider with no coverage silently degraded to no flight prices at all. A
  chain step must return only on success; empty and error must fall through.
- Two vocabularies for the same fact will disagree. The provider runtime emitted
  `live_search`/`cached_live` while the receipt layer matched the literal string
  `"quote_status": "live"`, so genuinely live stay searches were recorded as
  unpriced evidence. Freshness states belong in one enum that every layer imports.
- Configuration that nothing reads is worse than no configuration. Six
  `*_CACHE_TTL_SEC` settings existed while the caches used hardcoded literals,
  advertising control that did not exist. Either wire a knob to its behavior or
  delete it.
- Money needs a unit before it needs a comparison. Ranking subtracted raw amounts
  from different currencies, so a fare in a weaker unit always looked worse. When
  a rate is unavailable, drop the money term instead of mixing units — a slower
  ranking is recoverable, a confidently wrong price is not.

## 2026-08-10 - Verify The Vendor Before Keeping The Adapter

- `providers/liteapi.py` carried `search_rails`, `search_coaches` and
  `search_ferries` posting to `trains/search`, `coaches/search` and
  `ferries/search`. LiteAPI's own endpoint index documents hotels and flights
  only; those three endpoints do not exist. Because provider adapters degrade to
  an empty list, the code would have failed silently forever. Removed. The same
  check confirmed the flight adapter is correct — `/flights/rates` is real and
  legs-based, exactly as implemented — so verification cuts both ways.
- An empty provider registry deserves a comment saying it is deliberate. Three
  empty dicts looked like an oversight and invited someone to "fix" them by
  wiring an unverified adapter.
- A total the model writes is not evidence. `total_cost` had no provider, no
  checked-at and no expiry, so a stale or invented figure was indistinguishable
  from a live quote. The ledger in `decisions/trip_cost.py` derives what is
  actually backed by a recorded check and names the rest as stale, unverified or
  unpriced.
- Respect an invariant before adding a feature that breaks it. Driving needed a
  cost, but the decision model states there is deliberately no estimated price
  tier. Modelled fuel therefore became `RunningCost` — a separate field that
  never enters `Price`, never joins a fare total and takes no part in ranking.

## 2026-08-10 - A Regional Fixture Is One Versioned Unit

- Replacing place names and currency strings inside one captured run creates a
  plausible-looking mixture whose route, hotels, decisions, and receipts no
  longer describe the same trip. Regional examples must be standalone artifacts.
- Validate relationships, not a blacklist: declared cities own route endpoints
  and hotels, hotel markers own day references, decisions belong to trip
  comparisons, money uses one currency, and entities declared by another market
  cannot appear in the rendered payload.
- Availability and freshness are separate concerns. Render the bundled artifact
  synchronously, fetch a complete active version opportunistically, and publish
  refreshes by writing every immutable document before replacing one manifest.

## 2026-08-11 - Authenticate the Registry Before Paying the Build Cost

- A cached Docker credential can exist after its token expires, so treating the
  credential store as proof of authentication defers a predictable failure until
  after an expensive image build.
- Release automation should establish a fresh registry session before building.
  Automatic credential fallback is valid only when both identity and required
  package scope are verified; otherwise fail with the exact refresh command.

## 2026-08-13 - A Matcher That Cannot Match Turns Its Invariants Off

- The trip envelope recognised its arrival and departure legs by looking for the
  plan's `destination` string inside a leg name. A regional trip names its real
  cities, so "Flight Bengaluru to Jaipur" never contains "Rajasthan" and the
  envelope came back empty. Nothing failed: leg ordering silently stopped
  running and the return-coverage invariant silently stopped firing, so a flight
  home landed mid-afternoon between two attractions and a missing return leg was
  never reported.
- Anchor on the fact that is always present. The traveller's home city appears on
  both bounding legs by definition, while the destination is a label that may
  describe a region, a country, or nothing the legs ever say.
- An invariant that returns early on unparseable input is indistinguishable from
  an invariant that passed. When a guard depends on a match, test the case where
  the match cannot succeed, or the guard will report health it never checked.

## 2026-08-13 - Validate Where the Write Happens, Not Where It Is Convenient

- The deterministic invariants existed and were correct, but `validate_plan` was
  reachable from exactly one mutation (`add_selection`). The tool that writes
  flights and whole itineraries never called it, so the guard that would have
  caught a stop stranded after the flight home simply never ran on the path that
  produced the defect. A rule enforced on one of five write paths is a rule the
  product does not have.
- Repair and detection belong together and belong at the persistence boundary.
  Ordering ran only as a side effect of a hotel change, which meant adding a
  flight reordered nothing. Anchoring both to the write makes the guarantee
  independent of which field the edit happened to touch.
- Stage a new invariant before it can block. Continuity (I9) reports on the edit
  that introduces it but does not gate completion, because a new rule meets its
  real false-positive rate on existing data, not in tests.
## 2026-08-13 - Remote-Call Cost Belongs to a Runtime, Not to Call Sites

- `httpx.get`/`httpx.post` build a throwaway client per call, so every provider
  request re-loaded the CA bundle and re-handshook TLS. The same defect existed
  one level up: a model client built per graph round re-handshook Azure OpenAI
  before every tool phase. Connection reuse is a property of the process, not of
  whichever call site was written last.
- A per-call `timeout=20` is not a budget, it is a tail. One sick dependency
  then costs twenty seconds on every attempt, repeatedly, for the whole turn.
  Latency budgets belong to the endpoint so they can be reasoned about together.
- Without a circuit breaker, a failing dependency keeps charging full timeout to
  every caller. Deriving the endpoint from the request URL means a newly added
  provider inherits pooling, budget, breaker, and telemetry with no registration,
  which is what keeps the pattern true as providers are added.
- Make the fail-fast error a subclass of the transport error the call sites
  already catch. An open circuit then degrades through the existing fallback
  path instead of needing a new branch at every provider.
- Composite responses assembled from unrelated sources cost their sum only
  because nobody made them concurrent. Fan them out; keep ordered fallback
  within a single capability sequential, because there the order is the policy.

## 2026-08-13 - An Owner Launcher Must Not Depend on the Inherited PATH

- A GUI-launched `.command` runs with a minimal PATH, and any process started
  from inside a running `brew` command inherits Homebrew's sanitized PATH, which
  substitutes the shim directory for the Homebrew bin directory. `pwsh` was
  installed and runnable in both cases; only the bare-name lookup failed.
- `brew shellenv` is a no-op inside a brew command context, so a `.zprofile` that
  relies on it cannot repair such a shell. Even a login shell stays broken, while
  a pristine `env -i` login shell works, which makes the fault look intermittent.
- Diagnose the launching process, not the shell: `ps eww -p <pid>` shows the PATH
  a GUI application actually holds and hands to every terminal it spawns.
- Owner-facing launchers resolve the interpreter explicitly through one shared
  helper and fail with the install command. Bare-name lookup is a convenience for
  interactive shells, not a contract a one-click entry point may rely on.

## 2026-08-13 - A Rewrite Must Carry the Recovery It Replaces

- Consolidating the sync launchers into `sync-latest-from-remote-master.ps1` kept
  the happy path and silently dropped the conflict-recovery retry that
  "Recovery Belongs in the Flow That Broke" had already established. A rewrite
  that reproduces the primary flow is not equivalent until it also reproduces the
  failure handling; port the recovery step in the same change or the lesson is
  re-learned from the owner's next stalled sync.
- Three scripts each carried their own registry lookup, so only `sandbox.ps1`
  understood a bare sandbox number while the resolver silently accepted fewer
  forms. Duplicated lookup logic does not stay equivalent; the shared
  `lib/sandbox-registry.ps1` resolver is what makes "1", "1-stay-comparison", and
  "stay-comparison" mean the same thing from every entry point.
- An unmerged path with no conflict markers reads as resolved to both the editor
  and the eye, because the merge state lives in the index rather than the file.
  `fx.py` had been rewritten with `_SOURCE` referenced but never defined, so the
  merge looked finished while every real conversion would raise `NameError`.
  Judge a conflict by `git diff --diff-filter=U`, then run the code, not by
  whether the file still shows markers.
- A test that seeds a cache with a hardcoded timestamp expires. Once the fixed
  date aged past the FX rate TTL, the assertion started reaching the live rate
  service and failing on a real published rate. Seed freshness relative to now
  and keep the fixed value only where the assertion depends on it.

## 2026-08-13 - A Surface That Cannot Render a Stop Must Not Drop It Silently

- The itinerary renders every stop verbatim, while the map renders only stops it
  can resolve to a pin. Anything it cannot resolve is skipped with no marker and
  no message, so the two surfaces disagree and only the map looks "wrong".
- `_transport_terminal_refs` understood a flight only as `Flight: A to B`. When
  the agent wrote one stop per terminal ("Kempegowda International Airport,
  Bangalore (BLR)", kind `flight`), endpoint parsing failed, and the caller's
  `if kind in {"flight", "transport"}: continue` discarded the stop. The same
  name with kind `airport` produced a pin, so a tag the user never sees decided
  whether their flights appeared. Parse the route form, then fall back to the
  stop as its own named terminal.
- The guard that rejects a geocode whose provider name does not match the stop
  name prevents wrong pins, but it also drops real ones: "Seine River Cruise"
  resolves to "Bateaux Parisiens" with correct coordinates and shares no token
  with the stop, so it vanished from the map while staying in the itinerary.
- Audit cross-surface consistency by diffing the surfaces themselves, not by
  reading the builder. Comparing `/trip/itinerary` stop names against
  `/trip/map` pin names found seven missing stops in seconds, including one this
  investigation was not looking for.
- A journey the plan never spells out is still a journey. Recognizing legs only
  by their written form (`kind: "flight"`, or a name with a drive/train/bus
  word) made a Paris replan read as a local day: the two airports it listed were
  dropped from the map route and the day was bookended by the destination stay,
  so the trip asked the traveller to drive between Bengaluru and Paris. Derive
  the leg from what the stops imply — two terminals in different cities are an
  inter-city hop — and keep that rule shared between the itinerary and the map
  so the two surfaces cannot disagree about whether a day is a transfer day.

## 2026-08-13 - Audit The Guards Against Real Trips, Not Against The Code

- Running every invariant over the owner's seven real stored trips found in one
  pass what three separate bug reports had been finding one at a time. Two
  classes of gap showed up, and neither was visible by reading the guard.
- **A guard that fires with the wrong words is a gap.** A Paris stay listed
  after landing back home was reported by I4 as "cannot reach Hotel Chambiges
  Elysees in time; short by 11294 minutes" — arithmetic that treats a
  wrong-continent stop as a scheduling problem. Nothing said the traveller was
  not in Paris. Continuity (I9) only compared the last stop of one day with the
  first of the next, and switched itself off whenever either day held any leg at
  all, so the intra-day case it was written for could not reach it. A trip is
  one body moving through one sequence of places; the rule is the same inside a
  day and across midnight.
- **A guard disabled by missing input is worse than a missing guard**, because
  the plan reports clean. Two trips had no `origin`, which silently turned off
  the envelope, presence, stay-coverage and return invariants, and made the
  round-trip transport check return an empty list rather than a complaint. Every
  early return on absent input should be a report, not a pass (I10).
- Audit with the owner's own data. The emulator's `places_cache` container has
  real coordinates, so `validate_plan` runs at full strength offline. Seven real
  trips produced exactly one new violation and zero false positives, which is
  the evidence that let continuity join the completion gate the same day.

- A fact stored in one shape and checked in another is not a check at all. The
  places cache wrote `weekday_descriptions`; the guard's opening-hours invariant
  read an `opening_hours` string nothing produced, so I3 could never fire and a
  museum closed on Tuesdays was scheduled on a Tuesday while the view layer
  quietly printed "Likely closed" next to it. Renaming the key would have fixed
  that one trip. What actually closes the class is a single fact boundary --
  `place_facts` -- that every consumer reads, a contract test asserting the cache
  still emits the keys that boundary needs, and a rule that a fact good enough to
  show the traveller is good enough to hold the turn open. Display-only knowledge
  is knowledge the planner has decided not to act on.

- Tri-state is the whole design, not a nicety. `closed_on` had to distinguish
  "the schedule says closed", "the schedule says open", and "we never fetched a
  schedule", because an invariant that treats unknown as false blocks real plans
  and one that treats unknown as true is decorative. Keeping unknown separate is
  what made it safe to promote the fact-based invariants into the completion gate
  alongside the envelope rules, while travel feasibility -- which degrades on
  guessed coordinates -- stayed out.

- An integration test that reads a developer's home directory is a bug factory.
  `test_trip_guard_integration` scored placement against whatever coordinates and
  opening hours this machine had cached from real use, so the same commit passed
  here and would have failed elsewhere, and a genuine improvement to the guard
  looked like a regression. Isolating the suite from `places_cache` made the
  failure legible in one run.

- An absolute ordering is not a strong preference, it is a blank cheque. Ranking
  contradictions lexicographically ahead of cost meant no arrangement that
  cleared one could ever lose, so the first real run moved the Louvre onto the
  departure day and a Paris district onto the Versailles excursion -- the theme
  penalty fired on both and was simply outranked. A cleared fault is now worth a
  large finite number of minutes: heavy enough to beat any ordinary saving,
  finite enough that it cannot buy an arrangement which ruins the rest of the
  trip. Reserve lexicographic ordering for things that are genuinely
  incomparable, and price everything else.

- A rebalancer needs exchanges, not just relocations. Lifting one stop off a day
  and adding it to another always leaves one day heavy and one light, and that
  imbalance costs more than the travel it saves, so a search over relocations
  alone found zero improving moves on a deliberately scrambled trip and was
  right every time. Trading two stops keeps both days the size they were. If an
  optimiser reports nothing to do on an obviously bad input, suspect the
  neighbourhood before the objective.

- Rearranging a plan without rewriting what it calls itself leaves the plan
  lying. "Day 3 - Louvre & Marais" holding neither is worse than the crooked
  schedule that was just fixed, because the traveller now cannot trust the
  labels either. Any operation that moves things has to own the words that
  describe them.

- Do not point a new mutation at real data on its first run. The repair pass was
  wired to a button and tried against a live trip the same hour it was written;
  it degraded the trip and there was no undo. A corpus harness would have shown
  all three defects without touching anything a person cared about.
## 2026-08-14 - Missing Data Can Be An Answer, And Slack Is Not Symmetric

- The audit reported seven trips with no `origin` as a defect. It was not one.
  A traveller may want a destination-only itinerary and arrange their own way
  there, so the absence was sometimes a genuine choice and sometimes a question
  nobody had asked. Backfilling the field would have invented a home city the
  user never gave. The fix is to let the trip record the answer
  (`travel_scope: destination_only`) and to make the guard ask rather than
  accuse. Before adding data to satisfy a rule, check whether the rule should
  have asked a question instead.
- A tolerance has to be asymmetric around what the traveller cannot undo. The
  feasibility rule fired 21 times for arriving nine minutes after a restaurant,
  which no one would call a defect, while the same nine minutes against a
  ticketed entry or a departure is a missed trip. Slack now depends on who owns
  the clock: a stop with a booking or a timed entry gets none, an ordinary sight
  gets ten minutes. Occurrences fell from 90 to 82 and the only surviving
  feasibility finding is a real one, thirty-eight minutes short.
- Both changes came out of reading a grouped report rather than a single trip.
  One count of 21 identical findings is the signal that a rule is miscalibrated;
  the same 21 spread across weeks of manual testing read as noise.

## 2026-08-15 - A Test Suite That Six Lanes Share Is Not Isolated

- Seven test files pinned their fixture directory to a fixed name under the home
  directory (`~/.tripplanner_test`, `~/.tripplanner_chat_test`, ...) and deleted
  it in teardown. One suite at a time, that is fine. Six sandboxes running their
  suites at once means one run's teardown removes another run's fixture between
  two assertions, and the failure lands wherever the timing put it -- 15 failures
  in one run, 4 and 7 in the next, none of them reproducible alone.
- The tell was that the same test passed in isolation, three times in a row,
  after "failing" in a full run. A failure that will not reproduce alone is a
  statement about the environment, not about the test.
- The fix is one line per file: put the process id in the directory name. Proven
  by running two suites concurrently before the change (4 and 7 failures) and
  after it (both clean). `test_observability.py` already had the better pattern
  -- patch `Path.home` to a tmp_path -- and was the only one unaffected.
- Beware the automatic import fix. Running `ruff --fix` for the import sort my
  edit disturbed silently split one aliased import into five and added three
  E402s elsewhere in the file. Compare the lint profile by rule count before and
  after, not the raw line list, because inserting three lines renumbers every
  finding below it and hides a real regression among the noise.

## 2026-08-15 - The Day That Never Came Home

- The audit reported a Nashik excursion drawing an "inter-city Drive that covers
  no distance". Chasing it found a larger defect standing next to it: the day
  left the hotel, drove to Igatpuri, visited three places, and simply stopped
  there. The plan clearly returned -- it held a return drive and the stay twice
  -- but the map left the traveller at a temple.
- The cause was in the reorder that anchors a transfer day on its stay. It moved
  the stay to the front and filtered every other occurrence out, which is right
  for a day that ends in a new city and wrong for an excursion that comes home.
  The walk had already produced the correct path; the reorder deleted its ending.
- The finding that led here was not itself the bug, and calibrating it away
  would have buried the real one. A rule earns its place by what it makes you
  look at, not only by what it names. The rule was then narrowed to flights and
  trains, where a zero-distance journey is unambiguous, because a waypoint hop
  inside a drive is genuinely part of that drive.

## 2026-08-15 -- The safety limit that fired exactly where the safety net was

- Two of the twenty-four corpus requests spent real money and saved a trip with
  destination, dates, and travellers set but no days at all. The most expensive
  request of the whole run, at INR 47, was one of them and produced nothing.
- `graph_policy` already anticipated this: when the tool-phase budget runs out it
  lets the still-owed first `update_trip_plan` through before honoring the cap.
  That escape never got to run. LangGraph counts every node, and the flat
  `_CHAT_GRAPH_RECURSION_LIMIT = 24` equalled the worst-case walk to that point
  -- ten tool phases at two nodes each, plus the two forced saves. The graceful
  gate sat one step beyond the hard one, so the hard one always won.
- A backstop must be derived from the budget it is backing, not chosen next to
  it. The limit is now computed from `MAX_TOOL_PHASES_PER_TURN` and
  `MAX_INITIAL_ITINERARY_UPDATES`, so raising either cannot silently re-create
  the trap, and a test asserts the ordering rather than the number.
- The same turn on `/chat/stream` degraded politely while `/chat` raised a 500:
  only the streaming path passed the limit and caught `GraphRecursionError`. The
  SPA uses the streaming path, so the broken one stayed invisible until a script
  drove it. When two entry points reach the same graph, the protections belong
  to the graph call, not to whichever caller someone remembered.
- It took a paid corpus to surface this. No test failed, no user complained, and
  the failure was a trip that merely looked unfinished.

## 2026-08-18 - A Recoverable Stash Can Still Break A Live Agent

- Full synchronization temporarily stashed every dirty worktree, updated its
  branch, then restored the files. Git preserved the bytes, but an active agent
  saw its edits disappear in the middle of its reasoning and could continue
  against a source tree that was temporarily not its own.
- A live worktree is an interface, not just storage. Fetch remote refs freely,
  but preflight committed conflicts and incoming-path overlap before changing a
  dirty tree. Merge around non-overlapping work in place; on overlap, leave the
  files visible and name the paths.
- Publication and freshness are different outcomes. A dirty lane may safely
  ingest and push the current base while its own commits wait for a coherent
  boundary. Reporting that deferral is more honest than hiding WIP to satisfy a
  stronger convergence claim.
- Do not rewrite a generic lower-level error into a specific diagnosis without
  checking which worktree is dirty. The old wrapper blamed concurrent sandbox
  writes when the merge gate was actually rejecting primary-checkout WIP, and
  the empty path list was the clue that the diagnosis came from the wrong lane.

## 2026-08-18 - Reusable Worktrees Need An Explicit Freshness Boundary

- Fetching remote refs does not update a worker's base. The controller fetched
  before dispatch but still checked out its persisted integration SHA, so later
  sandbox promotions on `master` remained absent until batch finalization.
- A reusable idle slot does not need to display current `master`; changing it
  continuously can disturb a live agent. Refresh the integration lane on each
  idle controller cycle, then snapshot that validated baseline for every worker
  in the next batch. Leave slot files alone until assignment, when their fresh
  branch is created from that baseline.
- A second reconciliation before opening the pull request remains necessary.
  Master can advance while workers run, and a batch is not valid merely because
  it started from a current base.

## 2026-08-25 - Retry Isolation Must Include Persisted State

- Corpus retries changed request IDs but kept the same synthetic user. The API
  therefore began each nominally fresh attempt with that user's interrupted chat
  and empty active trip, so a failed paid turn could poison every later run of the
  same scenario even though idempotent request replay was no longer involved.
- The durable dedupe identity is the scenario slug in the manifest, not the API
  principal. Give each logical generation attempt a fresh principal and keep the
  same principal and request ID only for transport retries within that attempt.
  This also makes usage deltas exact without depending on historical ledgers.
- Concurrency is not free capacity. Two long planning turns share the same model
  quota and made throttling and barren output correlated, so paid generation now
  defaults to serial execution while retaining explicit bounded concurrency for
  deployments whose capacity has been verified independently.
- A failed response is not proof that generation failed. The server may have
  persisted a complete trip before the connection dropped; inspect that isolated
  principal before discarding the attempt. Conversely, do not repeat a full
  15-minute request timeout four times: shorter connection failures remain
  idempotently retryable, but the full timeout is the retry budget.

## 2026-08-25 - Paid Corpus Success Must Mean Rich Persisted Data

- A healthy HTTP response is not a successful corpus attempt. The planner can
  spend several minutes, reject both structured itinerary saves, narrate a useful
  plan in chat, and still leave a zero-day draft that produces no corpus file.
- After a completed empty turn, use one distinct-idempotency recovery request on
  the same isolated principal so it can repair the existing draft from gathered
  research. Never issue that extra paid turn after a timeout or transport failure.
- Measure acceptance against the corpus being built. The existing generated set
  had at least 2.7 stops per itinerary day, so new records require at least two;
  a merely non-empty day shell is not rich evidence. Report accepted yield and
  average stops/time, and stop with a failing exit after three consecutive
  completed turns save no acceptable itinerary rather than spending for an hour.

## 2026-08-25 - Audit Evidence Must Outrank Mutable Local State

- A deep link carrying both a saved trip ID and an immutable corpus record opened
  the saved copy first. Any stale or blank local document could therefore win even
  though the exact artifact that produced the finding remained healthy.
- When durable evidence and mutable convenience state are both available, restore
  the evidence first and use mutable state only as fallback. Canonicalize the URL
  only after that restore succeeds.
- Screenshots are useful only when they identify the finding point. Capture the
  explicit affected day, derive named days from deterministic finding text when
  necessary, and fall back to the itinerary pane only when no precise day exists.

## 2026-08-25 - A Model Client Without An Explicit Timeout Hides As Slowness

- A corpus turn wedged inside one Azure OpenAI call for sixteen minutes and
  emitted no log line, no error, and no usage record. The only visible symptom
  was the client-side `TimeoutError` a corpus run reports after its own long
  request timeout, which reads as "the planner is slow" rather than "one call
  never returned".
- The OpenAI SDK defaults to a 600s read timeout and applies the configured
  retry count on top of it, so a single stalled turn can hold a run for the
  better part of an hour while the process still answers `/health`.
- Set an explicit `timeout` on the model client sized against observed healthy
  latency, not against the worst case you can imagine. Healthy planning calls
  here finish under 40s, so 90s with three retries turns an invisible hour-long
  stall into a retryable error within minutes.
- When a long-running job reports only a client-side timeout, check the server
  log's last timestamp against wall clock before blaming throughput. A gap with
  no terminal event means a hung call, not slow work.
## 2026-08-25 - Unversioned Project Provisioning Drifts Where Deploys Cannot

- Prod alone failed every Google Places call while canary, which tracks prod
  closely in code, was healthy. The cause was not a deployment: the prod project
  had been created through the Maps Platform console wizard, which enables the
  legacy API bundle, and so never had `places.googleapis.com` enabled at all.
- Deployment gates cover code and infrastructure templates, not the cloud
  project a key belongs to. Anything provisioned by hand or by a vendor wizard
  sits outside every check and drifts silently until one environment alone
  misbehaves.
- When a single environment fails an external API, compare enabled services
  across projects before reading application code. A missing API presents as an
  authorization error, not as a configuration error.
- Cloud billing budgets only notify; they never stop spend, and their cost data
  lags by hours. Per-API quotas are the only real-time ceiling. Treat an
  automatic billing shutoff as a backstop for a slow leak, not as protection
  against a runaway loop.
- In Places API (New) the billed SKU is chosen by the request field mask, not by
  the endpoint. Asking for `rating`, `reviews`, or `editorialSummary` silently
  promotes a free ID lookup into the most expensive tier available.

## 2026-08-27 - A No-Op Persistence Path Must Not Write

- The trip archive correctly ignored `updated_at` when deciding whether a save
  was a new revision, then rewrote the existing revision and `last_seen_at`
  anyway. Opening an unchanged trip therefore dirtied the primary checkout and
  blocked sandbox promotion even though the archive's meaningful hash matched.
- Once durable content is known to be unchanged, return before collecting
  volatile metadata or serializing. Test the file bytes, not only the revision
  count; a structurally valid no-op rewrite is still an operational change.

## 2026-08-28 - A Paid Provider Key Is Not an Enable Switch

- Copying a development `.env` into isolated workers gave every lane the same
  billable key. Separate caches then turned one corpus run into repeated provider
  purchases even though the owner never used the primary local UI.
- Paid providers must require an explicit, fail-closed runtime switch in addition
  to credentials. Secrets prove authorization; they do not express owner consent
  to spend.
- Keep a second guard at the provider project: disable the service or enforce a
  tight quota outside approved environments. An application bug must not be able
  to bypass the owner's environment policy.
- Usage telemetry needs environment, lane, run, caller, field-mask class, and
  cache-hit dimensions. Provider request totals can prove when and under which
  key a leak occurred, but cannot reconstruct the responsible process afterward.

## 2026-08-28 - Never Arm a Budget Backstop Below Accrued Spend

- Cloud Billing evaluates an updated budget against already reported
  month-to-date cost. Lowering a threshold below that cost can publish an
  immediate breach event; repairing a broken consumer at the same time can turn
  a configuration apply into an account-wide outage.
- Provision the event path separately from arming it. Use an explicit arming
  switch, refuse deployment while disarmed, and check current reported spend
  before granting invocation.
- Removing an invoker binding is not guaranteed to cancel an event already
  accepted or in flight. Delete the trigger or function when immediate
  containment must be definitive, then restore billing links.
- Hard per-API daily and minute quotas are the safe real-time cost ceiling.
  Delayed account-wide billing detachment is only a secondary-period backstop.

## 2026-08-28 - Dry-Run Safety and Recovery Must Cover Every Lane Type

- Declaring `SupportsShouldProcess` on a wrapper does not make raw `git` calls
  honor `-WhatIf`. Every mutating helper must check `ShouldProcess` before it
  creates a worktree, merges, commits, or pushes.
- A synchronization flow that discovers several lane kinds must route every one
  through the same recovery contract. Handling only registered sandboxes left
  multiagent and standalone branches unable to replay known `rerere` decisions.
- Detect both unmerged index entries and `MERGE_HEAD`. With `rerere.autoupdate`,
  files can already be staged while the merge still needs its commit, so checking
  only `git diff --diff-filter=U` can skip the finalization step.
- After any preview-path defect, inspect and restore the exact worktree the
  preview touched before continuing; a dry run must leave byte and Git state
  unchanged.

## 2026-08-28 - Runtime Configuration Needs A Checked-In Owner

- A comprehensive `.env.example` is still only a catalog. When each real
  environment uses an ignored file, new non-secret controls can ship without
  appearing in any file the owner actually reviews or deploys.
- Keep complete non-secret profiles checked in with identical key sets, and use
  ignored environment files only as secret overlays. Tests should reject profile
  drift and known secrets in tracked profiles.
- Preserve one explicit precedence order: command/process override, then secret
  overlay, then checked-in profile, then code default. A setting with multiple
  hardcoded environment values has no clear owner even when all values agree.
## 2026-08-28 - PowerShell Script Success Must Reset Native Exit State

- Calling one PowerShell script from another does not clear `$LASTEXITCODE`.
  A resolver successfully committed a merge, then used a failing
  `git rev-parse MERGE_HEAD` probe to prove the merge was finished. Its caller
  received that probe's exit code `1` and reported the successful recovery as a
  failure.
- A script consumed by other scripts must establish an explicit success exit
  code after expected failing probes. Test the caller contract, not only the
  resulting files: both the Git state and the process result must say success.

## 2026-08-28 - Verify Cosmos Numbers by Value, Not Representation

- Cosmos and its emulator can deserialize the same JSON number into slightly
  different binary floats. A longitude written as `12.471670699999999` was read
  back as `12.4716707`, so exact document equality rejected a successful write.
- Verification should compare nested numeric values with a small absolute and
  relative tolerance while keeping booleans, object keys, list order, and all
  nonnumeric values exact. Pair the accepted round-trip case with a test that
  rejects a meaningful coordinate change so tolerance cannot hide corruption.

## 2026-08-28 - Provider Credentials Must Not Activate Sandbox Enrichment

- Copying a primary environment file into every sandbox changed a read-only,
  stored-data audit workflow into a spend-capable environment. The audit itself
  made no provider calls, but live view rendering in those lanes automatically
  warmed every place through isolated caches.
- Treat credential distribution, runtime enablement, and cloud Service Usage as
  independent gates. Sandboxes and evaluation jobs should remain disabled by
  default even when a key is present, and an emergency stop must close the cloud
  gate so already-running processes cannot bypass repository configuration.
- Request budgets must cover synchronous rendering and background warming as one
  scope. Concurrency reduces latency but does not reduce billable fan-out; without
  a shared budget it can multiply cold requests across both items and lanes.
- Diagnose billing incidents from provider request metrics before interpreting a
  changing console total. Delayed usage and credit allocation can revise cost
  after traffic stops; response-code and method dimensions distinguish retry
  storms from successful high-cardinality fan-out.

## 2026-08-28 - Offline Claims Need a Default-Deny Execution Boundary

- A full stored-corpus audit issued 14,847 successful Places Text Search calls
  over roughly four hours and generated no corpus trips. Its render fixture
  replaced details, photos, discovery, and the browser key but omitted coordinate
  lookup; each cache miss therefore escaped to live Places while hundreds of
  persisted records were inspected.
- The provider budget treated a missing scope as unlimited permission, and
  reusable view builders created their own scopes. Mocks could hide common paths
  but could neither express nor enforce permission to spend.
- Authorization belongs at execution entry points, not inside reusable domain
  functions. Admit only named user-interaction and budgeted-corpus scopes, deny
  absence, propagate one shared ceiling through workers, and check known billable
  hosts again immediately before network access.
- Attribution explains spend after it happens; it is not authorization. Keep
  cloud quotas as the independent last line of defense if application policy is
  bypassed.

## 2026-08-28 - Paid Response Caching Belongs Below Every Caller

- Graph-level tool caching did not cover direct domain calls such as route
  metrics, Static Maps exports, or one tool invoking another Places tool.
- Cache successful paid responses at the lowest shared provider boundary and
  check that cache before consuming paid-call budget. A fresh cache hit then
  consumes neither provider quota nor per-turn allowance, while transient errors
  remain uncached.

## 2026-08-31 - Fresh Cache Entries Can Still Have a Stale Schema

- Production destination metadata survived a deployment and remained fresh by
  TTL, but older entries lacked the durable `photo_refs` field. Attractions and
  ratings rendered from cache while every photo silently disappeared, making the
  hosted smoke look like an upstream Places outage.
- Treat an absent derived-source field differently from a present empty field.
  Absence requires one metadata refresh to migrate the entry; an empty list is a
  valid provider result and must not trigger repeated paid requests.
- A smoke failure should expose the earliest missing layer. Provider-call and
  cache-result logs distinguished "no photo request was attempted" from quota,
  authentication, and provider-data failures without weakening the smoke gate.

## 2026-08-31 - Thread Fan-Out Must Preserve Request Context

- The destination overview established a paid-provider budget in FastAPI, then
  moved its Places branch through the shared thread pool. Python `contextvars`
  did not cross that thread boundary, so every provider call was denied locally
  and degraded to empty output without reaching Google or emitting an HTTP error.
- Submit each branch with its own `contextvars.copy_context()`; one copied
  context cannot be entered concurrently by multiple worker threads.
- The earlier absent-versus-empty cache rule is insufficient by itself because
  legacy entries may contain `photo_refs: []`. Persist an explicit schema marker
  to distinguish unverified legacy metadata from a current confirmed-empty result.

## 2026-08-31 - Stable Cache Mode Must Exclude Transient Data

- Hosted environments set `CACHE_STABLE_FOREVER=1`, but the Places TTL helper
  applied that override to failed lookups and signed photo URLs as well as stable
  metadata. One quota-era empty Paris result therefore never reached its intended
  60-second retry window, while uncached destinations continued to work.
- Apply indefinite retention only to stable metadata. Provider misses must retain
  their short retry TTL, and signed URLs must retain an expiry-aware TTL even when
  their durable photo references are stable.

## 2026-09-01 - Wall Time and Span Attribution Answer Different Questions

- Summing nested workflow, provider, and storage durations can exceed elapsed request
  time because spans overlap or contain one another. Report scenario wall time and
  summed event time as separate measures; never label the latter latency.
- A useful deterministic gate runs real transport and application orchestration while
  substituting paid, nondeterministic, and quota-bearing process state. Dedicated tests
  must retain ownership of admission safety. JSON/SSE parity and a zero-usage assertion
  catch contract drift without turning a benchmark into a provider test.
- Deployment optimization needs stage evidence. Measure build, push, ARM apply,
  revision rollout, and smoke independently before removing or weakening any gate.
## 2026-08-31 - Persisted Browser Identity Must Follow Session Authority

- Hosted identity is authorized by the signed cookie, while local storage only
  mirrors that identity for existing request parameters and UI state.
- Keeping a `google-*` local-storage value after `/auth/me` definitively reports
  an anonymous session causes every protected request to claim an identity it can
  no longer prove, producing repeated 401s before storage is reached.
- Reconcile the mirror after a successful auth check and preserve it during
  transient auth endpoint failures. Account data remains under the stable Google
  identity and returns after the user signs in again.

## 2026-08-31 - Measurement Detail Does Not Require Write Amplification

- Provider accounting needs one measured row per external call, but persisting each
  row separately made Cosmos write count scale with internal tool fan-out rather than
  user intent. A request-scoped bounded batch now writes normally once while retaining
  the detailed rows needed for provider, operation, token, and price rollups.
- Classify a turn as new-trip creation or existing-trip update at admission, before
  the graph mutates state. A new trip has no ID yet, so annotate the shared batch with
  the persisted ID before its outer scope flushes; using post-turn state alone would
  misclassify every successful creation as an update.
- Keep trip names out of content-free operational storage. Join the saved destination
  at dashboard read time, and leave shared infrastructure cost explicitly unallocated
  until authoritative billing data supports a defensible allocation model.

## 2026-08-31 - Rebuildable Cache Sync Must Not Block Durable Cleanup

- Sandbox discard has two preservation paths: `corpus_cache.py --sync` updates the
  rebuildable emulator database `tripplanner-cache`, while `--save` writes the
  authoritative Git corpus and per-lane trip snapshot.
- A working-cache timeout does not mean lane evidence was lost when `--save` and the
  retained-corpus publish succeed. Treating both exit codes as one gate stranded an
  already-promoted sandbox after its branch and database cleanup had completed.
- Warn on working-cache sync failure, but block destructive cleanup only when the
  durable save or publish fails. A later restore can rebuild the working cache from
  the Git corpus.

## 2026-08-31 - Durable Interaction Traces Need Semantic Allowlists

- Removing obvious message fields is not a privacy boundary; any arbitrary event
  field can carry itinerary content. Persist only explicitly approved scalar fields,
  and keep trip names out of operational traces.
- Telemetry is observational, so local artifact failure must never fail the request.
  Hosted durability can share the existing bounded interaction document instead of
  adding one write per event.
- Cache hits and avoided provider calls answer different questions. Keep circuit and
  policy avoidance separate, and count multi-item cache results by the provider
  requests they replace when reporting request share and estimated savings.

## 2026-09-01 - Tolerant Validation Must Preserve Persisted Shape

- Allowing unknown fields prevents legacy data loss, but a normal typed dump can
  still inject defaults for absent known fields and silently rewrite sparse data.
  Validate the complete candidate, then serialize with unset fields excluded.
- A canonical full document plus a lightweight active pointer removes copy
  divergence and halves a normal trip update from four writes to two. Only the
  canonical write carries the trip body.
- Retrying a detached full-document save after a conflict can erase concurrent
  fields. Replay semantic mutation callbacks on fresh state; reject stale detached
  saves explicitly so callers refresh instead of overwriting newer revisions.

## 2026-09-01 - Runtime Policy Changes Need Representative Evidence

- A faster synthetic call is not evidence that an agent policy is better. Compare
  the same representative scenario set and record release identity, model rounds,
  latency, quality, throttles, retry delay, tokens, and degradation outcomes.
- A policy gate must reject missing scenarios and missing baseline evidence instead
  of treating absence as improvement. Require material round reduction while
  independently bounding latency and quality regression.
- Low-volume operational alerts need minimum sample or event guards. Ratios without
  volume thresholds turn one slow request, throttle, or cache miss into noise rather
  than an actionable production signal.

## 2026-09-01 - Reconcile Ambiguous Writes Before Retrying Them

- A response timeout does not prove that a remote write failed. The production-cache
  bootstrap wrote and verified hundreds of emulator rows before one create response
  timed out; retrying that create blindly could turn a transient failure into a conflict.
- After a transient write error, point-read and verify the intended content first. Treat
  an exact match as committed, retry only when the row is absent, and fail on a mismatch
  so optimistic concurrency remains authoritative.
- Keep the source watermark unchanged until every planned write verifies. Replaying
  already-verified merge-only writes costs time but cannot omit cache evidence after a
  partial run.

## 2026-09-01 - A Retry Must Replace a Poisoned Transport Session

- Repeating an operation through the same client is not recovery when a long-lived
  emulator session has stalled. Three retries each consumed the full 65-second timeout
  on one normal 7.2 KB row, while a fresh client created that exact row in 32 ms.
- Isolate full-scan clients from apply clients, and replace the target client before
  reconciling or retrying a transient failure. Content verification and ETag conditions
  still decide whether the operation committed; session replacement only restores a
  usable transport.

## 2026-09-01 - Verify Acknowledged Writes From Their Responses

- A second point-read after every successful conditional write doubles request volume
  and can observe stale or concurrently replaced content even though Cosmos already
  returned the committed resource. One bootstrap verified 1,145 rows before this race
  falsely failed a normal replace.
- Validate the resource body returned by a successful create or replace. Reserve a
  separate point-read for timeout and transport failures where no authoritative write
  response exists; that is the case that genuinely needs reconciliation.

## 2026-09-01 - Local Launchers Must Own Provider Credentials

- A shell used for hosted deployment can retain a provider key after the command ends.
  Because dotenv deliberately preserves inherited values, the next local stack paired
  that stale key with the local Azure OpenAI endpoint and every chat attempt failed
  authentication; retry correctly repeated the same deterministic mismatch.
- At the local launcher boundary, replace every environment-specific provider secret
  from the local overlay before starting the process. Protecting only Google keys leaves
  the same cross-environment failure available to Azure OpenAI.
- A provider hard cap must still admit the product behavior it guards. A one-photo daily
  quota cannot support a three-photo destination guide; retain a small explicit cap that
  covers one bounded inspection instead of making the enabled local feature unusable.

## 2026-09-08 - A Day's Own Date Is the Cheapest Proof It Belongs to This Trip

- Three saved production trips corrupted within one short window: freshly-researched
  content for an unrelated destination landed on the wrong active trip, some of it grafted
  in by the partial-day merge (a shorter incoming list whose day numbers are a subset of
  the existing plan), the rest by a full replace. `update_trip_plan` always writes into
  whichever trip is currently active; nothing ever compared the incoming days' own dates
  against the trip's booked departure/return window, so a merge that was only ever meant
  for a single edited day of the *same* trip silently accepted a different trip's itinerary
  wholesale.
- The fix needed no place lookups or destination-identity matching: a day carrying a real,
  parseable date that falls outside `[departure_date, return_date]` is proof enough that the
  content belongs to a different trip. New invariant `I14` (`trip_guard.py`) rejects the
  whole update before merge or replace, and `update_trip_plan` reports it plainly rather than
  silently absorbing days that merely happen to be a numeric subset of the existing plan.
- Consistent with this module's own rule: an invariant that cannot be evaluated stays silent,
  never wrong. A day without its own date, or a trip missing either date bound, skips the
  check entirely instead of guessing a bound from whatever is present.
- The corrupted content was not recoverable after the fact: Cosmos periodic backup here
  retains only 8 hours, and hosted Container App console logs are pruned well before a week
  is out. Detection has to happen at write time — there is no forensic safety net once it's
  gone.

## 2026-09-08 - Split At Substitution-Safe Facades, Keep Tests On The Old Names

- Oversized modules slow agents and focused tests because every edit still loads
  the whole file. Split at the boundary callers already treat as public: keep
  `trip_view._place_coords` as the geocoding seam, keep `from tripplanner.api import
  app` and `trip_view.build_itinerary`, and let extracted modules receive resolved
  values instead of growing new patch points.
- HTTP route bodies can move onto FastAPI routers without changing URLs if
  identity helpers stay in one shared context module and `api.py` still assembles
  middleware, chat/SSE, SPA mount, and `include_router` order before the catch-all.
- Prompt text is not tool-selection policy. Dated agent instructions belong in
  `prompts.py`; `trip_agent.py` keeps phase-selected tool sets so a wording change
  does not force a reread of capability registry code.

## 2026-09-09 - Local Maps Keys Follow The Page Origin, Not The Copied .env

- Sandbox stacks already copy the primary `.env` and load `ENABLE_GOOGLE_MAPS`
  from checked-in `config/environments/local.env`. That is enough for
  `/maps/config` to return the browser key. It is not enough for Maps JavaScript
  to load: Google authorizes the *page origin*, and sandboxes serve on
  `:5273+10n` rather than canonical `:5173`.
- Treat local HTTP referrers as part of the sandbox contract beside ports and
  databases. Keep them in `infra/billing-guardrails.json` and prove they cover
  `sandbox.ps1` slot math. A copied key with a master-only referrer list fails
  as `RefererNotAllowedMapError` while master continues to work.
- Updating the JSON does not move Google's enforcement; `apply-billing-guardrails.ps1`
  must update the `aitripplanner-local-browser` key before a running sandbox can
  render the map.

## 2026-09-09 - Defaults Must Govern Policy As Well As Prompts

- A smart-defaults checkbox cannot remove friction when deterministic kickoff policy
  still requires explicit party/origin facts. Apply the mode at both tool selection
  and agent instructions; keep explicit facts authoritative and label assumptions.
- Unavailable provider inventory is different from corrupt trip structure. After
  bounded research, retain a useful draft with visible gaps instead of repeatedly
  forcing hotel repairs. Derive workspace gaps from saved data so reloads retain them.


## 2026-09-10 - A usage ledger cannot reconstruct a planning conversation

- Kashmir's archive retained trip/transcript snapshots and sorted tool names, while
  rotating application logs retained only some later model rounds. Token counts,
  prompt lengths and cache statuses cannot recover the actual inputs or tool order.
- Keep private full-fidelity evidence separate from content-free analytics. Record
  logical model/tool spans and physical HTTP attempts separately so retries and
  provider failures do not masquerade as extra agent reasoning turns.
- Persist correlated events before asynchronous upload; retain failed spool files
  and reject incomplete exports. A complete diagnostic event is not proof that a
  trip is complete, and a deployed recorder must be smoke-tested in its environment.

## 2026-09-10 - Model-name prefixes must match the longest SKU

- Azure deployment names like `gpt-5.4-mini` start with `gpt-5`. A first-match
  rate table billed that traffic at the parent flagship price and tripped the
  monthly cap too early.
- Own one versioned catalog and match the longest prefix after normalizing
  digit-digit hyphens (`gpt-5-4-mini` → `gpt-5.4-mini`). Keep usage caps and
  harness estimates on that catalog so a cheaper deployed SKU cannot inherit a
  dearer ancestor's rate.

## 2026-09-10 - Lodging gaps need hotel search, not another itinerary save

- Forcing `update_trip_plan` while a concrete hotel is still missing burns the
  tool-phase budget and repeats the same "budget exhausted / no hotel" reply.
  Count `create_trip_plan` only in the current user turn, and do not synthesize
  a persist/repair gate for lodging-only completion gaps; `search_hotels` has to
  outrank another rewrite.
- Chat clocks are Unix epoch values shown in the viewer's local timezone. Stamp
  the user row at send (persist time minus turn duration) and the assistant row
  when the reply lands. Prefer the browser's live clock over a later server stamp
  so a reload cannot shift the assistant into UTC wall-clock.
- `GOOGLE_PLACES_MAX_PHOTOS_PER_TRIP` is photo-media calls per authorized HTTP
  request, not "3 photos of one place." Pair one photo per place with a higher
  request ceiling, and raise the GCP `GetPhotoMedia` daily quota to match.

## 2026-09-10 - Local Maps referrers are not the spend control

- After the 2026-08-27 Google bill, HTTP referrer lists on the local browser
  key blocked legitimate Vite origins (`RefererNotAllowedMapError`) more often
  than they stopped spend. Maps JavaScript volume is small next to Places
  Photo/Text Search; project quotas and API-target allowlists already cap a
  leaked key.
- An empty local `browserReferrers` list, applied with `--clear-restrictions`
  then the Maps/Places API targets, lets primary and sandbox pages load the
  map. Keep canary and production origin-restricted.
- A JSON edit does not change Google's enforcement until
  `apply-billing-guardrails.ps1` runs, including `-AllowQuotaIncreases` when
  photo/search daily caps are raised so an allowed trip can finish.
- Windows `gcloud` JSON can be prefixed with warnings and CRLF project IDs
  fail `(?m)^id$` matches. Parse from the first `{`/`[`, trim IDs, and treat
  "already in use" as exists. Cloud SDK 584 `alpha monitoring policies update`
  takes `--set-notification-channels`, not `--notification-channels`.

## 2026-09-11 - Print Packets Must Not Invent Safety Facts

- A Lab fixture can show emergency, consulate, and card-block numbers because
  the mock trip invented them. Production export may only print contacts that
  already exist on the trip or in saved place facts. A missing hotel phone is
  omitted; a fabricated 999 is worse than an incomplete essentials page.
- Packet structure and map pages are independent. Implementing a layered book
  does not require the extra overview map pages unless that map setting was
  selected. Default to the Lab's day-circuit inset.
## 2026-09-11 - Evidence Fidelity And Operator Logs Need Different Fan-Out

- A full-fidelity flight recorder correctly retained each cache, provider, and
  storage event, but routing the same successful low-level events to stdout and a
  rotating file turned a 20,000-event spool drain into hours of repetitive console
  output. The useful signal was still present, but effectively unreadable.
- Suppress at the presentation boundary, after recorder, observer, ledger, and
  metric fan-out. Deleting instrumentation at call sites would make the console
  quieter by weakening the forensic evidence and alert inputs that justified the
  instrumentation in the first place.
- Human operational logs should narrate intent and terminal outcomes: API, workflow,
  model, tool, attempted provider, error, and one bounded interaction or uploader
  summary. Keep local resource names ephemeral and bounded; keep hosted operational
  records content-free.

## 2026-09-11 - Presentation Suppression Does Not Remove Recorder I/O

- A live workspace smoke after suppressing low-level console lines created more than
  3,000 recorder spool files in minutes. A quiet terminal therefore did not prove a
  low-overhead diagnostic path; file counts and uploader behavior were the necessary
  evidence.
- Retain exact provider, model, tool, workflow, and failure evidence, but aggregate
  successful cache, storage, duplicate outbound, cache-served provider, and accounting
  events once per interaction. Observers and content-free ledgers can keep their
  individual measurements without forcing one fsync and Cosmos upsert per measurement.
- Several local stacks may share the recorder spool. Delivery is idempotent, so a
  missing file after enumeration is a normal race to ignore rather than a degraded
  recorder condition.

## 2026-09-11 - Export HTML Is The Packet, PDF Is A Print Of It

- A second ReportLab table layout will drift from preview the moment stop facts
  grow. Travelers notice that as "the old PDF." Generate PDF from the HTML packet
  (browser print-to-PDF) and keep any library fallback on the same day/stop
  structure rather than a parallel table design.
- Download actions that both mean "make a PDF" (preview print vs download) make
  the dialog feel unfinished. Preview is for reading; Download PDF is the file;
  calendar stays outside the format picker.
## 2026-09-11 - Balanced Telemetry Preserves Units, Not Repeated Rows

- Removing low-level events from console and flight evidence still left hundreds of
  cache/provider-cache rows in each interaction ledger. The operations dashboard needs
  exact counts and cost avoidance, not one durable row per identical cache decision.
- Coalesce cache usage by interaction, provider, operation, SKU, and dataset while
  summing `units` and estimated savings. Replace repetitive cache/storage/outbound
  timeline entries with one content-free interaction summary; retain semantic calls,
  workflow decisions, and failures individually for reconstruction.
- Prompt previews are useful locally when bounded and scrubbed, but hosted app logs
  should retain only shape and token metadata. Exact prompts already belong in the
  restricted flight recorder, so copying them into hosted operational logs adds risk
  without improving reconstruction.

## 2026-09-11 - Photo PDFs Must Inline Images Before file:// Print

- Browser preview can load Google photo URLs. Headless print-to-PDF of a local
  HTML file often times out or paints without those remote images, then a text
  fallback is emailed. Inline http(s) `<img>` tags as data URIs and reuse the
  already-built email HTML so the attachment matches preview.
- Export HTML escapes `&` in those photo URLs. Fetch the unescaped URL and write
  the bytes as sibling files before Chromium prints, or the packet looks complete
  with blank photo boxes.

## 2026-09-11 - Headless Chrome Needs Data URIs, Not Sibling Files

- Sibling image files next to `file://` HTML often stay blank under
  `--headless=new`. Put photo bytes in the HTML as data URIs. If the CDN URL
  403s from the server, fetch Places photo media (binary, follow redirects)
  using the cached photo ref.
- One shared `busy` flag in an export dialog couples unrelated actions. Download
  and email need their own in-flight state.

## 2026-09-11 - Bounded Work Still Needs Bounded Progress Logging

- Limiting a recorder drain to 25 uploads protected each pass, but emitting one line
  after every pass still dominated the console for a large legacy backlog. A batch is
  an execution boundary, not necessarily a useful operator-reporting boundary.
- Report continuous maintenance progress on a time window and once when caught up.
  Keep batch size as the I/O control and reporting cadence as a separate, slower
  human-signal control.

## 2026-09-11 - Promotion Must Fast-Forward a Behind Primary

- Requiring the primary checkout to already equal `origin/master` before
  `merge --ff-only` blocks a clean behind checkout that the next line would have
  repaired. Fast-forward when local is an ancestor of the remote.
- A locally-ahead primary is a different failure. Name that relation and give
  the park-then-reset recovery so promotion does not invent a second master
  history.
## 2026-09-11 - Preserve Correlation And Billing Uncertainty

- The Kashmir update received HTTP 200 then an incomplete chunked response on
  its sixth model round. Full wire requests proved that repeated 100-word system
  previews did not indicate truncated model input. Preview recent messages and
  count normalized tool arguments; use private HTTP attempts for exact payloads.
- Missing usage on a failed stream does not prove zero provider cost. Preserve an
  unknown billing state and apply the existing conservative ledger allowance.
- Phone redaction can corrupt generated trip/interaction IDs. Stable hashed join
  keys keep ordinary logs traceable without weakening free-text redaction.
- A FLOW summary must reflect the terminal chat outcome. Accounting settlement
  and an HTTP 200 streaming handshake are not evidence of successful completion.
- The same turn retried three chronology-rejected itinerary updates. Stateful
  tools returning `Error:` must report a rejected result even without a Python
  exception; a completed function call is not a successful trip mutation.

## 2026-09-12 - A Read Of An Existing Trip Must Not Be Allowed To Spend

- Every HTTP request opened a `user_interaction` paid-provider scope, so re-opening
  the planner authorized eleven reads to buy Google Text Searches for a trip that
  was already built. Measured on one afternoon of local telemetry: `GET /trip/map`
  made 17 billable text searches and 17 photo fetches on a plain reload, and one
  `GET /trip/workspace` waited 41 seconds on the per-minute Places quota it had
  just exhausted. Authorization belongs to the interaction, not to the process: a
  projection of stored state is a read whoever asked for it.
- Warming is the one read-triggered path that may still spend, so it has to claim a
  trip revision before it runs. `warm_view_items` was unguarded and re-prefetched up
  to forty places on every view and workspace request -- the work the cache exists
  to avoid, repeated on the request that should have been free.
- A cache must distinguish "the provider answered: nothing" from "no answer was
  obtained", on every field, not just the one that prompted the last fix. Empty
  reviews and an empty photo-URL list were both stamped with a fresh timestamp
  after a declined or failed call, recording an absence as fact for the whole TTL.
- A lapsed TTL means "worth re-checking when someone is paying", never "forget the
  place". A read that may not spend should serve the stale entry it holds.
- One paid provider had no cache at all: Tavily destination news was bought again
  on every planner open. Auditing spend per provider, not per subsystem, is what
  surfaced it -- the Places work would never have found it.
- Paid-provider authorization travels in a context variable, so any thread fan-out
  on a paid path must copy the context. `trip_freshness` did not, which would have
  made an explicit recheck silently check nothing.
- Rolling alert windows are appended to and summed from whichever thread emitted
  the event. Unsynchronized, an eight-way prefetch raised "deque mutated during
  iteration" from inside the cache-hit path; re-summing the window per event also
  made every cache hit O(window). Keep the running total, and hold the lock over
  the arithmetic only -- never over the alert's own file I/O.
## 2026-09-12 - Count View Work And Distinguish Quota Rejections

- Creation counts do not measure provider load: map, gallery, switch, and
  destination requests can spend independently. Bind their resolved trip ID to
  the shared usage batch before provider work, including across worker contexts.
- Lock the entire photo cache-check/fetch/update operation per place. Locking
  only dictionary access lets simultaneous panels resolve the same photo twice.
  A failed refresh must not replace usable URLs or advance their freshness.
- Keep quota-rejected attempts observable without pricing them as successful
  responses; retain the precise quota limit in alerts. Gross catalog estimates,
  eligible regional rates, free allowances, and provider invoices are distinct.

## 2026-09-12 - Count Bytes And Writes, Not Only Events

- Kashmir's 83 retained events contained 5.36 MB of uncompressed data: 12 model
  starts plus six wire requests and duplicate nested tool callbacks. Give bodies
  one owner, keep normal successes metadata-only, and bound failure excerpts.
- An asynchronous diagnostic queue may lose events on overload/crash; expose that
  explicitly and keep trip persistence and monetary accounting outside it.
- Test-contaminated provider ledgers cannot establish real API usage. Cache-hit
  rows marked attempted=false are not remote requests; attribution alone does not
  prove that a record is real or synthetic.
- Use task-named agent branches for features. Reuse gpt-bugfixes only when clean
  and idle; generic Coordinator branches obscure ownership across active agents.
- Offline replay of the six recorded Kashmir HTTP attempts reduced that layer
  from 4,417,663 to 157,761 uncompressed bytes (96.4%) while retaining all attempt
  metadata and bounded error evidence. This measures stored representation, not
  live application latency or the whole telemetry footprint.
## 2026-09-12 - Persist The Draft And Learn Without Approval Gates

- A profile suggestion is not saved memory. Explicit conversational facts need an
  automatic durable write, a visible receipt and conditional Undo; uncertain facts
  should not become permanent defaults. Schema defaults must not defeat stated facts.
- First-plan completion belongs in the graph policy and persisted state, not just
  prompt wording. Obsolete kickoff cards must not block an empty itinerary, and
  the saved family roster must outrank stale legacy counters.
- Background extraction needs recent context, durable pending work, idempotency,
  and isolated request snapshots. Preserve concurrent edits and newer facts when
  retrying older failed messages; do not make provider latency a chat input gate.
- Agent-identifiable task branches keep concurrent ownership clear. Git branches
  are cheap; isolated dependency installs and runtimes are separate choices.


## 2026-09-12 - Prove Concurrency Without Racing The Host

- Full two-way sync ran overlapping suites, and elapsed-time assertions confused
  host contention with serialization. Rendezvous barriers prove tool calls and
  cache-hit logging overlap; a timeout remains only a deadlock guard.
- Search correctness needs a controlled clock, with deadline exhaustion tested
  separately. Likewise, route-contract tests use deterministic measurement ticks
  while explicit boundary tests preserve the benchmark's real p95 rejection gate.
- Live request admission tests should isolate background learning and release
  blocked model work before joining their executor, even when an assertion fails.
- Native validation output must be piped into PowerShell's transcript. An exit
  code saying pytest failed without the failed nodes is insufficient repair evidence.
## 2026-09-12 - Inspect Full Process Identity and Wait for Exit State

- POSIX process ownership must use untruncated command output (`ps -ww`); long interpreter arguments can hide the session marker and falsely classify a live worker as stale. A long-command regression protects the shutdown boundary.
- Pipe EOF precedes final process exit, and a killed descendant can remain a zombie until its parent or init reaps it. Lifecycle tests must wait for bounded exit/reaping and distinguish executing processes from zombies rather than assume PID disappearance is immediate.


## 2026-09-12 - Bound Frontend Workers And Flush External Updates

- A fresh worktree with four Vitest workers still timed out starting jsdom
  workers under concurrent validation. Limit the shared pool to two instead
  of increasing every test timeout.
- Wrap externally dispatched preference changes in React act so assertions
  observe the resulting effects, rather than racing a one-second polling window.


## 2026-09-12 - Preserve Mock Types Across Integration

- Assertions that inspect recorded mock arguments need a declared argument
  signature. A zero-argument mock records an empty tuple, and a generic unknown
  record cannot prove a polyline path is an array; declare the inspected fields.
- A second fan-out regression exceeded its 500 ms ceiling by only 15 ms under
  integration load. Use a rendezvous to prove overlapping execution in every
  concurrency contract, including shared outbound fan-out.

## 2026-09-12 - Telemetry On The Cache-Hit Path Became The Cost It Measured

- A fully cached `GET /trip/workspace` took nineteen seconds with zero provider
  calls. Profiling the hit path, not the trip logic, found it: 19.7 ms of
  telemetry per cache hit, and a warm trip view serves 736 of them. Forty-one
  percent of that was `dataclasses.asdict` deep-copying a frozen six-string
  attribution, six times per hit.
- Coalescing a ledger row after the caller has already built the record and
  emitted its event saves the storage, not the work. Merge at the point of
  entry and keep the aggregate counters in step there.
- Deduplicating requests moves the user-visible paint onto the slowest one. The
  itinerary used to appear at 2.5 s from its own endpoint while the workspace
  payload ground on for 19 s; making the panels wait for that payload was a net
  win for the server and a regression for the person watching a blank pane. A
  wait like that needs a bound, so the fallback is a duplicate fetch rather
  than an empty screen.
- A generation counter shared by two kinds of refresh cannot tell "superseded"
  from "a different request started". The view-only refresh a focus click makes
  produces no seed, so the panels waiting on a seed need their own generation.

## 2026-09-12 - Price known calls before applying interaction safety floors

- Missing Tavily pricing and free weather marked billable made cost_ledger apply its INR 40 fallback to ordinary views. Give known operations explicit prices or a narrowly scoped nonbillable classification; retain fallback for genuinely unpriced paid operations.
- A pricing fix does not repair persisted counters. Reconcile identified complete settled interactions with an idempotent, version-checked credit; preserve unmatched spend and avoid claiming provider billing or unverified monthly credits.


## 2026-09-12 - Give The Model The State Its Policy Already Knows

- Loading the active trip for completion policy does not make those facts visible
  to the model. Inject a compact fresh snapshot on every invocation so resumed
  conversations and trimmed tool history can resolve short follow-ups correctly.
- Test the actual model input with no prior chat history and after switching trips.
  This proves context delivery; it does not prove a live model obeys the instructions.

## 2026-09-12 - Default To The Selected Trip, Gate Departure

- Generalize from the owner's example into a contract across destinations and
  request types. Prompt examples alone do not prevent lifecycle mistakes: remove
  trip creation from ordinary follow-up tool bindings and test the bound tools.
- Broad new-trip regexes confuse component edits and place names such as New York
  with lifecycle intent. Use conservative whole-trip request detection; old input
  card answers cannot authorize creating another trip.
- Share departure-notice decisions across JSON and SSE. Stream the notice before
  model work and persist it in the final reply so refresh and replay retain context.


## 2026-09-12 - Require Consent Before Leaving The Selected Trip

- Detecting lifecycle intent is not consent. Keep creation and resume tools out of
  ordinary follow-ups, return a deterministic confirmation before model work, and
  admit only an affirmative answer to the immediately preceding question.
- A graph-generated answer has no model token stream. Test JSON and SSE against
  the real graph so confirmation questions reach the client and persisted chat.
- Exception class alone cannot locate a failed setup step. Record bounded source
  filenames, line numbers and function names without prompt text or exception
  payloads. The observed Goa AttributeError did not reproduce during setup replay
  against the archived draft on current code; that is not proof of a live fix.
## 2026-09-12 - Separate Browser Boot From Workspace Data Latency

- An empty HTML root and blocking remote font stylesheet can leave no visible
  progress before React starts. Ship a small system-font status in HTML, keep
  fonts optional, and preserve a status while route modules load.
- A restart only loads the checked-out revision. An off-by-default diagnostic
  flag on an unmerged PR cannot disable a running master build; verify publication
  and process restart separately from the configuration change.
- Backend request durations do not measure browser cold startup. Report the
  observed timing layer and avoid claiming an unmeasured end-to-end speedup.

## 2026-09-12 - Keep Flight Edits Out Of Whole-Trip Repair

- Kashmir's flight-only request ran 53 model rounds and 49 saves because generic
  completion gates forced hotel/meal research and then repeatedly repaired old
  gaps. Scope completion checks and tool availability to the requested component;
  enforce preservation at persistence, not only in prompt wording.
- A successful tool return can say "no material changes". Treat consecutive no-op
  saves and identical rejected saves as lack of progress and end tool work. A
  second completion rule must not bypass the first rule's bounded save attempts.
- A setting named full prompt logging still truncated after 20,000 characters.
  Verify the retained tail and tool configuration, not merely that a log field
  exists. Turn ordinals count user requests; many model rounds can share one turn.


## 2026-09-12 - Recover model calls without replaying trip writes

- Retry an incomplete model invocation rather than its surrounding graph. A real
  streamed-model fault test proves that an already executed save happens once,
  failed fragments never reach the response, and a persistent disconnect terminates.
- A new human-readable hotel gap can accidentally become a hard completion gate.
  Classify research explanations as lodging gaps and test bounded completion as
  well as persistence. Keep property identity separate from room inventory.
- Resetting a route at an unresolved transfer must preserve prior local segments.
  Measure and render segments independently; flattening them before calculating
  legs invents a connection across the unresolved gap.

## 2026-09-13 - Test Parsers Against the Tool's Real Output

- `suite_health` refused every real pytest run that had a failure: it matched on
  junit's `file` attribute, which pytest's default `xunit2` never writes. Its
  test fixture invented `file=`, so the parser passed its tests and failed its
  only job. When code parses another tool's output, generate the fixture by
  running that tool, not by writing the shape you expect.
- A vitest file whose worker never starts is absent from the json report, not
  failed or skipped, so the totals still read as a clean run. Compare the
  executed files against `vitest list --filesOnly` to catch it.
- `restoreMocks: true` does not clear call history on a hoisted `vi.fn()` in
  Vitest 4. A `not.toHaveBeenCalled()` passed alone and failed after earlier
  tests in the same file; clear hoisted mocks in `beforeEach`.
## 2026-09-13 - Prove push rights and pin the commit before a deploy builds

- A canary deploy failed at `docker push` eleven minutes in, after Bicep
  validation, what-if and a full build, although its credential preflight had
  passed. The preflight read the image manifest; the package is public, so the
  read succeeded anonymously while Docker's credential store held nothing for
  `ghcr.io`. A read against a public resource proves no identity. Verify the
  credential that the failing step will use, with the authority that grants it
  (GitHub's `/user` owner and `write:packages` scope), and do it before slow work.
- The same run named its image after the commit it started on, but the primary
  checkout was fast-forwarded mid-run and the build read the live tree, so the
  tag and the contents could disagree. Resolve the commit once, then build from
  a `git archive` export of it. BuildKit caches by content, so a fresh export
  directory still reuses every layer.

## 2026-09-13 - Tests Inherit the Checked-In Profile

- Importing `tripplanner.config` loads `local.env` into the test process. When
  the owner set `TRIPPLANNER_FLIGHT_RECORDER_VERBOSE=1` there, three recorder
  tests failed: they pinned the recorder on but not verbosity. Pin every flag a
  test's assertion depends on in the shared autouse fixture, not only the master
  switch.
- Do not order recorder evidence by spool file name. Files are named
  `<time_ns>-<uuid>`, one per (user, trace) group per flush, and on Windows two
  files often share a `time_ns`, so a request that changes user mid-flight made
  "last event" a coin flip. Sort by `(unix_time, sequence)` as export does.
- A size cap is also a scan cost. Raising the spool cap to 500 MiB meant walking
  tens of thousands of files after every batch and every 2-second drain, so
  `prune_spool` now runs at most once a minute per directory.

## 2026-09-13 - Find the slow layer before blaming the remote service

- "Bicep validation" measured 60s and 255s on the same template. A timestamped
  `az --debug` trace put about 5s in ARM and the rest locally, before any request:
  `az` launches `bicep.exe` for the template and again for the `.bicepparam`, and
  each launch ranged from ~4s warm to tens of seconds under memory pressure or
  just after Modern Standby. The slow deploy had started 72s after resume.
- The fix was to stop paying for a redundant compile, not to tune Azure: what-if
  already runs ARM template validation and `create` repeats it, so a standalone
  `validate` bought nothing. When removing a step that produced diagnostics,
  make the surviving step report them; what-if had been discarding stderr.
- A timing loop that crosses standby reports sleep as work. Check Kernel-Power
  506/507 events before believing an outlier.

## 2026-09-13 - Keep suite evidence aligned with successful completion

- The API now publishes assistant text on a successful `trip_agent` completion;
  a benchmark fake emitting only raw model chunks no longer exercises that
  contract. Update the producer fixture when its event protocol changes, while
  retaining exact JSON/SSE reply parity assertions.
- Hotel fallback and disconnected map segments changed intentionally. Stub both
  hotel inventory and Places research, assert unresolved inventory explicitly,
  and prove absent ground legs while retaining pins on both sides of the gap.
- A passing report artifact is insufficient evidence when its runner exited
  abnormally. Preserve runner status and expected file inventory through report
  generation; require execution evidence before retiring a baseline entry and
  preserve the other suite when updating only one.
## 2026-09-13 - Fakes Cannot Check a Callback Contract; More RU/s Cannot Fix One Partition Key

- `storage_cosmos._ru_recorder` returned a one-argument `response_hook`.
  azure-cosmos calls it as `hook(headers, result)` after a request succeeds, so
  every Cosmos read and write raised `TypeError`, even though Cosmos had completed
  the operation. Every test faked the container object, so the SDK never got to
  call the hook. When code hands a callback to a library, the test has to let the
  library make the call: drive the real client over a fake HTTP transport, as
  `test_request_charge_hook_matches_how_the_sdk_calls_it` now does.
- A synthetic partition value (`_shared`, `_global_`) that every request names
  confines that workload to one physical partition's slice of throughput and to
  20 GB of storage, however much RU/s is provisioned. Derive the value from the
  item id instead (`place_cache_layout.partition`), which keeps point reads intact.
  Changing the value is a data migration, not a config change. Rows that never
  expire (`CACHE_STABLE_FOREVER`) will not age out, so readers need a legacy
  fallback plus a migration script.
- Do not shard a counter that enforces a ceiling: a check against one shard
  cannot see a concurrent hold on another. Keep the single document and remove
  the contention instead. `cost_ledger` group-commits every mutation in the
  process into one read and one write, and shrinks the document, since every
  commit rewrites all of it.
- A sizing profile entry nobody measured can be wrong by 6x. `trip_costs` was
  priced at 2 KB; the real window document was 11.6 KB. When real traffic RU is
  unavailable, measure document size by running the code's own mutators to
  steady state, not by reading the code.

## 2026-09-13 - A Derived Capacity Needs a Billing Ceiling, and the Real Deployment Checked

- Burst sizing raised provisioned Cosmos throughput first to 600 and then to 700
  RU/s per database, 1400 RU/s in an account whose free tier covers 1000. The
  next infra deploy would have billed 400 RU/s around the clock, against the
  owner's explicit no-billing policy. The derivation had one input nobody
  enforced: what the owner is willing to pay. Put that policy in the model as a
  hard cap (`freeTierAllocationRuPerSecond`) that the derivation cannot exceed
  and refuses to break. Over-provisioning is billed hourly whether used or not;
  an under-provisioned burst costs only a retried 429.
- Before telling the owner what their account costs, query it. `az cosmosdb`
  showed two databases at 400 RU/s, 800 total and free, while the guardrails file
  implied three databases and an overflow that did not exist.
- Partition key cardinality is not a cost lever. RU are charged per operation and
  per provisioned RU/s, never per logical partition. A hot partition only binds
  once a container spans several physical partitions (past about 10,000 RU/s or
  50 GB), so say plainly when a partitioning change is future-proofing rather than
  a fix.

## 2026-09-13 - Check a Fix Against Today's Scale Before Paying for Its Migration

- The `places_cache` bucketing from #319 was reverted the same day. At 1000 RU/s
  and a few GB, even 5x growth never reaches the thresholds where a hot logical
  partition binds. It added a fallback read, a migration script to run on every
  database, and a sync guard, for no present or near-term return. Before
  building an infrastructure-shaped fix, state the scale at which the problem
  begins, compare it with measured and projected load, and only proceed if they
  are close. The ledger group commit stayed: contention on one document happens
  at any throughput.
## 2026-09-14 - Booking intent must outlive a provider quote

- A provider may reuse an offer ID while changing its price. An override path
  that treats the active ID as an unconditional no-op cannot accept that refreshed
  price. Keep the selected intention separate from refreshed evidence, then apply
  the explicitly accepted facts and calculate the delta from the saved selection.
- Changing a reported product must clear old room/fare terms and coordinates;
  retaining its original intention in a separate snapshot preserves history
  without presenting the previous product's evidence as the actual booking.
- Prove these boundaries with exact-ID refresh and product-replacement tests,
  plus redacted packet and fake-email checks. A UI that looks correct alone does
  not establish price continuity, privacy or idempotent external delivery.


## 2026-09-14 - Large diagnostic rows can freeze an otherwise small local workspace

- Local had only six trips, but 6,563 usage documents and 67,917 recorder rows.
  Emulator PostgreSQL logs identified the actual failure: query results exceeded
  its 4,096 KiB buffer. Inventory queries were fast; selecting full usage batches
  included large telemetry arrays and retried HTTP 500s. Read nested accounting
  entries directly. On this emulator, filtered parent scans also materialize
  whole documents; use unfiltered entry/metadata scans and filter dates in Python,
  while hosted Cosmos retains server-side date predicates and legacy-row reads.
- A synchronous SDK call inside an async HTTP route blocks unrelated requests.
  Use FastAPI's worker-pool route for synchronous reporting and prove a health
  request completes while a reporting read is deliberately held open.
- A missing lazily created analytics collection is an empty dataset, not a
  dashboard failure. Catch only that absence. Surface other errors, prevent
  overlapping refreshes, and discard stale range responses so failures cannot
  masquerade as endless Loading.


## 2026-09-14 - A fast cache hit is not a page-load performance fix

- The first local Operations fix removed emulator errors and event-loop stalls,
  but a 60-second blocking cache still imposed a 24-second scan after expiry or
  process restart. Persist the last successful snapshot and refresh it outside
  navigation. Keep freshness visible and preserve old data on a failed rebuild;
  an unavailable report must never masquerade as zero measured cost.
- Measure browser content readiness as well as API duration. The original
  dashboard transferred roughly 3 MB of drilldown data, mostly background
  interactions that its UI never rendered. Filter those detail groups at the
  dashboard boundary while retaining all aggregate totals and the source ledger.
- Validate cold process memory, expired snapshots, blocked rebuilds, absent
  snapshots, and identity/range isolation. A single warm request or an early
  loading label is not evidence that the useful page meets its latency target.

## 2026-09-14 - Finish planning before inviting itinerary review

- The local Rameshwaram turn made five chronology-rejected saves, persisted eight
  draft days, then hit no_progress after hotel and restaurant research separated
  two no-op saves. Compare consecutive saves against the same evidence; a new
  research batch is progress, while repeated unchanged saves still need a guard.
- Chronology diagnostics used the rejected start time to validate the next stop,
  forcing repeated small repairs. Propagate the minimum corrected start through
  the circuit so one rejection describes all downstream corrections together.
- A completed model call can still contain tool calls, and an SSE done event can
  precede pane loading. Publish terminal prose only, await the workspace refresh,
  then reveal the reply and release Send together. Test this with a deferred
  refresh promise and a real graph containing a tool-call preamble.
- A successful workspace HTTP response does not prove what the browser rendered.
  Keep the confirmed backend stop distinct from an unverified persistent empty-pane
  report; guide/photo warming after a turn is not background itinerary generation.

## 2026-09-14 - A complete road trip needs identities and decisions

- The eight-day Rameshwaram draft contained two Day 7 alternatives as real stops,
  no selected hotels, and a Kanyakumari attraction on its Rameshwaram day. A day
  count is not coherence: reject unselected route branches at persistence, track
  hotel research by city, and require selection when grounded candidates exist.
- A map GET cannot resolve uncached Bangalore coordinates under the read-only
  provider policy. Prepare endpoint and day-locality metadata during the authorized
  save, without requiring a later background task to complete the circuit.
- Drive pin extraction registered only the departure city and skipped that when
  another anchor existed. Register both ends; an unresolved hotel closes the
  transfer at its named city, rather than absorbing subsequent sightseeing.
  Preserve a concrete carried stay ahead of the city-center fallback.
- The 300 km cutoff for inferred local hops was also used to reject explicit
  drives. Keep inference limits distinct from declared intercity transport, and
  prevent timing repair from moving an attraction into a different overnight city.

## 2026-09-14 - Verify the save, not the assistant's repair claim

- Live replay exposed hotel locality false negatives for Rameshwaram/Rameswaram.
  Canonicalize known aliases with whole-place boundaries; arbitrary substring or
  fuzzy address matches can select the wrong city.
- A hotel-selection nudge overrode the previous chronology rejection, and notes-only
  saves retired the repair loop. Preserve rejection details and enforce all-day
  coverage at the tool boundary whenever the graph requires a full repair.
- Even a final prompt containing saved JSON did not prevent the model from narrating
  rejected changes as saved. Render stopped-run replies directly from persisted
  days and gaps, and test both the graph and API safety-limit exits.
- Apply locality normalization to research coverage as well as provider filtering.
  Otherwise a successful Rameswaram search leaves Rameshwaram pending forever.
  An end-to-end policy test must show that alias evidence advances to selection.

## 2026-09-14 - Repair must preserve which side of a drive a stop belongs to

- Live saved-state validation found that settlement assumed a 90-minute hotel
  stop while chronology allowed 45. Valid checkout anchors moved after drives,
  creating false intercity jumps. Reuse the validator duration rather than a
  second default; test the saved circuit order, not just increasing clock times.
- A flight-style departure rule placed all stops before a return drive, including
  home arrival. Road journeys need chronological endpoint handling. Obsolete
  Option A/B legs also must not be restored as if they were booked commitments.
- A forced write cannot read get_trip_plan first. Supply its actual persisted
  stops with the repair instruction rather than asking the model to preserve
  details it cannot access in that phase.
- Inspect unmapped candidates as well as missing coordinates. Bangalore was fully
  geocoded to Bengaluru but rejected as a name mismatch; the Rameswaram and
  Kanniyakumari hotel addresses also failed locality checks. Reuse known aliases
  at map identity boundaries, retaining rejection of genuinely different cities.

## 2026-09-14 - Validate the endpoint semantics as well as stop order

- The road circuit was finally correct but the presence guard still rejected
  arrival home after the return drive. Reuse the existing home-endpoint identity
  in both presence validation and map anchors rather than treating it as a sight
  or searching for a business named Bangalore home.
- Checkout fitting, chronology and feasibility disagreed about the 10-minute
  road departure buffer. Share the departure-buffer calculation and distinguish
  an actual journey from its terminal-arrival marker; preserve airport buffers.
- Verify persisted coordinates, not only visible map anchors. Cache annotation
  used the broad trip destination and stamped a Kanyakumari business onto Bangalore
  home. Use the day locality for regular stops and known origin identity for a
  generic home-arrival row, while preserving explicit confirmed bindings.


### 2026-09-14 — Reproduce projection and validation, not only repaired state

The Rameshwaram replay exposed correct saved coordinates being replaced by a
multi-city cache lookup in the itinerary projection, while the guard ignored saved
coordinates. Independently, transfer travel was counted twice and hotel wrapping
moved an afternoon rest after dinner. A repaired trip with all days present did not
prove a fresh plan would have coherent geography or clocks. Regressions now cover
saved identity versus stale lookup results, cold-cache physical feasibility,
transfer allocation, cumulative lateness/midnight, and preserved hotel ordering.
Keep planned clock values distinct from feasible arrivals and share route arithmetic
between the validator and renderer; unknown geography is not zero travel.

## 2026-09-15 - Every fallback request needs its own completion bound

- A workspace bootstrap timeout allowed individual panes to recover, but the
  itinerary fallback request itself had no deadline. A pending fetch therefore
  preserved `Loading itinerary` forever after home-to-planner navigation. Bound
  each fallback independently and replace indefinite loading with an actionable
  retry state.
- Prompt prose and a toolbar warning did not make long-drive meal coverage part of
  completion. Put traveller-sensitive requirements in deterministic validation so
  the planning loop researches and persists the missing stop before presenting the
  itinerary. UI notices should report state, not hand routine planning work back to
  the traveller.

## 2026-09-15 - Reproduce the application render lifecycle

- The itinerary spinner persisted even after a fetch deadline was added because
  the actual failure did not involve a pending request. A render mutated the
  consumed-seed ref before the state update committed. Strict Mode replay kept
  that ref, discarded the state update, and skipped both seed application and
  fetching. Move consumption into the effect with the state update, and test with
  the same Strict Mode wrapper as the application. Cover arrival, remount, and
  explicit revision so avoiding duplicate reads does not suppress future refreshes.

## 2026-09-15 - Validate coverage in time and preserve search context

- Presence is weaker than coverage: dinner after a nine-hour drive did not feed
  travellers during the journey, and splitting the drive bypassed a per-leg
  threshold. Check the driving intervals between usable timed meals, while keeping
  geography/physical feasibility under the existing itinerary guard.
- One dietary token anywhere in a day cannot confirm several restrictions for
  every meal. Match complete requirements, preserve unknown/negated evidence, and
  route the missing evidence into the existing research/completion policy.
- Booking search defaults are part of the trip data contract. Project each saved
  stay's city, dates and occupancy from the backend, preserve the explicit party,
  and test the submitted provider arguments as well as the visible fields.

## 2026-09-15 - Reconcile identities against calendar coverage

- Range membership does not prove calendar order. Bind each day number to the
  departure date and use that date for closure checks as well as completion gates.
- Headcount is semantic data: numbers in ages are not passengers. Share an
  explicit party parser between search defaults, quote compatibility and pricing;
  keep unknown counts unverified rather than asserting a match to a default.
- A reported booking is truth about a purchase, not proof that every linked day
  remains covered. Reconcile nights separately, retain checkout as a morning
  occurrence, and test map projection too: a fallback loop can otherwise recreate
  a hotel return that persistence correctly removed. Scope recovery by booking
  identity so repeat-city stays and independent replacement bookings survive.

## 2026-09-15 - A Sync Export In An Async Route Freezes The Whole App

- A local Standard PDF export with photos took 1,547s. Image fetching took about
  45s (28 images one at a time, one 12s CDN timeout plus a 10s Places fallback).
  About 25 minutes went into browser print attempts. ReportLab then paid for
  another 45 serial photo fetches. The route was `async def` doing blocking I/O,
  so every other request queued behind it and they all completed the same
  second the export returned. Any route that renders, fetches or spawns a
  process belongs in `asyncio.to_thread`.
- The print wedge did not reproduce offline. Headless Chrome printed the same
  4 MB packet in 3-13s, and `subprocess.run` timeouts held in isolation. It did
  line up with a prod deploy, a canary deploy (Playwright Chrome smoke tests)
  and suite-health all running at once, and it released one second after the
  deploy exited. When a hang cannot be reproduced, remove the ways to wait
  rather than tuning timeouts: a private `--user-data-dir` per attempt, no
  captured pipes, a process-tree kill, a total deadline, and no retrying other
  browsers after a hang.
- To time a worktree's code against real config, run from a directory whose
  code has `.env`: settings resolve `.env` beside the code, not in the working
  directory. Without it, static maps silently fall back to SVG and a
  "faster" run is really a different packet. Compare image counts, not just
  timings.

## 2026-09-15 - A Step Function In A Shared Cost Is An Optimiser Bug Waiting

- Sharing one local-travel estimate between the renderer and the validator was
  right, but the estimate was a step function: 1.5 km walked took 20 min, 1.6 km
  by taxi took 4. The trip rebalance hill-climbs on that cost, so a tidy
  clustered day scored as more travel than a scattered one and it traded stops
  apart, reporting four "moves" that cancelled out and left gaps in both days.
  Any cost an optimiser reads must be monotonic in the quantity it stands for;
  band each mode from the previous band's edge instead of from zero.
- A read-only `az containerapp list` after a 19-minute canary deploy hung seven
  minutes and died on a TLS reset (WinError 10054), throwing away a verified
  canary. `az` stderr never reaches a PowerShell transcript: the traceback was
  only in `~/.azure/commands/<timestamp>.<command>.<pid>.log`. Retry idempotent
  control-plane reads and include the CLI output in the thrown error.
- A nested script's `Stop-RunLog` stopped its caller's transcript, so
  `canary-deploy.log` ended at the image push and never showed the deploy or
  smoke stage. A shared begin/end helper needs a depth, not a flag.
- Suite health started beside `deploy-prod.ps1` filed six vitest timeouts as NEW;
  all passed serially. Record what shared the machine and never accept a baseline
  from that run. The one serial failure was Testing Library's 1s `findBy`
  default against a 2s cold first render of `<App />`: `testTimeout` had been
  raised for this machine, but `findBy` has its own budget.
- The shared `.venv` imports `tripplanner` from the primary checkout's `src`
  (editable install). Running pytest in a worktree without
  `PYTHONPATH=<worktree>\src` silently tests master's code, not the fix.
- A git process on the owner's Windows machine measured 0.5-1.5s at times
  (`git config` alone 1.5s), and ~0.25s at others. Tests that build fixture
  repositories should write `.git/config` directly and avoid bare remotes and
  hook shells; the Lab store tests went from 6-27s to under 1.5s. One run of
  that test also stalled 18 minutes inside a synchronous git spawn and never
  reproduced; `execFileSync` has no timeout, so a stall freezes the whole
  process, vitest's own test timeout included.

## 2026-09-15 - A Green Suite Can Still Be Lying Or Loud

- A clean suite-health report hid three problems. The corpus-generation tests
  let `place_cache.collect` reach the owner's real Cosmos emulator on
  localhost:8081, because the network guard allowed every local address; each
  refused IPv6 attempt also cost ~2s. A localhost allowance has to exclude the
  ports of real local services.
- "--- Logging error --- I/O operation on closed file" came and went between runs.
  `setup_logging(force=True)` inside a `capsys` test left a root handler on the
  closed capture buffer; whichever later log line landed on that xdist worker
  printed the traceback, here a background writer thread. Restore global logging
  state per test instead of chasing the thread that happened to log.
- A test file that said "Not a test of behaviour; a measurement" and asserted
  nothing cost 3-14s per run. Delete measurements from the suite once the
  question is answered; the history keeps them.
- A `.tsx` test that renders nothing still paid ~1s for jsdom under the
  `**/*.test.tsx` project rule. `// @vitest-environment node` removes it. Vitest
  `threads` was slower than `forks` on this Windows machine.
- Process creation itself is the unbounded cost here: `git --version` and
  `node -e 0` each took 1.0-2.5s under load with Defender scanning. The Lab store
  tests spawned ~9 git processes and timed out in two health runs after a fixture
  trim. `commitSelectionStore` now takes a `GitRunner`; its unit tests assert the
  exact commands (pathspec on add and commit, push after commit) in milliseconds.
  Reserve real subprocesses for tests whose subject is the subprocess.

## 2026-09-22 - Detect installed capabilities before package ownership

- A package manifest is an inventory, not proof that an app is absent. Discover
  vendor executables and normal application locations before invoking a package
  manager; missing PATH entries should not trigger duplicate installations.
- Refresh extension inventory after installations that can add dependencies.
  A located extension is not evidence that it shipped built into the editor.
- Bootstrap code must run in the launcher's fallback runtime: Windows PowerShell
  5.1 lacks `$IsWindows` and `Join-String`. Hand off to PowerShell 7 explicitly.

## 2026-09-24 - Verify what a lookup answered, not only whether it answered

- Google Places answers every text query with something. Appending a multi-city
  destination ("India Gate Delhi, Agra, Jaipur") made a tour agency named after the
  cities the top result for 42 stops, and "08:00" resolved to the same agency. A paid
  lookup needs an identity check on the result (shared name words, several candidates
  from the same billed request), and two classifiers for "is this a place" drift
  apart; `places_cache` now defers to `place_confidence`.
- Sorting a day by its times looks like the fix for out-of-order stops but produces a
  different wrong order when the times themselves are wrong (Kerala: backwaters after
  the car left). Repair only what follows from the journeys (a stay being left goes
  before the departure) and hand genuine time conflicts back to the agent.
- A prompt rule is not a guarantee: the planner prompt forbade silent omissions, yet
  "Include the flights" and "verify entry requirements" were dropped in 18 corpus
  trips. Deterministic detection of unambiguous asks plus an explicit
  `dropped_requests` escape turns a silent miss into a visible decision.
- An evaluation input must be scoped to its subject: each corpus record carried the
  whole 13 MB place cache, so the judge could never run and the incremental audit
  spent about 95% of its time hashing it. Measure the payload before tuning the loop.

## 2026-10-03 - A fact the plan states must outrank a fact the cache might know

- The trip repair decided which side of the London-to-Paris train a stop was on from
  cached coordinates. A London sight looked up under the day's "Paris" heading had
  none, every distance check went silent at once, and the optimiser re-timed
  Buckingham Palace and the London hotel to the first free slot after the train.
  The plan already said where the traveller was: its journeys. Derive locality from
  the plan's own structure first and let lookups only refine it.
- Timetables are local clocks; durations are not. Adding a ten-hour duration to a
  09:00 Bangalore departure put the traveller in London at 19:00 instead of 15:00,
  the chronology gate rejected every realistic afternoon stop, and the model learned
  to start the trip at 18:00. A missing duration was worse: a 90-minute domestic
  default made Bangalore to London a 1.5 hour flight. Trust the stated arrival, and
  show nothing rather than a duration derived from two clocks in different zones.
- A gate keyed on vocabulary misses facts phrased without it. "We will be driving
  in my own personal car" named no trip word, so the turn counted as no planning
  intent, nothing forced a save, and every day kept "take a taxi". Classify the
  message by what it changes about the trip, and check the saved plan for every
  row the new fact contradicts rather than trusting the edit to be complete.
- Two views of one place must share one identity rule. The map pinned "South Bank"
  from "Southbank Centre" while the itinerary's stricter check dropped its
  coordinates, so the leg simply vanished and the arrival-day return row, which
  required coordinates, vanished with it.


### Cosmos identity migration separates data access from schema ownership

A checked-in identity flag does not prove hosted identity use: verify image
contents, deployed environment variables, credential precedence and role scope
together. Managed-identity Cosmos clients should obtain existing database and
container proxies; create-if-missing and TTL/index changes belong to IaC. A
read-only debugging path needs its own Reader identity and direct point reads,
not imports of application initialization. Issue #359 records the implementation;
canary/production authentication still requires live rollout validation.


### 2026-10-03 - Unknown transfers are not zero travel

The Europe Day 6 production card reported zero while Map showed a measured
Luxembourg Gardens to Notre-Dame edge. Production predated the shared route
identity fix, and the hotel was still a placeholder. Count unresolved adjacent
local edges separately from the measured subtotal; preserve known legs without
inventing coordinates for a hotel or cruise operator. Provider aliases accepted
by Map can supply rating evidence while opening hours retain stricter matching.
Verify the running immutable image and live identity settings: a merged change
does not prove rollout, and production was still using key authentication.


### 2026-10-03 - PowerShell traps must retain their error record

A bare `throw` inside a deployment `trap` replaced a useful missing-GHCR-scope
exception with `ScriptHalted` in the terminal, though the transcript retained the
original error. Capture `$_` before cleanup and explicitly throw that error record
after timers and transcript closure. Execute the actual trap in a hermetic harness
and assert its exit status, cleanup and original message; source-string checks alone
would not prove PowerShell propagation semantics. Authentication scope repair remains
a manual operator action rather than an automatic deployment permission expansion.


### 2026-10-03 — Separate deployment contracts from cached photo validity

- A canary rollout and its nine API checks passed, but the release gate fetched
  a cached Google CDN photo URL and failed with HTTP 403. The configured 180-day
  reuse policy does not extend the provider's signed URL lifetime.
- Validate the photo API payload and supported URL shapes in the release smoke,
  keep Maps authorization live, and label the result as contract verification.
  Preserve manual gallery validation so this narrower gate is not mistaken for
  proof that cached photos render. Test expired signatures, absent production
  photos, malformed contracts, and unsupported URLs without provider traffic.

## 2026-12-21 - A forced tool must be released when it stops making progress

- `trip_hotel_search_requirement` in `graph_policy` forced `search_hotels` until
  `unresearched_hotel_cities` was empty, and that match is by exact city name.
  A Kodaikanal trip whose day city read like a route never matched the searched
  city, so every phase was forced back to the same search. The model could not
  save, the chat repeated "Looked up stays, no live room rate", and the stream
  was cut by the hosting ingress timeout long before `MAX_TOOL_PHASES_PER_TURN`.
- Any gate that sets `tool_choice` needs a progress test of its own, not only
  its success condition: `hotel_search_stalled` releases the hotel gate once a
  repeated batch searches no city the turn has not already searched.

## 2026-12-31 - A provider refusal must fail fast, not wait politely

- Both production itinerary chats logged in December failed on 2026-12-21. Google
  Places rejected all 146 calls (125 HTTP 403, 21 HTTP 429). One turn searched
  hotels 43 times; the other spent 901 s saving a plan, and its stream was cut
  after 240 s of silence.
- The circuit breaker counted 5xx and 429 but recorded a 403 as success. For
  Google's Maps hosts a 401/403 describes the key or project, not the place, so
  it now counts as a failure. Other hosts keep the old rule.
- Rate pacing ran before the breaker check, so refused lookups still queued for a
  per-minute slot. Any wait for a quota slot must first check that the call would
  be allowed.
- `outbound_call` now carries `error_reason` (codes such as `BILLING_DISABLED`,
  never the message). Without it the logs could not say why Google refused.
- A long stream needs its own keepalive. `/chat/stream` sends an SSE comment every
  15 s of silence; clients ignore comments, so no client change is needed.

## 2026-12-31 - Build the image from the lockfile and public registries

- Two release builds failed because the 1ES mirror returned 404 for freshly
  resolved `langgraph` 1.3.6 and `langchain` 1.7.1. The GitHub workflow now passes
  the public npm and PyPI indexes; the Dockerfile default stays for local builds
  on networks that block them.
- Those versions were not the tested ones (`uv.lock` had 1.2.2 and 1.3.2). The
  image installed from `pyproject.toml` lower bounds, so a rebuild of an unchanged
  commit could ship different libraries. It now installs `uv.lock` exactly.
- An ARM what-if with no deletes does not prove secrets survive. `main.bicep`
  omits a secret whose value is empty, so a key missing from `.env.prod` is removed
  from the live app without appearing as a delete. Compare live secret names with
  the environment file before a full deploy.

## 2026-12-31 - Verify new telemetry in the hosted log, not only at the event call

- `outbound_call.error_reason` had a passing unit test but never appeared in the
  test site's logs. A refused call has `status="ok"` because the transport worked,
  and `_should_log_event` drops successful `outbound_call` events. Events with an
  `error_reason` now pass that filter and print it.

## 2026-12-31 - An unused response field can still leak a server key

- `/destination/overview` returned `map_url`, an embed link containing the
  unrestricted server Google key. The page had stopped rendering it, but every
  visitor still received it. The field is gone, and a test asserts that the
  overview never contains the key.
- Removing the field does not make an exposed key safe. Replace the server keys
  after the release that removes it.
