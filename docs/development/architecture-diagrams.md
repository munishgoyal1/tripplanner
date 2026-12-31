# Tripplanner architecture in diagrams

Drawn from the code on `master` at commit `49442ee`, 31 December 2026.
Ownership and contracts stay in [`../CODEMAP.md`](../CODEMAP.md). Update the affected
diagram when that structure changes.

Read diagram 1 first. Each later diagram zooms into one part of it.

## 1. The whole system

Every client ends up at one trip agent and one saved trip. The web and mobile apps go through FastAPI, which also serves the built web app. The command line calls the agent directly. All panes are different views of the same saved trip.

```mermaid
flowchart TB
    subgraph clients["Clients"]
        direction LR
        web["React web app<br/>frontend/src"]
        mobile["Expo mobile app<br/>mobile/"]
        cli["Command line<br/>cli.py"]
    end
    shared["Shared TypeScript client<br/>packages/tripplanner-client"]

    subgraph server["One Python container"]
        api["HTTP and streaming API<br/>api.py, web/*_http.py"]
        turn["Chat turn coordinator<br/>chat_turn.py"]
        agent["The one trip agent<br/>graph.py, graph_policy.py"]
        tools["Agent tools<br/>tools/, agents/trip_agent.py"]
        planner["Owner of trip changes<br/>tools/trip_planner.py"]
        views["View builder<br/>web/trip_view.py"]
        repo["Trip repository: revisions<br/>trip_repository.py"]
    end

    llm["Azure OpenAI"]
    providers["Travel providers<br/>Google, LiteAPI,<br/>Duffel, Viator,<br/>Open-Meteo, Tavily"]
    store[("Hosted: Cosmos DB<br/>Local: Cosmos or JSON")]

    web --> shared
    mobile --> shared
    shared -->|"HTTPS and event stream"| api
    cli -->|"in-process call"| agent
    api -->|"before and after<br/>each chat turn"| turn
    api -->|"runs the agent"| agent
    api -->|"direct edit"| planner
    api -->|"load panes"| views
    agent <-->|"prompt and tool choice"| llm
    agent -->|"tool calls"| tools
    tools -->|"search"| providers
    tools -->|"create or update trip"| planner
    planner -->|"save"| repo
    views -->|"read trip"| repo
    repo <--> store
    turn -->|"save transcript"| store

    classDef core fill:#1d2bd8,stroke:#1d2bd8,color:#ffffff
    classDef data fill:#dfe3f7,stroke:#5563c9,color:#14110f
    class agent,planner core
    class store data
```

## 2. The code: which file calls which

Follow the arrows down from the screen to storage. The two blue files are where most behaviour is decided. `graph.py` runs the agent, and `trip_planner.py` owns every change to a trip.

```mermaid
flowchart TB
    subgraph fe["Web app: frontend/src"]
        app["App.tsx<br/>refresh, focus, panes"]
        panes["ItineraryPanel, MapPanel,<br/>TripPanel, ChatPanel"]
        stream["hooks/useChatStream.ts"]
        muts["hooks/useWorkspaceTripMutations.ts"]
        feapi["api.ts, then the shared<br/>TripplannerClient"]
    end

    subgraph http["HTTP layer: src/tripplanner"]
        apipy["api.py<br/>/chat, /chat/stream"]
        triphttp["web/trip_http.py<br/>/trip/..., /trips/..."]
        other["web/account_http.py, booking_http.py,<br/>ops_http.py, runtime_routes.py"]
        guard["request_identity.py, request_limits.py,<br/>cost_ledger.py"]
    end

    subgraph brain["Agent"]
        coord["chat_turn.py"]
        graphpy["graph.py"]
        policy["graph_policy.py<br/>forced tool or stop"]
        prompts["prompts.py"]
        sets["agents/trip_agent.py<br/>which tools to offer"]
    end

    subgraph domain["Trip rules and tools"]
        cache["tools_cache.py"]
        search["tools/hotel_search, duffel_flights,<br/>google_places, routing, weather"]
        planner["tools/trip_planner.py"]
        rules["tools/itinerary_edit, trip_guard,<br/>trip_validation, day_order"]
    end

    subgraph view["View models: web/"]
        ops["trip_operations.py"]
        tv["trip_view.py"]
        parts["itinerary_view, map_view,<br/>day_journey, budget"]
    end

    subgraph out["Edges of the system"]
        prov["providers/"]
        hc["http_client.py"]
        repo["trip_repository.py"]
        cosmos["storage_cosmos.py<br/>or json_store.py"]
    end

    panes --> app
    app --> stream
    app --> muts
    stream --> feapi
    muts --> feapi
    app --> feapi
    feapi --> apipy
    feapi --> triphttp
    feapi --> other
    apipy --> guard
    triphttp --> guard
    apipy --> coord
    apipy --> graphpy
    graphpy --> policy
    graphpy --> prompts
    graphpy --> sets
    graphpy --> cache
    cache --> search
    cache --> planner
    search --> prov
    search --> hc
    prov --> hc
    planner --> rules
    triphttp --> ops
    ops --> planner
    ops --> tv
    tv --> parts
    planner -->|"via trip_history.py"| repo
    repo --> cosmos

    classDef core fill:#1d2bd8,stroke:#1d2bd8,color:#ffffff
    class graphpy,planner core
```

