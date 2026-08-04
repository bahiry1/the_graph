"""Ingest -> transform (normalize, nodes) -> edges, against Postgres.

Builds the Acme identity & device graph under Airflow, writing to Postgres. See
entity_graph/README.md for how to run it, and DATA_MODEL.md / DECISIONS.md at the
repo root for the entity-resolution reasoning.

Manually triggered (schedule=None) — this is an on-demand rebuild, not a
recurring job. Every stage drops and rebuilds its tables, so re-triggering the
DAG leaves the warehouse identical each time.

TaskFlow API throughout: `ingest` is a plain Python task, and the SQL stages
each read their `.sql` file and run it via `PostgresHook.run()` rather than
`SQLExecuteQueryOperator`, so every task in the DAG is a `@task`-decorated
function and dependencies are wired by plain call order.

Classic ETL framing: `ingest` is Extract+Load-raw, `edges` is the final Load
into a queryable graph — everything in between (normalizing staging columns,
then building the node tables) is Transform. `nodes` builds all four node
tables (`person`, `device`, `"groups"`, `department`) — `"groups"`/`department`
live here rather than in `edges` even though they need no dedup, because
they're nodes like the other two, not relationships. `normalize` and `nodes`
are grouped under a `transform` TaskGroup, but deliberately stay two separate
tasks rather than one merged task: each keeps its own status/logs/retries, so
a failure in the entity resolution (`nodes`) is never conflated with a failure
in the staging normalization (`normalize`) — precise per-stage failure signal
is the reason to run this under Airflow at all rather than a single script.
"""

import os

import pendulum
from airflow.decorators import dag, task, task_group
from airflow.providers.postgres.hooks.postgres import PostgresHook

import ingest as ingest_stage

CONN_ID = "warehouse_postgres"
SQL_DIR = os.path.join(os.path.dirname(__file__), "sql")


def _run_sql_file(filename: str) -> None:
    with open(os.path.join(SQL_DIR, filename)) as f:
        sql = f.read()
    PostgresHook(postgres_conn_id=CONN_ID).run(sql, autocommit=True)


@dag(
    dag_id="entity_graph_postgres_pipeline",
    description="Acme identity & device graph, built into Postgres via Airflow",
    schedule=None,
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    tags=["entity-graph", "postgres"],
)
def entity_graph_postgres_pipeline():
    @task
    def ingest() -> None:
        ingest_stage.run()

    @task_group(group_id="transform")
    def transform():
        @task
        def normalize() -> None:
            _run_sql_file("02_normalize.sql")

        @task
        def nodes() -> None:
            _run_sql_file("03_nodes.sql")

        normalize() >> nodes()

    @task
    def edges() -> None:
        _run_sql_file("04_edges.sql")

    ingest() >> transform() >> edges()


entity_graph_postgres_pipeline()
