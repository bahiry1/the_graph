"""Ingest stage: load raw JSON exports into raw_* Postgres tables, verbatim.

Postgres has no SQL-native way to load a JSON file directly into typed
columns, so this stage is genuinely Python: read each `data/*.json` file and
bulk-load it, keeping nested objects (`profile`) as JSONB so the raw layer
stays byte-for-byte inspectable. Column names are snake_case (Postgres
idiom); values are untouched.

Idempotent: TRUNCATE before each load, so re-running the DAG twice leaves the
raw layer identical.
"""

import json
import os
from pathlib import Path

from airflow.providers.postgres.hooks.postgres import PostgresHook
from psycopg2.extras import Json, execute_values

DATA_DIR = Path(os.environ.get("AIRFLOW_DATA_DIR", "/opt/airflow/data"))
CONN_ID = "warehouse_postgres"

_DDL = {
    "raw_directory_users": """
        CREATE TABLE IF NOT EXISTS raw_directory_users (
            id TEXT PRIMARY KEY,
            login TEXT,
            profile JSONB,
            status TEXT,
            mfa_enrolled BOOLEAN,
            last_login TIMESTAMPTZ,
            created_at TIMESTAMPTZ
        )
    """,
    "raw_directory_groups": """
        CREATE TABLE IF NOT EXISTS raw_directory_groups (
            id TEXT PRIMARY KEY,
            name TEXT,
            description TEXT
        )
    """,
    "raw_directory_group_members": """
        CREATE TABLE IF NOT EXISTS raw_directory_group_members (
            group_id TEXT,
            user_id TEXT
        )
    """,
    "raw_fleet_devices": """
        CREATE TABLE IF NOT EXISTS raw_fleet_devices (
            id TEXT PRIMARY KEY,
            serial_number TEXT,
            device_name TEXT,
            model TEXT,
            platform TEXT,
            os_version TEXT,
            assigned_user_email TEXT,
            is_compliant BOOLEAN,
            last_check_in TIMESTAMPTZ,
            enrollment_date TIMESTAMPTZ
        )
    """,
    "raw_fleet_users": """
        CREATE TABLE IF NOT EXISTS raw_fleet_users (
            id TEXT PRIMARY KEY,
            email TEXT,
            full_name TEXT
        )
    """,
    "raw_edr_hosts": """
        CREATE TABLE IF NOT EXISTS raw_edr_hosts (
            agent_id TEXT PRIMARY KEY,
            hostname TEXT,
            serial_number TEXT,
            mac_address TEXT,
            platform TEXT,
            os_version TEXT,
            last_login_user TEXT,
            last_seen TIMESTAMPTZ,
            first_seen TIMESTAMPTZ
        )
    """,
}


def _load_json(relative_path: str) -> list[dict]:
    source_path = DATA_DIR / relative_path
    with open(source_path) as f:
        return json.load(f)


def _reload_table(cur, table: str, columns: list[str], rows: list[tuple]) -> None:
    cur.execute(_DDL[table])
    cur.execute(f"TRUNCATE TABLE {table}")
    if rows:
        execute_values(
            cur, f"INSERT INTO {table} ({', '.join(columns)}) VALUES %s", rows
        )


def run() -> None:
    hook = PostgresHook(postgres_conn_id=CONN_ID)
    conn = hook.get_conn()
    try:
        with conn.cursor() as cur:
            users = _load_json("acme_directory/users.json")
            _reload_table(
                cur,
                "raw_directory_users",
                ["id", "login", "profile", "status", "mfa_enrolled", "last_login", "created_at"],
                [
                    (u["id"], u["login"], Json(u["profile"]), u["status"],
                     u["mfaEnrolled"], u["lastLogin"], u["createdAt"])
                    for u in users
                ],
            )

            groups = _load_json("acme_directory/groups.json")
            _reload_table(
                cur,
                "raw_directory_groups",
                ["id", "name", "description"],
                [(g["id"], g["name"], g["description"]) for g in groups],
            )

            members = _load_json("acme_directory/group_members.json")
            _reload_table(
                cur,
                "raw_directory_group_members",
                ["group_id", "user_id"],
                [(m["groupId"], m["userId"]) for m in members],
            )

            devices = _load_json("fleet_mdm/devices.json")
            _reload_table(
                cur,
                "raw_fleet_devices",
                ["id", "serial_number", "device_name", "model", "platform", "os_version",
                 "assigned_user_email", "is_compliant", "last_check_in", "enrollment_date"],
                [
                    (d["id"], d["serialNumber"], d["deviceName"], d["model"], d["platform"],
                     d["osVersion"], d["assignedUserEmail"], d["isCompliant"],
                     d["lastCheckIn"], d["enrollmentDate"])
                    for d in devices
                ],
            )

            fleet_users = _load_json("fleet_mdm/users.json")
            _reload_table(
                cur,
                "raw_fleet_users",
                ["id", "email", "full_name"],
                [(u["id"], u["email"], u["fullName"]) for u in fleet_users],
            )

            hosts = _load_json("sentry_edr/hosts.json")
            _reload_table(
                cur,
                "raw_edr_hosts",
                ["agent_id", "hostname", "serial_number", "mac_address", "platform",
                 "os_version", "last_login_user", "last_seen", "first_seen"],
                [
                    (h["agentId"], h["hostname"], h["serialNumber"], h["macAddress"],
                     h["platform"], h["osVersion"], h["lastLoginUser"], h["lastSeen"], h["firstSeen"])
                    for h in hosts
                ],
            )
        conn.commit()
    finally:
        conn.close()