## 3. One chat message, start to finish

The reply text is not proof that the trip changed. The app reloads the saved trip after the turn, and only then says the plan is ready.

```mermaid
sequenceDiagram
    autonumber
    actor You
    participant Web as Web app
    participant API as api.py
    participant Turn as chat_turn.py
    participant Agent as graph.py
    participant LLM as Azure OpenAI
    participant Tools as Tools
    participant DB as Storage

    You->>Web: Plan 5 days in Kerala
    Web->>API: POST /chat/stream
    API->>API: Work out who is asking
    API->>Turn: admit
    Turn->>DB: Already answered this request?
    Turn->>Turn: Rate limit and concurrency check
    Turn->>DB: Load active trip id and transcript
    Turn->>DB: Reserve estimated cost
    API-->>Web: progress: thinking

    loop Until the agent stops asking for tools
        Agent->>DB: Read the active trip
        Agent->>Agent: Policy picks tools, or forces one
        Agent->>LLM: Prompt, trip facts, messages, tools
        LLM-->>Agent: Tool calls or final text
        opt Tool calls
            API-->>Web: tool started
            Agent->>Tools: Run them
            Tools->>DB: Read cache or save the trip
            Tools-->>Agent: Results
            API-->>Web: tool ended, receipt
        end
    end

    API-->>Web: token: final reply text
    API->>API: Log claims with no evidence
    API->>Turn: finalize
    Turn->>DB: Save transcript
    Turn-)DB: Learn preferences in the background
    API-->>Web: done, with trip id
    Web->>API: GET /trip/workspace
    API->>DB: Read the saved trip once
    API-->>Web: Details, Map and Itinerary together
    Web-->>You: Panes update, then the reply shows
```

## 4. Inside the agent loop

LangGraph has only two working steps here, the agent and its tools, and they alternate. The fixed rules in `graph_policy.py` run before every model call. They can stop the turn, force one specific tool, or leave the choice to the model.

```mermaid
flowchart TB
    start(["User message"]) --> confirm{"Would this replace<br/>the current trip?"}
    confirm -->|"yes"| ask["Ask the user to confirm"] --> finish(["End of turn"])
    confirm -->|"no"| stop{"Stuck, or over<br/>200 tool rounds?"}
    stop -->|"yes"| saved["Reply from the saved trip<br/>and list its gaps"] --> finish
    stop -->|"no"| forced{"Is a step still owed?"}

    forced -->|"new trip"| f1["Force create_trip_plan"]
    forced -->|"no hotel for a city"| f2["Force search_hotels, then<br/>search_places_with_reviews"]
    forced -->|"days missing or unsaved"| f3["Force update_trip_plan"]
    forced -->|"meal has no named place"| f4["Force nearby_restaurants"]
    forced -->|"nothing owed"| free["Offer core tools, and<br/>search tools if planning"]

    f1 --> model["Call the model<br/>retry once if it drops"]
    f2 --> model
    f3 --> model
    f4 --> model
    free --> model
    model --> calls{"Did it ask for tools?"}
    calls -->|"no"| finish
    calls -->|"yes"| mode{"Proposal-only turn?"}
    mode -->|"yes"| ro["Run read-only tools"]
    mode -->|"no"| rw["Run tools"]
    ro -->|"results"| confirm
    rw -->|"results"| confirm

    classDef core fill:#1d2bd8,stroke:#1d2bd8,color:#ffffff
    class model core
```

## 5. How data gets in, and how a trip gets saved

The first part brings provider data in. The second part writes a trip. A direct edit on the page uses the same trip owner and repository as the agent, but it skips the model.

