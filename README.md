# Acme Identity & Device Graph — Take-Home Exercise

Acme uses three systems that each know something about its people and their laptops:

- **AcmeDirectory** — the identity provider (users, groups, group memberships).
- **FleetMDM** — device management (enrolled devices + a light user list).
- **SentryEDR** — endpoint security (monitored hosts + last-login user).

Each system was exported to JSON under `data/` (nested, as the real APIs return it).
The same person and the same laptop often appear in more than one system, described
a little differently each time.

## How to run this

Requires Docker.

```bash
cd entity_graph
docker compose up -d --build
```

Wait for `airflow-init` to exit 0 (`docker compose ps`), then trigger the pipeline:

```bash
docker compose exec airflow-webserver airflow dags trigger entity_graph_postgres_pipeline
```

This builds the graph into a Postgres database (`warehouse`), running under Airflow —
see `entity_graph/README.md` for the full walkthrough (Airflow UI, inspecting the
warehouse directly with `psql`, tearing down). Then, from the repo root, launch the UI:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app/ui.py
```

**Where things are:**
- `entity_graph/` — the pipeline (Airflow DAG: `ingest` → `transform` [`normalize`,
  `nodes`] → `edges`), writing to Postgres. See `entity_graph/README.md`.
- `app/ui.py` — the Streamlit lookup UI (person/device search, source records, graph
  neighborhood), reading from that same Postgres warehouse.
- `DATA_MODEL.md` — the entity/relationship model and the data flow.
- `ANSWERS.md` — the answers to the 4 questions (query + real output for each).
- `DECISIONS.md` — judgment calls, conflicts found, and known gaps.
- `GRAPH.md` — diagram of the conceptual node/edge types.

## What's in `data/`


| File                                | Holds                                             | Records |
| ----------------------------------- | ------------------------------------------------- | ------- |
| `acme_directory/users.json`         | directory accounts, with profile, status, manager | 50      |
| `acme_directory/groups.json`        | group definitions                                 | 4       |
| `acme_directory/group_members.json` | group ↔ user membership                           | 9       |
| `fleet_mdm/devices.json`            | enrolled devices, with an assigned user email     | 44      |
| `fleet_mdm/users.json`              | the MDM's own light user list                     | 37      |
| `sentry_edr/hosts.json`             | monitored hosts, with a last-login user           | 44      |


Those are counts of *records as exported* — not counts of real people or real laptops.
Working out the difference is the exercise.

## Your task

Build something that turns these three exports into **one unified, queryable graph of
people and devices** for Acme, and answer the questions below from it.

By "graph" we simply mean **nodes and edges**: the nodes are the entities in this domain —
people, devices and groups to start with, plus anything else you conclude deserves to be its
own kind of node — and the edges are the relationships between them (a person *owns* a device,
*belongs to* a group, *reports to* a manager). Working out that list is part of the exercise;
we've named the obvious ones, not all of them.

**We care most about your data thinking.** How you define the entities, decide when two
records are the *same* real-world thing, and reconcile the places where the systems
disagree matters more than volume of code. Where a judgment call is needed, a simple,
well-reasoned choice beats a complicated one — tell us what you decided and why.

## What to deliver

Four things, plus one optional.

### 1. The graph

A project we can run from your `README` that produces the unified graph.

- **Nodes** — one per real-world thing, however you choose to represent them. Which entity
  types exist, and what a single node stands for, is yours to decide.
- **Edges** — the relationships (owns, belongs to, reports to) as something we can query in
  their own right, not rebuilt by hand inside each question's query.
- **Storage is entirely your call** — SQLite, DuckDB, Postgres, Parquet, plain JSON, a real
  graph database. We genuinely don't care *where* it lives or *what* it's written in. We care
  that people, devices, and the edges between them are first-class things you can query.
- Structure the project the way you think a maintainable data project should be structured.

### 2. `DATA_MODEL.md`

Two parts, and we read both.

**Your model, entity by entity.** For each entity you defined, tell us what one row or node
actually represents (the grain), how it's identified, which fields you kept and why, and —
where two sources disagreed about a value — which one you let win. Same for the relationships:
what each edge means and what it connects.

**Your flow.** A short overview of how data moves through the system — the main
stages/components, from the raw exports to the answers — and where you drew the boundaries
between them. A simple diagram or a few sentences is plenty.

Neither part needs to be long; a page or two total is fine. We're reading for clear thinking,
not volume.

### 3. The answers to the four questions below

Written down somewhere we can find them.

### 4. A small read-only UI

Look up a person or a device and see three things: what it resolved to, which source records
fed it, and the graph around it (its devices, groups, manager). Seeing the neighbourhood is how
we — and you — debug the matching.

Any tech is fine: Streamlit, Flask, a static HTML page, a notebook that renders a graph.
**We are not judging design, styling, or polish at all** — unstyled default components are
completely fine and we won't look at your CSS. We only care that the graph is visible. If
frontend isn't your world, lean on a coding agent here; that's expected, not cheating.

UI Video

https://github.com/user-attachments/assets/fd6f6da4-6240-4350-adcc-58e5cfe55ed7



### 5. `DECISIONS.md` *(optional)*

Anything else worth recording — matching/merge choices, conflicts you found, trade-offs, known
gaps, what you'd do with more time.



## Questions your graph should answer

1. **Person 360** — for a given person, their profile, their devices, their groups, and
  their manager, plus which of the systems they appear in.
2. **Offboarding gaps** — devices assigned to people who are disabled/deprovisioned.
3. **Shadow & unowned devices** — devices with no owner, or that don't correspond to any
  AcmeDirectory user.
4. **Monitoring & management coverage** — devices that only one of the two device systems
   knows about: enrolled in FleetMDM but never seen by SentryEDR, or seen by SentryEDR but
   never enrolled in FleetMDM.



## What we'll be looking at

Building this kind of graph is our team's day-to-day work, so we read these closely — and we read the project the way we'd read a colleague's PR, not just the answers it produces. We care about where you drew your boundaries: whether we can tell ingesting the exports apart from modeling them, whether we can open your resolved people and devices and read them, whether the original exports stay recoverable so we can still see what a source actually said, whether we can trace an answer back to the record behind it, and whether running the whole thing twice stays clean. How you achieve any of that is your call.

## After you submit

If your submission takes us forward, the next step is a conversation where you walk us through
your model and your decisions — why you matched what you matched, what you found in the data,
and where it would break. That discussion is a real part of the evaluation.

So **use whatever tools you normally use, AI assistants very much included.** We have no
problem with generated code — but hand in something you can talk through, and expect to defend
the judgment calls in it. Spend your time on the thinking rather than on typing.

## Notes

- The data is deliberately messy in places, just like real life. Part of the exercise is
noticing where.
- **Please aim for about 4–6 hours.** We'd rather see a smaller, correct, well-reasoned
solution than a large rushed one — prioritise the model, the matching, and the write-up.
The UI should be a thin slice of that time, not the bulk of it. If you run out of time, note
what you'd have done next; that counts for more than a rushed extra feature.
- Submit a repo (zip or a private git link) with run instructions.
