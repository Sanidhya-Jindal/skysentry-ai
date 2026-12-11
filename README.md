<div align="center">

<img src="docs/hero.jpg" alt="A security drone with its spotlight on, hovering over a container yard at dusk" width="100%">

# SkySentry AI

### A drone security analyst that verifies before it alarms, remembers what it saw, and learns from the operator

A docked drone patrols a logistics yard every 30 minutes. SkySentry AI reads every frame and its telemetry, tracks who and what it saw across the whole night, raises alerts with a recommended action, takes a closer second look before disturbing anyone, asks the operator before it speaks through the drone or calls anyone, and gets better each morning from the operator's verdicts.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white)
![SQLite FTS5](https://img.shields.io/badge/SQLite-FTS5%20index-003B57?logo=sqlite&logoColor=white)
![Gemini](https://img.shields.io/badge/Gemini-optional-8E75B2?logo=googlegemini&logoColor=white)
![Tests](https://img.shields.io/badge/tests-29%20passing-2EA44F)
![License](https://img.shields.io/badge/license-MIT-blue)

**[Live demo](https://skysentry-twb8.onrender.com)** · [Results](#results) · [Architecture](#architecture) · [Experiments](#experiments) · [Run it](#quick-start) · [API](#api-reference)

<img src="docs/screenshots/live.jpg" alt="SkySentry AI live console: a fence intrusion waiting for operator approval, the drone feed with detections, and the night timeline" width="100%">

</div>

---

## At a glance

|  | Day 1 | Day 2 | Day 3 (held out) |
|---|:---:|:---:|:---:|
| Answer-key events caught | **3 / 3** | **6 / 6** | **7 / 7** |
| False alarms | 5 | **0** | **0** |
| Mean minutes from event start to alert | 10.5 | 16.8 | 15.8 |
| Frames read (patrol + second looks) | 539 | 509 | 526 |

- **The answer key came first.** Each day's expected alerts and "must not alert" cases were written before the agent. Day 3 was held out: it uses deliberately messy wording ("blurry heat blob", "pick-up", "night cam (IR)"), and it was run once with the agent frozen. That run is saved in `data/heldout_day3_cold.json`.
- **Every component earns its place.** Ablations over the same 3 days ([E1](#e1--what-each-part-adds)) show this. Without memory the agent misses 3 events and raises 31 false alarms. Without second looks it misses 1 event, raises 9 false alarms and alerts slower. Without operator feedback the false alarms stay at 5, 4 and 3 instead of falling to 0.
- **Alert timing was tuned on data rather than chosen by feel.** On 12 synthetic nights (632 visitors, 142 real loiterers) a 5-minute second look catches **80%** of loiterers at **0.75** false alarms a night. Without second looks the choice is **40%** caught, or **3.3** false alarms a night ([E2](#e2--when-to-alert)).
- **It is cheap enough to run around the clock.** The Watcher, rules and memory run at about **0.3 ms per frame** on one CPU core with no model. A vision model on patrol keyframes would cost about **$3 a month** per drone ([E3](#e3--speed-and-cost)).

---

## Table of contents

1. [The problem](#the-problem)
2. [Feature spec](#feature-spec)
3. [What makes it different](#what-makes-it-different)
4. [Results](#results)
5. [Architecture](#architecture)
6. [How one frame is handled](#how-one-frame-is-handled)
7. [Memory and context across the whole night](#memory-and-context-across-the-whole-night)
8. [The rule engine and incidents](#the-rule-engine-and-incidents)
9. [The frame index](#the-frame-index)
10. [The question-answering agent](#the-question-answering-agent)
11. [Evaluation methodology](#evaluation-methodology)
12. [Experiments](#experiments)
13. [Scaling to a fleet](#scaling-to-a-fleet)
14. [The dashboard](#the-dashboard)
15. [Quick start](#quick-start)
16. [Configuration](#configuration)
17. [API reference](#api-reference)
18. [Deploy](#deploy)
19. [Tests](#tests)
20. [Project structure](#project-structure)
21. [Design decisions and trade-offs](#design-decisions-and-trade-offs)
22. [What is real and what is simulated](#what-is-real-and-what-is-simulated)
23. [Limitations and next steps](#limitations-and-next-steps)
24. [Credits and license](#credits-and-license)

---

## The problem

A drone sits in a dock and watches a fixed property every day. The agent receives the drone's **telemetry** (position, altitude, battery, wind) and a description of each **video frame**. It has to:

- make sense of both as they arrive,
- recognise objects and activity and keep them for later ("a blue Ford F150 entered twice today"),
- raise an alert straight away when something needs attention ("person loitering near the main gate at midnight"),
- index every frame so it can be queried by time, object or place,
- answer follow-up questions about what it saw.

The site is **Kestrel Logistics Yard**: a fictional yard laid over the real outline of a warehouse park in Chakan, Pune (taken from OpenStreetMap). It has 11 patrol waypoints: a main gate, staff parking, an office, a loading bay, the warehouse door, a container yard, a diesel tank, and four fence lines.

## Feature spec

**Value to the property owner.** A guard can't watch every camera all night, and a fixed camera can't move closer when it is unsure. SkySentry AI turns the docked drone into a night analyst. It patrols on schedule, flies back for a closer look before waking anyone, ties a person's 23:00 loitering to the same person's 01:34 fence climb, and leaves a one-sentence morning summary with the evidence frames attached. The owner pays for fewer guard call-outs and fewer missed break-ins, and their corrections ("that's our night guard", "that truck delivers at 22:00") are learned instead of repeated.

**Key requirements**

| # | Requirement | How it is met |
|---|---|---|
| R1 | **Alert on real threats within minutes, with a recommended action.** | 17 rules in [`scenarios/rules.yaml`](scenarios/rules.yaml), each with a severity and a recommendation. Hits fold into incidents that escalate. Mean time to alert is 14.4 min on a 30-minute patrol cycle. |
| R2 | **Don't cry wolf.** The guard must trust an alert. | Second looks at 18 m with the spotlight before alerting on unclear shapes or short stays. Coverage-aware dwell time. Operator feedback that can quiet known people and schedules but **can never silence a critical rule**. |
| R3 | **Keep context across the whole night, and make it searchable.** | Entity memory (people, vehicles, animals, objects) with visits and dwell, change detection per waypoint, and a SQLite + FTS5 index of every frame and detection, queryable by time, object, place or free text. |

<details>
<summary><b>Assignment brief → where each part lives</b></summary>

| Asked for | Where |
|---|---|
| Process simulated telemetry and video frames | `skysentry/world.py` simulates; telemetry is written **and parsed back** in DJI SRT format (`skysentry/telemetry.py`), so the agent reads it like a real feed |
| Identify objects and events, log them with context | Watcher `skysentry/perception.py` → memory `skysentry/memory.py` → logs such as *"Blue Ford F150 spotted at loading bay (visit 2 today), 13:32."* |
| Security and safety alerts from defined rules | `scenarios/rules.yaml` + `skysentry/rules.py`, with the drone's own safety covered (battery R15, wind R16) |
| Frame-by-frame index, queryable by time or object | `skysentry/index.py` (SQLite + FTS5) · `GET /api/search?object=truck` |
| Feature spec, architecture, prototype | this README · the code |
| Tests ("truck logged correctly", "alert raised at midnight") | `tests/test_agent.py`: those two tests by name, plus 25 more |
| Dashboard | `web/`: Live, Incidents, Search, Reports, Under the hood |
| One-sentence video summary | `one_sentence_summary()` in `skysentry/agent.py` (Gemini, or a template offline) |
| Follow-up questions | `POST /api/ask`: tool-using agent over the index that cites frame ids |

</details>

## What makes it different

1. **It verifies before it alarms.** A fixed camera has to decide from one frame. A drone can go back and look again. When the Analyst isn't sure, for an unclear warm shape at the fence or a person who might just be passing, the Dispatcher schedules a second look at 18 m with the spotlight on. That turns "blurry heat blob" into "stray dog" or "person crouching at the fence". This single behaviour is worth 4 false alarms and 1 missed event over three days.
2. **It remembers people across the night.** Entities are matched across frames by clothing, vehicle make, model, colour and plate. A visit ends only when the drone looks at that spot again and the entity is gone, so a skipped patrol never splits one stay into two. That is how a 01:34 alert can say *"Same person as incident I1-05 (loitering at main gate, 00:00)"*.
3. **It acts in three roles with different permissions.** The **Watcher** reads frames, the **Analyst** decides, and the **Dispatcher** is the only role that can move the drone or speak to people. It **asks the operator first** before a speaker warning or a call to the police or fire brigade. Every hand-off is written to a trace you can read in the dashboard.
4. **It learns, with a safety floor.** Each morning the operator marks incidents *confirmed* or *false alarm*. A false alarm can teach "anyone in a hi-vis vest is the night guard" or "the white Tata Prima delivers 22:00–23:30". Those lessons can only quiet **suppressible** rules. A "known" guard climbing the fence is still CRITICAL, and the delivery truck turning up at 00:02, outside its learned window, still alerts. Both cases are tested.
5. **Rules decide; models describe.** Alerts come from readable YAML rules, so every alert can be explained, tested and changed without retraining. Language models do what they are good at: reading messy frame text and answering questions. Everything runs **fully offline** with no API key, and Gemini improves it when a key is present.

---

## Results

Scored against answer keys written before the agent was built (see [methodology](#evaluation-methodology)).

| Day | Date | Style | What happens | Caught | False alarms | Precision | Recall |
|---|---|---|---|:---:|:---:|:---:|:---:|
| 1 | 8 Dec 2026 | clean wording | F150 visits twice · hooded person loiters at the gate at midnight, then climbs the north fence with a ladder · night guard and a night delivery the agent hasn't learned yet | 3/3 | 5 | 0.29 | 1.00 |
| 2 | 9 Dec 2026 | clean wording | 13 m/s wind aborts patrols · smoke at the diesel tank · gate left open after closing · unknown SUV drives in through it · container forced open at 02:00 | 6/6 | **0** | 1.00 | 1.00 |
| 3 | 10 Dec 2026 | **messy wording, held out** | delivery truck outside its learned window · motorcycle slips in behind it · rider walks between containers · fence cut with bolt cutters · battery cell fault at 03:10 · person pacing at the gate at dawn | 7/7 | **0** | 1.00 | 1.00 |

> **"Caught" counts answer-key events**, not incidents. Day 1's three events are one INFO notice (the F150's second visit) and two real incidents. **All five day-1 false alarms come from things the agent had not been told about yet:** the night guard (4 incidents) and a scheduled delivery (1). The operator marks them the next morning, the agent learns two lessons, and days 2 and 3 have none.

**Sample output**

```text
LOG    Blue Ford F150 spotted at loading bay, 09:32.
LOG    Blue Ford F150 spotted at loading bay (visit 2 today), 13:32.
INFO   13:32  Blue Ford F150 entered twice today (latest at loading bay, 13:32).
INFO   00:00  Person in dark hoodie seen at main gate, 00:00. Watching.
                → second look at 00:05, 18 m, spotlight on ("does the person stay?")
WARN   00:05  Person in dark hoodie loitering at main gate, 00:05.
                → operator approves the speaker warning; drone plays it
CRIT   01:34  Person in dark hoodie climbing the fence at north fence, 01:34.
              Same person as incident I1-05 (loitering at main gate, 00:00).
                → Recommended: Call the police and send the guard. Keep the drone overhead
                  with the spotlight on and keep recording.
                → operator approves the call; drone hovers, re-checks at 01:37

SUMMARY Day 1: 2 real incidents — intrusion at the north fence (01:34), loitering at the
        main gate (00:05); Blue Ford F150 entered twice today; 5 false alarms.
```

---

## Architecture

### System overview

```mermaid
flowchart LR
    subgraph EDGE["Dock computer (per site)"]
        direction TB
        DR["Drone<br/>camera + DJI SRT telemetry"]
        W["Watcher<br/>frame text → typed detections"]
        A["Analyst<br/>memory · change tracking · rules → incidents"]
        D["Dispatcher<br/>second looks · hover · return to dock<br/>asks before speaker / calls"]
        DR -- "frame + SRT block" --> W
        W -- "detections" --> A
        A -- "alerts + requests" --> D
        D -- "commands" --> DR
    end

    subgraph STORE["Storage"]
        IX[("SQLite + FTS5<br/>frames · detections · entities<br/>alerts · incidents · changes · logs")]
        SM[("Site memory<br/>known people · schedules · zone notes")]
        RU[["rules.yaml<br/>17 rules"]]
    end

    subgraph OPS["Operator side"]
        OP(["Operator"])
        API["FastAPI<br/>/api/*"]
        UI["Dashboard<br/>Live · Incidents · Search · Reports"]
        QA["Ask agent<br/>tools over the index"]
    end

    A --> IX
    A <--> SM
    RU --> A
    D -- "approval requests" --> OP
    OP -- "approve · morning verdicts" --> SM
    IX --> API --> UI
    API --> QA --> IX
    LLM{{"Gemini (optional)<br/>frame parsing · Q&A · summaries"}} -.-> W
    LLM -.-> QA
```

### The three agent roles

| Role | Input | Output | Allowed to | Not allowed to |
|---|---|---|---|---|
| **Watcher** (`perception.py`, or `llm.parse_frame_llm`) | Frame description + parsed telemetry | Typed `Detection`s: kind, label, attributes (colour, make, model, plate, garment), action, carried object, fixture state | Read | Remember, decide or act |
| **Analyst** (`pipeline._analyze`, `memory.py`, `changes.py`, `rules.py`) | Detections, entity memory, site memory, rules | Logs, change events, incidents and alerts with recommendations, requests for a second look | Decide what something means | Move the drone, talk to people |
| **Dispatcher** (`pipeline._dispatch`, `_recheck`) | Alerts and requests | Drone commands, approval requests, actions on incidents | Schedule second looks (max 3 per zone per half hour), hover, return to dock, notify the guard | Play a speaker warning or call anyone **without operator approval** |

The split follows cost and risk. Reading is cheap and safe, so the Watcher runs on every frame. Deciding needs the whole night's context, so it lives in one place. Acting affects people and batteries, so it is narrow, rate-limited and asks first.

### Data flow and storage

```mermaid
flowchart TB
    subgraph IN["Inputs"]
        F["Frame description<br/>'IR night view: north fence. person in dark hoodie climbing over the fence, carrying a ladder'"]
        T["DJI SRT block<br/>[latitude: 18.73...] [rel_alt: 40.000] [battery: 88] [wind: 3.0]"]
    end
    T --> P["parse_srt_block → lat/lon/alt"] --> Z["nearest_zone(lat, lon)<br/>the place comes from GPS, not the text"]
    F --> W["Watcher"]
    Z --> W
    W --> M["Entity memory<br/>match · visit · dwell"]
    W --> C["ChangeTracker<br/>vs. last look at this waypoint"]
    M --> R["Rule engine"]
    C --> R
    R --> I["IncidentManager<br/>fold · escalate · cross-reference"]
    I --> DSP["Dispatcher"]
    M & C & I --> DB[("index.db")]
    DB --> Q["Queries: time · object · place · text"]
```

### Database schema

```mermaid
erDiagram
    FRAMES ||--o{ DETECTIONS : contains
    FRAMES ||--|| FRAMES_FTS : "full-text"
    ENTITIES ||--o{ DETECTIONS : "seen as"
    INCIDENTS ||--|{ ALERTS : "raised"
    ENTITIES ||--o{ INCIDENTS : "involved in"
    FRAMES ||--o{ CHANGES : "evidence"
    FRAMES ||--o{ LOGS : "evidence"

    FRAMES {
        text id PK "D1-0412"
        int day
        int t "seconds since midnight; after-midnight > 86400"
        text zone "from GPS"
        text mode "patrol | recheck"
        text text "what the camera saw"
        real lat
        real lon
        real alt
        int battery
        real wind
        int night
        int spotlight
        text srt "raw telemetry block"
    }
    DETECTIONS {
        text frame_id FK
        text kind "person | vehicle | animal | hazard | object | fixture | unclear"
        text label
        text entity_id FK
        text attrs "json"
        text action
        text carrying
        text state
    }
    ENTITIES {
        text id PK "D1-P011"
        text kind
        text name "Person in dark hoodie"
        text visits "json [[start, end], ...]"
        int known
        text role
        text incidents "json"
    }
    INCIDENTS {
        text id PK "I1-06"
        text kind
        text zone
        text severity
        text alerts "json"
        text evidence "json frame ids"
        text verdict "confirmed | false_alarm"
        text actions "json"
    }
    ALERTS {
        text id PK "A1-008"
        text severity
        text rule "R01"
        text message
        text recommendation
        text evidence "json"
        int escalated
    }
    CHANGES {
        text zone
        text change "appeared | gone | state"
        text text
    }
    LOGS {
        text entity_id
        text text "Blue Ford F150 spotted at loading bay (visit 2 today), 13:32."
    }
```

The schema has 7 tables plus an FTS5 virtual table, with indexes on `detections(label)`, `detections(day, t)`, `frames(day, t)` and `frames(zone)`. After the 3-day build it holds **1,574 frames, 736 detections, 39 entities, 26 alerts, 22 incidents, 39 change events and 54 log lines** in one 1.3 MB file. It has no server and fits on a dock computer.

### Deployment

```mermaid
flowchart LR
    B["Browser"] -->|HTTPS| V["Vercel Python function<br/>app.py → FastAPI"]
    V -->|"precomputed"| R["data/results.json<br/>data/experiments.json"]
    V -->|"read-only copy in /tmp"| X[("data/index.db")]
    V -->|"/static"| S["web/ · media · site photos"]
    V -.->|"optional"| G["Gemini API"]
```

The build runs offline (`scripts/build.py`). The deployed site serves stored results, and only **Ask**, **Try your own frame** and the drone commands (**Look again**, **Hold**, **Return to dock**) compute live, so a model quota or network failure can never break the demo. Serverless disks are read-only, so the API copies the index to `/tmp` at start-up. Live endpoints are rate-limited per IP.

---

## How one frame is handled

```mermaid
sequenceDiagram
    autonumber
    participant Dr as Drone
    participant W as Watcher
    participant An as Analyst
    participant Di as Dispatcher
    participant Op as Operator

    Dr->>W: D1-0400 · 00:00:30 · main gate · patrol · 40 m · "person in dark hoodie standing outside the gate, looking in"
    W->>An: person (dark hoodie) [lingering] · main gate closed
    An->>An: memory: new entity D1-P011, dwell 0 min
    An->>Op: INFO (rule R09): Person in dark hoodie seen at main gate, 00:00. Watching.
    An->>Di: Check again to see if they stay.
    Di->>Dr: Second look at main gate at 00:05:30, 18 m, spotlight on
    Note over Dr,Di: the patrol continues round the other 10 waypoints
    Dr->>W: D1-0410 · 00:05:30 · recheck · 18 m · "spotlight on ... standing outside the gate"
    W->>An: same person
    An->>An: memory: matched D1-P011, dwell 5 min, meets the loiter threshold
    An->>Op: WARNING (rule R07, same incident I1-05, escalated): loitering at main gate, 00:05
    Di->>Op: Play speaker warning at main gate? Draft: "Attention. This is a private site..."
    Op-->>Di: Approved.
    Di->>Dr: Speaker: "...Please leave the main gate area now."
    Di->>Dr: Second look at 00:10:30: did they leave after the warning?
    Dr->>W: D1-0412 · 00:11:00 · recheck · "main gate closed." (nobody there)
    An->>An: memory: D1-P011 gone, visit closed at 00:05
    Note over An: 01:34, north fence: D1-P011 is seen again climbing with a ladder, so a CRITICAL alert says "Same person as incident I1-05"
```

The same `_analyze()` function handles patrol frames, second looks, replayed frames and frames typed into the dashboard. One code path means one set of behaviour to test.

### The simulated world reacts to the agent

`skysentry/world.py` is not a fixed script. A speaker warning makes people with `on_warning: leave` actually leave. A low, lit second look turns an unclear shape into a clear description. Wind above 12 m/s and battery faults change what the drone can do. The agent never reads the hidden `truth_actors` field on a frame, which is only used for scoring and by the simulated operator. This is what makes the ablations meaningful: turning off second looks changes **what the agent gets to see**, not just how it scores.

### Telemetry in a real format

Telemetry is written as **DJI-style SRT subtitles** (the format DJI drones record alongside video) and immediately **parsed back**. The zone is then taken from GPS by nearest waypoint, so the agent works on the same kind of feed a real drone produces:

```text
1
00:00:00,033 --> 00:00:00,066
<font size="28">FrameCnt: 1, DiffTime: 33ms
2026-12-08 06:00:30.000
[iso: 3200] [shutter: 1/60.0] [fnum: 2.8] [ev: 0] [focal_len: 24.00] [latitude: 18.736419] [longitude: 73.796780] [rel_alt: 40.000 abs_alt: 660.000] [battery: 98] [wind: 3.0] </font>
```

Full files: `data/day1.SRT` to `data/day3.SRT`, also served at `/api/telemetry/{day}.srt`.

---

## Memory and context across the whole night

The brief weights *"keeps and uses context across the whole video"* at 25%. That context lives at three levels:

| Level | Lives in | Holds | Example of it changing a decision |
|---|---|---|---|
| **Entity memory** (one night) | `memory.Memory` | Every person, vehicle, animal, hazard and object: attributes, sightings, visits, dwell time | The 01:34 fence climber is matched to the 00:00 gate loiterer, and the alert says so |
| **Scene memory** (one night) | `changes.ChangeTracker` | The last snapshot at each waypoint: fixtures (gate, container doors), objects, parked vehicles | *"Ladder appeared at north fence (not there at 01:04)"* · *"Main gate changed from closed to open"* |
| **Site memory** (across nights) | `memory.SiteMemory` | Known people and vehicles, delivery schedules, zone notes, a log of what was learned and when | Day 2: the guard in the hi-vis vest no longer triggers alerts; day 3: the delivery truck at 00:02, outside its 22:00–23:30 window, **still** does |

**Matching.** Vehicles match on plate when both are visible, otherwise on label plus colour, make and model, where an unknown field never blocks a match. People match on garment and colour, or on fuzzy clothing text (`SequenceMatcher > 0.8`), so *"black hooded top"* on day 3 still matches the canonical *hoodie*. Groups only match groups.

**Coverage-aware visits.** A visit ends only when the drone **looks at the entity's last zone again and it is gone**. If a patrol is skipped for wind or battery, nobody "leaves" and "comes back", so a parked car is never counted twice. A test covers exactly this case.

**What the operator teaches, and what it can't.** Each lesson is stored once with the day it was learned (the guard trips four rules on night 1, but memory holds one "known person" entry). Lessons can only affect rules marked `suppressible: true`. Intrusion, theft, fire, spills, open gates and doors, and drone safety are all `suppressible: false`.

---

## The rule engine and incidents

Rules are data, not code. Each one says what it applies to, when it fires, how serious it is, whether operator feedback may quiet it, and what to recommend:

```yaml
- id: R07
  name: Loitering at the gate or fence after hours
  kind: loitering
  group: subject                 # repeated hits on the same person fold into one incident
  when: {kind: person, after_hours: true, known: false, zone_kind_in: [entry, perimeter],
         action_in: [lingering, crouching, moving, checking], dwell_min_gte: LOITER_MIN}
  severity: WARNING
  suppressible: true             # operator feedback (known people) may quiet it
  message: "{who} loitering at {zone_name}, {time}."
  recommend: "Play a warning through the drone speaker. If the person stays or returns, send the guard."
```

Conditions support `_in`, `_not_in`, `_gte`, `_gt`, `_lt` and `_has` suffixes over the context the Analyst builds: kind, label, zone kind, after hours, night, action, carried object, dwell time, known, scheduled, new visit, visits today, fixture state, wind and battery. When several rules match, the most severe wins.

<details>
<summary><b>All 17 rules</b></summary>

| ID | Rule | Severity | Feedback can quiet it | Recommendation (short) |
|---|---|---|:---:|---|
| R01 | Fence climbed or cut | CRITICAL | no | Police + guard; drone overhead, spotlight, recording |
| R02 | Intrusion tool at the perimeter (ladder, bolt cutters, crowbar) | CRITICAL | no | Police + guard; spotlight |
| R03 | Container being opened after hours | CRITICAL | no | Police, speaker warning, follow any vehicle that leaves |
| R04 | Break-in evidence left at the perimeter | WARNING | no | Guard secures the fence and checks inside |
| R05 | Smoke or fire | EMERGENCY | no | Fire brigade, clear the site, drone stays upwind |
| R06 | Spill or leak | CRITICAL | no | Maintenance isolates the leak; no ignition sources |
| R07 | Loitering at gate or fence after hours (dwell ≥ 5 min) | WARNING | yes | Speaker warning; guard if they stay or return |
| R08 | Unknown person inside the yard after hours | WARNING | yes | Night guard checks, or speaker warning |
| R09 | Person seen at gate or fence after hours | INFO | yes | Second look in a few minutes |
| R10 | Unknown vehicle after hours (and not scheduled) | WARNING | yes | Was a delivery expected? If not, guard + plate |
| R11 | Vehicle came back again today | INFO | yes | Ask the owner if repeat visits are expected |
| R12 | Main gate open after closing | WARNING | no | Guard closes it, checks what came in |
| R13 | Container door open after hours | WARNING | no | Guard checks the container and its seal |
| R14 | Unidentified movement at the perimeter (night) | WARNING | no | **Closer look with the spotlight first** |
| R15 | Drone battery low (< 25%) | WARNING | no | Return to dock; guard covers the perimeter |
| R16 | Wind too strong to fly (> 12 m/s) | WARNING | no | Hold in dock; guard covers the perimeter |
| R17 | Attempted entry (tampering with the gate) | CRITICAL | no | Speaker warning, guard, police if they stay |

R17 was added **after** the held-out run, when testing typed frames exposed the gap. No scenario day contains tampering, so the held-out score is unaffected, and the rule file says so.

</details>

### Incidents, not alert storms

```mermaid
stateDiagram-v2
    [*] --> Open: first rule hit on a key
    Open --> Open: same key, same or lower severity (evidence added, no new alert)
    Open --> Escalated: same key, higher severity (new alert, escalated)
    Escalated --> Escalated: more evidence
    Open --> Closed: 90 min with no hits (the next hit starts a new incident)
    Escalated --> Closed: 90 min with no hits
    Closed --> Reviewed: operator verdict next morning
    Reviewed --> [*]: confirmed, or false alarm (may teach site memory)
```

Every rule hit is folded into an **incident** keyed by subject (this person, this vehicle) or by zone. A person who is *seen*, then *loiters*, produces one incident that escalates from INFO to WARNING, rather than ten alerts. Climbing, intrusion tools and a ladder left behind at the same fence count as one "breach" story. When an entity already has an earlier incident, the new alert cross-references it.

---

## The frame index

Every frame, detection, entity, alert, incident, change and log line goes into SQLite, with an FTS5 table over frame text plus detection labels.

| Query | Function | Example |
|---|---|---|
| **By time** | `frames_by_time(day, start, end, zone)` | Everything at the main gate between 23:30 and 00:30 |
| **By object** | `events_by_object(obj, day, start, end)` | *"Show all truck events"* also returns pickups, lorries and container trucks via `OBJECT_GROUPS` |
| **By place** | `frames_near(site, lat, lon, radius_m)` | Frames within 30 m of a GPS point |
| **By text** | `search_text(text, day)` | *"ladder"*, *"hoodie gate"* (FTS5, ranked) |
| **Entities, alerts, changes** | `entities()`, `alerts(min_severity)`, `changes(zone)` | All WARNING-and-above alerts on day 2 |

```bash
curl "http://localhost:8000/api/search?object=truck&day=1"            # truck events
curl "http://localhost:8000/api/search?zone=main_gate&start=23:30&end=00:30"
curl "http://localhost:8000/api/search?text=ladder"
```

Times are seconds since midnight of the watch day, and a watch day runs 06:00 to 06:00. So 00:30 is stored as 87,000 and sorts after 23:30, and a night is never split at midnight.

---

## The question-answering agent

`POST /api/ask` answers follow-up questions **only from tools over the index** and **cites frame ids**, so every answer can be checked.

| Tool | Purpose |
|---|---|
| `search_frames(text, day)` | Free-text search over frame descriptions |
| `object_events(obj, day, start, end)` | All sightings of an object type |
| `frames_at_place(zone, day, start, end)` | Frames at a waypoint |
| `list_alerts(day, min_severity)` | Alerts with recommendations and evidence |
| `entity_history(name, day)` | Everything remembered about a person or vehicle |
| `site_changes(day, zone)` | What changed since the last look |
| `what_was_seen(day)` | Counts of every kind of object |

**With a Gemini key**, the model chooses the tools (automatic function calling, up to 6 calls). **Without one**, an offline router reads the wording and picks the tool. It handles greetings and "who are you", a night summary, false alarms, what the agent learned, drone status, "what should I do now", fire, changes, alerts, a named vehicle or person, an object, a place and a time window ("after midnight", "between 23:30 and 00:30"). The page adds context in brackets, such as the night, the moment of the replay or the incident being viewed, so "why was this raised?" on an incident page explains that incident. Every answer says which path produced it. Real offline answers:

```text
Q: what should I do now        (asked on Live at 01:36, night 1)
A: Right now the most serious open alert is 01:34 critical: Person in dark hoodie climbing the fence at
   north fence, 01:34. Same person as incident I1-05 (loitering at main gate, 00:00). [D1-0442]
   Do this: Call the police and send the guard. Keep the drone overhead with the spotlight on and keep recording.

Q: why was this raised?        (asked on incident I1-06)
A: I1-06, north fence, from 01:34:
   • 01:34 critical (rule R01, fence climbed or cut): Person in dark hoodie climbing the fence ... [D1-0442]
   • 01:34 police and night guard called, approved by the operator at 01:34
   • 01:34 drone held overhead with the spotlight, done automatically
   My recommendation: Call the police and send the guard. ...
   Morning verdict: real.

Q: Did the blue Ford F150 come more than once?
A: • Night 1: Blue Ford F150, 2 visits (09:32, 13:32-14:02)
   • Night 2: Blue Ford F150, 1 visit (09:32-10:02)
   • Night 3: Blue Ford F150, 2 visits (09:02-09:32, 15:32)
```

The agent also writes the **one-sentence summary** of each night, short **spoken briefings** for the guard (read aloud in the browser), and **patrol advice** drawn from where and when confirmed incidents happened. One example: *"Add an extra pass over the north fence between 01:00 and 03:00 (intrusion; day 1)"*. It also always recommends randomising patrol start times, so the schedule can't be learned from outside the fence.

### Try your own frame

`POST /api/try` replays every stored frame of that night up to the time you give, which rebuilds memory, known people and learned schedules. It then runs your frame through the same code. Type *"person in dark hoodie trying the gate lock"* at 02:14 on night 1, and it raises a CRITICAL attempted-entry alert that **links back to the 01:34 fence climb by the same person**.

<img src="docs/screenshots/try.jpg" alt="Try your own frame: a typed frame raises a critical alert linked to an earlier incident" width="100%">

### Operator commands are real

On the Live page, **Look again**, **Hold** and **Return to dock** call `POST /api/command`. The server replays the night up to that exact second (memory, and the speaker warnings already played, so people who were warned off are gone), then the drone flies the look at 18 m with the spotlight. The simulated world says what the camera sees, and the frame goes through the same Watcher, Analyst and Dispatcher code. Hold over the main gate at 00:06 on night 1: the first frame still shows the man in the dark hoodie, the next two show an empty gate, because the warning at 00:05 made him leave. **Approve** records your decision on the incident and the agent confirms what it is doing.

---

## Evaluation methodology

- **Answer keys before code.** Each `scenarios/dayN.yaml` contains a `truth` block: the expected alerts, each with allowed kinds, zones, a minimum severity and a time window, plus `must_not` cases (the night guard, a scheduled delivery, stray dogs).
- **Scoring** (`skysentry/evaluate.py`). An expected event is *caught* if an alert of an allowed kind and zone, at or above the expected severity, fires inside its window. A *false alarm* is an incident at WARNING or above that matches nothing in the key. Extra incidents matching an already-caught event count as duplicates, not as false alarms. Mean time to alert is measured from the start of the event's window.
- **Held-out day.** Day 3 rewrites the frame vocabulary (`MESSY` in `world.py`: *"reflective jacket"*, *"pick-up"*, *"F-150"*, *"blurry heat blob"*, *"night cam (IR)"*, *"kneeling"*, *"cutters"*). It was run once with the agent frozen. That run is kept unedited in `data/heldout_day3_cold.json`, and today's build reproduces it exactly: 7/7, 0 false alarms, 15.8 min.
- **Simulated operator.** Each morning it marks every WARNING-and-above incident *confirmed* or *false alarm*, using the answer key. A false alarm caused by a scripted actor with a `feedback` field (the guard, the delivery truck) teaches site memory.
- **Reproducible.** Every random choice is seeded. `python scripts/build.py` regenerates `data/results.json` byte for byte.

---

## Experiments

`python scripts/experiments.py` (~30 s) writes `data/experiments.json` and `data/experiments.txt`.

### E1 — What each part adds

Same 3 days, same answer key, one component removed at a time.

| Variant | Caught (of 16) | False alarms (day 1 · 2 · 3) | Avg min to alert |
|---|:---:|:---:|:---:|
| **Full agent** | **16** | **5** (5 · 0 · 0) | 14.4 |
| No second looks | 15 | 9 (4 · 1 · 4) | 18.1 |
| No memory (each frame judged alone) | 13 | 31 (5 · 20 · 6) | 12.3 |
| No operator feedback | 16 | 12 (5 · 4 · 3) | 14.4 |

**What this shows.** Memory matters most: judged frame by frame, every parked car and every guard sighting looks new, and dwell time can't be measured. Second looks trade a few minutes for accuracy, and they are also what catches the unclear shape that turns out to be a person. Feedback is what takes the false alarms from 5 to 0. "No memory" is faster only because it alerts on first sight, wrongly or not.

### E2 — When to alert

12 synthetic nights of random visitors at the gate and fences (632 visitors: passers-by who stay 1–4 min, people waiting 5–12 min, and 142 real loiterers who stay 20–60 min). Each row is one setting.

| Second look | Loiter threshold | False alarms / night | Loiterers caught | Median min to alert |
|---|:---:|:---:|:---:|:---:|
| off | alert on first sight | 3.33 | 126 / 142 (89%) | 14.5 |
| off | ≥ 5 min | 0 | 57 / 142 (40%) | 38.5 |
| after 5 min | ≥ 3 min | 0.75 | 114 / 142 (80%) | 19.5 |
| **after 5 min** | **≥ 5 min (shipped)** | **0.75** | **114 / 142 (80%)** | **19.5** |
| after 8 min | ≥ 8 min | 0.17 | 110 / 142 (77%) | 22.0 |
| after 10 min | ≥ 10 min | 0.08 | 105 / 142 (74%) | 23.5 |
| after 15 min | ≥ 15 min | 0 | 91 / 142 (64%) | 27.0 |

Without second looks, dwell can only be measured across 30-minute patrols. You either alert on first sight (89% caught, 3.3 false alarms a night) or wait for the next patrol (no false alarms, 40% caught, 38 min late). A second look 5 minutes later breaks that trade-off for about 22 extra looks a night (+4%, 550 instead of 528). The setting can be moved along the curve per site: 8 minutes gives 0.17 false alarms a night for 3 fewer points of recall. [Full table](data/experiments.txt).

### E3 — Speed and cost

| | |
|---|---|
| Watcher + memory + rules + incidents, no model | **~0.3–0.4 ms per frame**, ~2,600–3,000 frames/s on one core (1,574 frames in ~0.5–0.6 s) |
| Patrol looks per drone-hour | 22 |
| Vision-model cost per frame (Gemini 3.1 Flash-Lite at $0.25 / $1.50 per 1M input / output tokens; ~410 tokens in, ~60 out) | $0.00019 |

| Mode | Frames / hour | $ / hour | $ / month, 24×7 |
|---|:---:|:---:|:---:|
| **Patrol keyframes only (this prototype)** | 22 | 0.0042 | **3.04** |
| Video at 1 fps, only frames that changed (~15%) | 540 | 0.104 | 74.84 |
| Video at 1 fps, every frame | 3,600 | 0.693 | 498.96 |

The logic is effectively free. The model is the cost, which is why `scripts/real_clip.py` skips frames that barely changed before calling it.

---

## Scaling to a fleet

```mermaid
flowchart LR
    subgraph SITE["Each site (edge)"]
        DK["Dock computer<br/>Watcher · memory · rules<br/>(0.3 ms/frame, works offline)"]
        VLM["Change gate<br/>pixel diff → only moving frames"]
        DK --- VLM
    end
    VLM -->|"~15% of frames"| GM["Vision model API"]
    DK -->|"events + keyframes"| Q[["Queue per drone<br/>(ordered by frame)"]]
    Q --> AW["Stateless Analyst workers<br/>(state loaded per site)"]
    AW --> PG[("Postgres<br/>entities · incidents · site memory")]
    AW --> OS[("Object storage<br/>frames · clips · SRT")]
    AW --> VX[("Search<br/>FTS + vector index on captions")]
    AW --> NT["Alerting<br/>push · SMS · guard radio"]
    PG --> DASH["Ops dashboard (multi-site)"]
```

| Concern | In this prototype | At fleet scale |
|---|---|---|
| Perception | Text descriptions; Gemini optional | Detector on the dock (YOLOX-class) + VLM only on frames that changed |
| Ordering and state | One in-process loop per day | One queue **per drone**, keyed by site, so frames are processed in order without global locks |
| Memory | In-process objects + SQLite | Postgres per tenant. Entity matching adds re-ID embeddings alongside the attribute rules |
| Index | SQLite + FTS5 | Postgres FTS or OpenSearch, plus a vector index over captions for "find frames like this" |
| Rules | One YAML file | Per-site YAML with versioning, so every alert records the rule version that fired |
| Learning | Simulated morning verdicts | Verdicts from the operator UI, with suppressible-only learning kept as a hard constraint |
| Cost | $3 per drone-month on keyframes | Change gating keeps a 1 fps stream to ~$75 per drone-month |
| Reliability | Precomputed demo, rate-limited live endpoints | The edge keeps alerting if the cloud is down, and syncs later |

---

## The dashboard

Plain HTML, CSS and JavaScript with no build step, served by FastAPI. The site map has two photo views of the same yard with the same pins: an oblique **Aerial** photo and a top-down **Satellite** photo (`web/media/aerial.json` holds the pin positions for each).

| Page | What it shows |
|---|---|
| **Live** | Decisions waiting for approval, the drone feed with detection boxes and instruments (height, wind, battery, compass, GPS), the site map with fence, patrol route, drone and alerts, and a 24-hour timeline of alerts, activity and flights that you can scrub |
| **Incidents** | Every incident with its evidence frames, a step-by-step "why the agent raised this" trace (Analyst → Dispatcher → Operator), and a verdict panel |
| **Search** | Ask in plain words, filter by place, time, words or object chips (Person ×56, Truck ×8, …), and a "where they were" heat map |
| **Reports** | The night in one sentence, key numbers, evidence picker, patrol advice, what the agent learned, spoken briefing, PDF |
| **Under the hood** | The agent trace, Try your own frame, the experiments, how it works, and every media source with its licence |

<table>
<tr>
<td width="50%"><img src="docs/screenshots/incidents.jpg" alt="Incident view with evidence and the agent's reasoning trace"><br><sub><b>Incidents</b>: evidence frames and why the agent raised it</sub></td>
<td width="50%"><img src="docs/screenshots/search.jpg" alt="Search by object, time and place"><br><sub><b>Search</b>: the frame index, by object, time, place or words</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/report.jpg" alt="Night report with one-sentence summary"><br><sub><b>Reports</b>: one-sentence summary, evidence, advice for tonight</sub></td>
<td width="50%"><img src="docs/screenshots/experiments.jpg" alt="Experiments page"><br><sub><b>Experiments</b>: ablations and the alert-timing curve</sub></td>
</tr>
</table>

Two visual rules hold everywhere. The **blue gradient** means the agent is speaking (Ask, reasons, recommendations, the summary). **Frosted glass over video** means the drone's instruments.

---

## Quick start

Requires **Python 3.10+**.

```bash
git clone https://github.com/Sanidhya-Jindal/skysentry-ai.git
cd skysentry-ai
pip install -r requirements.txt

python scripts/build.py          # run the 3 days → data/index.db, data/results.json, data/day{1,2,3}.SRT
python scripts/experiments.py    # E1–E3 → data/experiments.json (~30 s)
python -m pytest -q              # 29 tests
uvicorn app:app --port 8000      # dashboard at http://localhost:8000
```

The repository ships with the built `data/`, so `uvicorn app:app` works straight after `pip install`. No API key is needed: the Watcher, Q&A and summaries fall back to offline code.

## Configuration

Keys are read from environment variables. For local development, copy `.env.example` to `.env` (git-ignored). Real environment variables win.

| Variable | Used for | Without it |
|---|---|---|
| `GEMINI_API_KEY` | Gemini for Ask (tool calling), frame parsing (`Config(perceiver="gemini")`), summaries, real-clip captions | Offline router, parser and templates |
| `GEMINI_MODEL` / `GEMINI_VISION_MODEL` | Model choice | `gemini-3.1-flash-lite` |

All Gemini calls go through one wrapper (`skysentry/llm.py`) that caches by request hash, uses a strict JSON schema for frame parsing, and returns `None` on any error so callers fall back to offline code.

**Agent settings** (`Config` in `skysentry/pipeline.py`): `verification` (second looks), `memory`, `feedback`, `loiter_min=5`, `recheck_min=5`, `unclear_recheck_min=2`, `perceiver="parser" | "gemini"`. **Site settings** (`scenarios/site.yaml`): opening hours, sunset and sunrise, patrol interval, altitudes, route, zone positions and kinds, known vehicles.

### Run it on real drone video

```bash
pip install opencv-python-headless
export GEMINI_API_KEY=...
python scripts/real_clip.py clip.mp4 --place parking --start 23:40 --source "Pexels: <title> by <author>"
```

The script samples a frame every few seconds and skips frames that barely changed. Gemini captions each kept frame in the same one-line style as the simulation. The **same Watcher → Analyst → Dispatcher code** then reads those captions, and a "Real drone video" page appears in the dashboard.

---

## API reference

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/health` | Status, days loaded, whether Gemini is available |
| GET | `/api/overview` | Site, per-day summaries, scores and stats, recommendations, site memory, experiments, site geometry |
| GET | `/api/day/{d}` | Everything about one day: frames, alerts, incidents, entities, changes, actions, logs, verdicts |
| GET | `/api/day/{d}/trace?start=&end=&kinds=` | The agent's message trace (Drone → Watcher → Analyst → Dispatcher → Operator) |
| GET | `/api/frame/{id}` | One frame with its detections |
| GET | `/api/search?object=&text=&zone=&day=&start=&end=` | The frame index: by object, by text, or by time and zone |
| GET | `/api/objects?day=` | Frame counts per object type (search chips) |
| GET | `/api/telemetry/{d}.srt` | Raw DJI-format telemetry for a day |
| POST | `/api/ask` | `{"question": "..."}` → answer, tool calls made, source (Gemini or offline) |
| POST | `/api/try` | `{"day", "time", "zone", "text", "altitude"}` → the agent's reaction to your frame |
| POST | `/api/command` | `{"day", "time": "HH:MM:SS", "zone", "command": "look" \| "hold" \| "dock"}` → the frames the drone took, new alerts and the agent trace |
| GET | `/api/real_clip` | Results of `scripts/real_clip.py`, if it has been run |

Interactive docs at `/docs` (FastAPI's Swagger UI). Live endpoints are limited to 20 requests a minute per IP for Ask and 30 for Try and drone commands.

## Deploy

**Vercel**

1. Push this repository to GitHub and import it in Vercel. It detects FastAPI from `app.py`.
2. Optionally add `GEMINI_API_KEY` under *Project → Settings → Environment Variables*.
3. Deploy. `vercel.json` bundles `data/`, `scenarios/` and `web/` with the function. `.vercelignore` leaves out tests and scripts.

Any ASGI host works the same way: `uvicorn app:app --host 0.0.0.0 --port $PORT`.

---

## Tests

`python -m pytest -q` runs **29 behaviour tests** in about 2 seconds.

| Area | Tests |
|---|---|
| **The brief's own examples** | `test_truck_logged_correctly` · `test_truck_entered_twice` · `test_alert_raised_at_midnight` · `test_index_query_by_object_and_time` |
| **Memory and context** | same person linked across incidents · parked cars not double-counted when patrols are skipped · known car never alerts |
| **Verify before alerting** | the dog is resolved by a second look, not alerted · without second looks the dog becomes a false alarm · a speaker warning makes the loiterer leave |
| **Learning, with a safety floor** | feedback removes repeat false alarms · each lesson is learned once · **feedback never silences a critical rule** · a delivery outside its learned window still alerts |
| **Emergencies and drone safety** | smoke is EMERGENCY · high wind aborts the patrol · a battery fault returns the drone to dock · a new scenario (daytime fire at the gate) · an empty night produces no alerts |
| **Perception robustness** | messy wording, parametrised (*"blurry heat blob"*, *"pick-up"*, *"F-150"*, …) · garment synonyms match |
| **Plumbing and scoring** | SRT round-trip gives the right zone · scores match the answer key · offline Q&A cites frame ids |

---

## Project structure

```text
skysentry-ai/
├── app.py                      # ASGI entry point (uvicorn app:app / Vercel)
├── api/
│   └── main.py                 # FastAPI: read endpoints, /api/ask, /api/try, /api/command, static dashboard
├── skysentry/                  # the agent
│   ├── world.py                # simulated yard that reacts to the drone (talk-downs, second looks, wind, battery)
│   ├── telemetry.py            # DJI SRT write + parse, lat/lon ↔ metres, nearest zone
│   ├── perception.py           # Watcher: frame text → typed detections (synonyms, typo repair)
│   ├── memory.py               # entities, visits, dwell; site memory (known people, schedules)
│   ├── changes.py              # what changed at each waypoint since the last look
│   ├── rules.py                # rule matching, incident folding and escalation
│   ├── pipeline.py             # one watch day: event loop, Watcher → Analyst → Dispatcher, trace
│   ├── evaluate.py             # scoring vs. answer key; simulated operator's morning verdicts
│   ├── index.py                # SQLite + FTS5 frame index and queries
│   ├── agent.py                # Q&A tools, offline router, summaries, briefings, patrol advice
│   ├── llm.py                  # optional Gemini wrapper: cache, JSON schema, tool calling, fallbacks
│   ├── runner.py               # run several days, carrying site memory forward
│   └── timeutil.py             # 06:00 → 06:00 watch-day clock
├── scenarios/
│   ├── site.yaml               # the property: hours, patrol, zones, known vehicles
│   ├── site_geo.json           # yard outline and buildings (OpenStreetMap)
│   ├── rules.yaml              # the 17 alert rules
│   └── day1.yaml … day3.yaml   # actors, fixtures, weather, drone events + answer keys
├── scripts/
│   ├── build.py                # run the 3 days, write data/
│   ├── experiments.py          # E1–E3
│   ├── real_clip.py            # run a real aerial video through the same agent
│   ├── prepare_media.py        # stock footage → web/media (720p clips, stills, YOLOX boxes)
│   └── detect.py               # YOLOX-M ONNX detector used by prepare_media
├── data/                       # built outputs (index.db, results.json, experiments, SRT telemetry)
├── tests/test_agent.py         # 29 behaviour tests
├── web/                        # dashboard: index.html, app.js, style.css, media/
└── docs/screenshots/
```

About 2,000 lines of Python for the agent and API, and 1,100 lines of JavaScript for the dashboard. Dependencies: `fastapi`, `uvicorn`, `pyyaml`, plus `google-genai` (optional).

---

## Design decisions and trade-offs

| Decision | Why | Trade-off accepted |
|---|---|---|
| **Rules decide, models describe** | Alerts in security must be explainable, testable and changeable by an operator without retraining. A rule file can be reviewed; a prompt's behaviour can't be guaranteed | New threat types need a new rule (R17 is an example). Rules don't generalise the way a model might |
| **Three roles with separate permissions** | Reading, deciding and acting have different costs and risks. Only the Dispatcher touches the drone or people, and it asks first | More plumbing than one big agent loop, but every hand-off is visible in the trace |
| **Second looks before alerting** | A look costs about 1.5% battery. A guard call-out or a wrong speaker warning costs trust. This is what a drone can do and a fixed camera can't | 5 extra minutes before some alerts (E2 quantifies it) |
| **Coverage-aware visits** | Patrols get skipped (wind, battery). Naive "not seen = left" logic doubles visit counts and invents repeat vehicles | Slightly more state per entity |
| **Incidents, not alerts** | Ten alerts about one person get ignored. One escalating story with cross-references gets read | Grouping keys must be chosen with care (subject vs. zone vs. "breach") |
| **Suppressible-only learning** | Feedback should remove noise, never risk. A learned "known person" must not excuse climbing a fence | Some genuinely benign critical events will still alert |
| **Telemetry as real DJI SRT, place from GPS** | Builds the parser the real system needs, and means a wrong frame text can't place an event at the wrong zone | A little more code than passing a zone string |
| **SQLite + FTS5** | One file, no server, runs on a dock computer, plenty fast for a site | Needs Postgres or OpenSearch across a fleet (see [Scaling](#scaling-to-a-fleet)) |
| **Precompute, then replay** | The evaluators open a link. It must never break on a quota or cold start | Live behaviour is limited to Ask and Try |
| **Offline-first, LLM-optional** | Tests and the demo are deterministic, and the agent can't silently break when an API changes | The offline router is narrower than an LLM at open-ended questions |

---

## What is real and what is simulated

**Real:** all the agent code, rules, memory, index, tests and experiments · the DJI SRT telemetry format and parser · the warehouse park's outline, buildings and access road in Chakan, Pune (OpenStreetMap) · the drone video clips (Pexels stock footage) · the detection boxes on every picture and clip (YOLOX-M, run offline) · Gemini integration (tool calling, JSON-schema parsing, vision captions) when a key is set.

**Simulated:** the yard's name, its people and events · the drone's flights and telemetry values · the frame descriptions the agent reads (the brief asks for text descriptions) · the operator's approvals and verdicts. The camera pictures and both site maps (day and night) are AI-generated stand-ins made for this project with Gemini, one set per place and situation (fence climb, loiterer at the gate, container break-in, smoke at the tank, and so on), most with a matching thermal twin. A rule per place picks the picture from the words in each frame, so a frame about a climber shows a climber. **Auto / RGB / Thermal** switch between real twins; only where no twin exists is the view a false-colour or low-light filter, labelled *sim.* on screen.

## Limitations and next steps

- **Perception is text-first.** The prototype reads frame descriptions, as the brief specifies. `real_clip.py` shows the path to real video. Next: an on-dock detector feeding the same `Detection` schema, with the VLM reserved for frames that changed.
- **Entity matching is attribute-based.** It is strong on clothing and vehicle details, and weak when two people dress alike. Next: re-ID embeddings alongside the rules.
- **Operator feedback is simulated.** Next: verdict buttons that write to site memory, with an undo and an audit log.
- **Scenarios are hand-written.** E2 already generates nights at random. Next: generated multi-day scenarios with adversarial cases (patrol-timing probes, decoys at one fence while another is cut).
- **Single site, single drone.** See [Scaling to a fleet](#scaling-to-a-fleet) for the multi-drone design.

---

## Credits and license

- **Footage:** Pexels videos [13450403](https://www.pexels.com/video/13450403/), [20654633](https://www.pexels.com/video/20654633/), [14294644](https://www.pexels.com/video/14294644/); photos by Marcin Jozwiak ([2804929](https://www.pexels.com/photo/2804929/)) and [35501715](https://www.pexels.com/photo/35501715/). Pexels License.
- **Map:** yard outline and buildings used for GPS: OpenStreetMap contributors (ODbL).
- **Libraries:** YOLOX by Megvii (Apache-2.0, used offline, not shipped), FastAPI, PyYAML, google-genai.
- **AI-generated pictures:** the 37 scene pictures in `web/media/stills/` (fence, gate, container yard, tank, car park, loading bay, office, warehouse, dock), the four site maps (`aerial*.jpg`, `topdown*.jpg`) and the banner were generated for this project by the author with Google Gemini, and ship with the code. If you swap a site map, update its zone pixel positions in `web/media/aerial.json`.
- Every media source and licence is also listed in the dashboard under *Under the hood → Media & sources* and in `web/media/manifest.json`.

Code and original assets: [MIT License](LICENSE) © 2026 Sanidhya Jindal.

<div align="center">
<br>
Built by <b>Sanidhya Jindal</b> for the FlytBase Agentic AI Engineer assignment.
</div>