```mermaid
flowchart TB
    subgraph read["Getting provider data"]
        direction TB
        call["Agent calls a search tool"] --> hit{"Fresh copy in<br/>tool_cache?"}
        hit -->|"yes"| result["Result goes to the agent"]
        hit -->|"no"| paid{"Google call without<br/>permission to spend?"}
        paid -->|"yes"| refuse["Refused, nothing spent"]
        paid -->|"no"| breaker{"Is that provider<br/>failing repeatedly?"}
        breaker -->|"yes"| degrade["Skip it and use the<br/>fallback, if there is one"]
        breaker -->|"no"| fetch["http_client.py<br/>calls the provider"]
        fetch --> keep["Store in cache"] --> result
    end

    subgraph write["Saving a trip"]
        direction TB
        upd["Agent calls update_trip_plan"] --> merge["Merge changes into<br/>the current trip"]
        merge --> repair["Repair order, travel legs,<br/>opening hours"]
        repair --> valid{"Dates, times, closures<br/>and budget caps OK?"}
        valid -->|"no"| error["Error text goes back<br/>nothing is saved"]
        error -->|"model tries again"| upd
        valid -->|"yes"| save["_save_active_trip"]
        edit["Direct edit on the page<br/>POST /trip/select"] --> lock{"Is a chat turn<br/>still running?"}
        lock -->|"yes"| busy["409, try again shortly"]
        lock -->|"no"| place["Fit the stop into a day"] --> save
        save --> rev{"Is the revision still<br/>the one we read?"}
        rev -->|"no"| conflict["409 trip_conflict"]
        rev -->|"yes"| done["Save with revision + 1<br/>and update active_trip"]
    end

    result -.->|"model picks options"| upd

    classDef core fill:#1d2bd8,stroke:#1d2bd8,color:#ffffff
    classDef bad fill:#fbe3dc,stroke:#b5391a,color:#14110f
    class save core
    class refuse,error,conflict,busy bad
```

## 6. Where the data lives

These are the Cosmos DB containers. Each one is partitioned by `/user_id`, and shared data uses a fixed value there instead of a real user. The complete trip is stored once, in `trips`. `users/active_trip` is only a pointer to it.

```mermaid
flowchart TB
    subgraph personal["Your data"]
        direction TB
        users["<b>users</b><br/>active_trip: id, revision<br/>preferences<br/>chat_(trip id): transcript<br/>chat_operations: retries<br/>external_operations: emails<br/>usage_(month)"]
        trips["<b>trips</b><br/>one full document per trip:<br/>dates, party, flights, hotels,<br/>activities, day_wise_itinerary,<br/>decisions, booking_intent"]
        docs["<b>documents</b><br/>passport and visa fields,<br/>never the file itself"]
        feedback["<b>trip_feedback</b>"]
    end

    subgraph common["Shared data"]
        direction TB
        places["<b>places_cache</b><br/>Google place details"]
        toolc["<b>tool_cache</b><br/>search results, with expiry"]
        shares["<b>shared_trips</b><br/>share links"]
        demo["<b>public_demo_runs</b>"]
    end

    subgraph running["Running the service"]
        direction TB
        costs["<b>trip_costs</b><br/>spend ceilings, cost per trip"]
        usage["<b>provider_usage</b><br/>90 days"]
        flight["<b>flight_recorder</b><br/>180 days, off unless enabled"]
        audit["<b>audit_events</b>, <b>product_events</b><br/>90 days"]
        alerts["<b>alert_events</b>"]
    end

    users -->|"active_trip points to"| trips
    users -->|"chat_(trip id) belongs to"| trips
    feedback -->|"about"| trips
    shares -->|"snapshot of"| trips
    trips -.->|"place names looked up in"| places
    costs -.->|"cost of"| trips
    usage ---|"written from the<br/>same usage batch"| costs

    classDef core fill:#1d2bd8,stroke:#1d2bd8,color:#ffffff
    class trips core
```

## Read the code in this order

1. [`frontend/src/hooks/useChatStream.ts`](../../frontend/src/hooks/useChatStream.ts): how the browser sends a message and reads the stream.
2. [`src/tripplanner/api.py`](../../src/tripplanner/api.py), function `chat_stream`: the server side of the same stream.
3. [`src/tripplanner/chat_turn.py`](../../src/tripplanner/chat_turn.py): what happens before and after the agent runs.
4. [`src/tripplanner/graph.py`](../../src/tripplanner/graph.py), function `trip_agent`: one round of the agent.
5. [`src/tripplanner/graph_policy.py`](../../src/tripplanner/graph_policy.py), function `resolve_completion_policy`: the rules that force or stop a step.
6. [`src/tripplanner/tools/trip_planner.py`](../../src/tripplanner/tools/trip_planner.py), function `update_trip_plan`: checks before a trip is saved.
7. [`src/tripplanner/trip_repository.py`](../../src/tripplanner/trip_repository.py): revisions and conflicts.
8. [`src/tripplanner/web/trip_view.py`](../../src/tripplanner/web/trip_view.py): how a saved trip becomes the panes.
