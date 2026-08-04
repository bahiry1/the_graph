# Airflow + Postgres pipeline

Builds the unified Acme identity & device graph: Airflow (in Docker), writing to
Postgres. See the root `DATA_MODEL.md` / `DECISIONS.md` for the entity-resolution
reasoning, and `app/ui.py` (run from the repo root) for the read-only lookup UI —
it queries this same warehouse directly.

## Run it

```bash
cd entity_graph
docker compose up -d --build
```

First boot builds the custom Airflow image, runs Postgres's init script (creates the
`warehouse` database alongside Airflow's own metadata db), then runs `airflow-init`
(migrates the metadata db, creates an admin user). Wait for `airflow-init` to exit 0:

```bash
docker compose ps        # airflow-init should show "Exited (0)"
```

Then either:
- Open **http://localhost:8080** (default login `admin` / `admin`), find
  `entity_graph_postgres_pipeline`, and trigger it, or
- Trigger from the CLI:
  ```bash
  docker compose exec airflow-webserver airflow dags trigger entity_graph_postgres_pipeline
  ```

Watch task status in the UI, or:

```bash
docker compose exec airflow-webserver airflow dags list-runs -d entity_graph_postgres_pipeline
```

## Inspect the result

```bash
docker compose exec postgres psql -U warehouse -d warehouse -c "SELECT COUNT(*) FROM person;"
docker compose exec postgres psql -U warehouse -d warehouse -c "SELECT * FROM device_owner WHERE owner_person_id IS NULL;"
```

Row counts: 49 person, 46 device, 4 groups, 10 department, 45 owns, 9 member_of,
46 works_in, 44 reports_to.

## Pipeline stages (one Airflow task each)

| Task        | What it does                                                              |
|-------------|-----------------------------------------------------------------------------|
| `ingest`    | Python (`dags/ingest.py`) — reads `data/*.json`, loads `raw_*` tables (JSONB for nested `profile`) |
| `normalize` | `dags/sql/02_normalize.sql` — `stg_*` staging tables                        |
| `nodes`     | `dags/sql/03_nodes.sql` — `person`, `device`, `"groups"`, `department`: dedup, crosswalks, email/name matching |
| `edges`     | `dags/sql/04_edges.sql` — `owns`, `member_of`, `reports_to`, `works_in`      |

`normalize` and `nodes` run inside a `transform` TaskGroup (Airflow UI shows them as
`transform.normalize` / `transform.nodes`), matching the classic ETL framing:
`ingest` = Extract+Load-raw, `transform` = normalize + build nodes, `edges` = final
Load into the queryable graph.

Every stage drops and rebuilds its own tables, so triggering the DAG again leaves the
warehouse identical — safe to re-run.

## Tear down

```bash
docker compose down          # stop containers, keep data
docker compose down -v       # also delete the Postgres volume (full reset)
```

## Scope

This directory covers ingest → transform → load into the queryable Postgres graph.
The 4 questions and the Streamlit UI (`app/pg_queries.py`, `app/ui.py`) live at the
repo root and query this same warehouse — see the root `README.md` for how to run
the UI. You can also query the warehouse directly with `psql` or any Postgres client
(`person`, `device`, `groups`, `department`, `owns`, `member_of`, `works_in`,
`reports_to`, plus the `device_owner` view).
