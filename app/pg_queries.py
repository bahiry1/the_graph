"""Query layer for the Postgres warehouse built by entity_graph/.

The four questions, plus lookup helpers for the UI (app/ui.py). `"groups"` is
quoted throughout since it's a reserved word in Postgres. There's no
`device_fleet_crosswalk` table — Fleet-side device dedup is a plain
`is_compliant = true` filter (see entity_graph/dags/sql/03_nodes.sql), so
`device_360`'s Fleet provenance is looked up by serial number directly against
`raw_fleet_devices` instead of through a crosswalk.
"""

from __future__ import annotations

import pandas as pd
import psycopg2


def _df(conn, sql: str, params: tuple = ()) -> pd.DataFrame:
    return pd.read_sql(sql, conn, params=params)


def _scalar(conn, sql: str, params: tuple) -> object:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()[0]


# --------------------------------------------------------------------------
# Question 1 — Person 360
# --------------------------------------------------------------------------

def person_360(conn: psycopg2.extensions.connection, person_id: str) -> dict | None:
    person = _df(conn, "SELECT * FROM person WHERE person_id = %s", (person_id,))
    if person.empty:
        return None

    devices = _df(
        conn,
        """
        SELECT d.*, o.source AS ownership_source
        FROM owns o
        JOIN device d ON d.device_id = o.device_id
        WHERE o.person_id = %s
        ORDER BY d.device_id
        """,
        (person_id,),
    )

    groups = _df(
        conn,
        """
        SELECT g.group_id, g.name, g.description
        FROM member_of m
        JOIN "groups" g ON g.group_id = m.group_id
        WHERE m.person_id = %s
        ORDER BY g.name
        """,
        (person_id,),
    )

    manager = _df(
        conn,
        """
        SELECT p.*
        FROM reports_to r
        JOIN person p ON p.person_id = r.manager_person_id
        WHERE r.person_id = %s
        """,
        (person_id,),
    )

    direct_reports = _df(
        conn,
        """
        SELECT p.person_id, p.full_name, p.title, p.status
        FROM reports_to r
        JOIN person p ON p.person_id = r.person_id
        WHERE r.manager_person_id = %s
        ORDER BY p.full_name
        """,
        (person_id,),
    )

    return {
        "person": person.iloc[0].to_dict(),
        "devices": devices,
        "groups": groups,
        "manager": manager.iloc[0].to_dict() if not manager.empty else None,
        "direct_reports": direct_reports,
        "systems_present": _systems_present(conn, person_id),
        "source_records": source_records_for_person(conn, person_id),
    }


def _systems_present(conn: psycopg2.extensions.connection, person_id: str) -> list[str]:
    systems = ["acme_directory"]

    in_fleet = _scalar(
        conn,
        """
        SELECT EXISTS (
                SELECT 1 FROM fleet_device_current fdc
                JOIN external_email_resolution eer ON eer.email = fdc.assigned_email_norm
                WHERE eer.person_id = %s
            )
            OR EXISTS (
                SELECT 1 FROM stg_fleet_users fu
                JOIN person_email_index pei ON pei.email = fu.email_norm
                WHERE pei.person_id = %s
            )
        """,
        (person_id, person_id),
    )
    if in_fleet:
        systems.append("fleet_mdm")

    in_edr = _scalar(
        conn,
        """
        SELECT EXISTS (
            SELECT 1 FROM edr_host_current e
            JOIN external_email_resolution eer ON eer.email = e.last_login_user_norm
            WHERE eer.person_id = %s
        )
        """,
        (person_id,),
    )
    if in_edr:
        systems.append("sentry_edr")

    return systems


def source_records_for_person(conn: psycopg2.extensions.connection, person_id: str) -> dict:
    directory_rows = _df(
        conn,
        """
        SELECT r.* FROM raw_directory_users r
        JOIN person_crosswalk pc ON pc.raw_person_id = r.id
        WHERE pc.person_id = %s
        """,
        (person_id,),
    )
    fleet_user_rows = _df(
        conn,
        """
        SELECT fu.* FROM raw_fleet_users fu
        JOIN external_email_resolution eer ON eer.email = LOWER(TRIM(fu.email))
        WHERE eer.person_id = %s
        """,
        (person_id,),
    )
    return {"acme_directory_users": directory_rows, "fleet_mdm_users": fleet_user_rows}


# --------------------------------------------------------------------------
# Question 2 — Offboarding gaps
# --------------------------------------------------------------------------

def offboarding_gaps(conn: psycopg2.extensions.connection) -> pd.DataFrame:
    """Devices Fleet still assigns to a disabled (suspended/deprovisioned) person."""
    return _df(
        conn,
        """
        SELECT
            p.person_id, p.full_name, p.status,
            d.device_id, d.display_name, d.serial_number, d.is_compliant, d.last_check_in
        FROM owns o
        JOIN person p ON p.person_id = o.person_id
        JOIN device d ON d.device_id = o.device_id
        WHERE o.source = 'fleet_assignment'
          AND p.status IN ('SUSPENDED', 'DEPROVISIONED')
        ORDER BY p.full_name, d.device_id
        """,
    )


# --------------------------------------------------------------------------
# Question 3 — Shadow & unowned devices
# --------------------------------------------------------------------------

def shadow_and_unowned_devices(conn: psycopg2.extensions.connection) -> pd.DataFrame:
    """Devices with no resolvable owner: no assignment/login email at all, or
    one that matches no AcmeDirectory person."""
    return _df(
        conn,
        """
        SELECT
            d.device_id, d.display_name, d.serial_number, d.platform,
            d.seen_in_fleet, d.seen_in_edr,
            dvo.raw_owner_email, dvo.match_tier
        FROM device d
        JOIN device_owner dvo ON dvo.device_id = d.device_id
        WHERE dvo.owner_person_id IS NULL
        ORDER BY d.device_id
        """,
    )


# --------------------------------------------------------------------------
# Question 4 — Monitoring & management coverage
# --------------------------------------------------------------------------

def coverage_gaps(conn: psycopg2.extensions.connection) -> pd.DataFrame:
    """Devices known to only one of FleetMDM / SentryEDR."""
    return _df(
        conn,
        """
        SELECT
            device_id, display_name, serial_number, platform,
            seen_in_fleet, seen_in_edr,
            CASE
                WHEN seen_in_fleet AND NOT seen_in_edr THEN 'fleet_only'
                WHEN seen_in_edr AND NOT seen_in_fleet THEN 'edr_only'
            END AS gap
        FROM device
        WHERE seen_in_fleet != seen_in_edr
        ORDER BY gap, device_id
        """,
    )


# --------------------------------------------------------------------------
# Device 360 + search helpers (for the UI)
# --------------------------------------------------------------------------

def device_360(conn: psycopg2.extensions.connection, device_id: str) -> dict | None:
    device = _df(conn, "SELECT * FROM device WHERE device_id = %s", (device_id,))
    if device.empty:
        return None

    owner = _df(
        conn,
        """
        SELECT p.*, o.source AS ownership_source, o.match_tier
        FROM owns o
        JOIN person p ON p.person_id = o.person_id
        WHERE o.device_id = %s
        """,
        (device_id,),
    )

    unresolved_hint = _df(
        conn,
        """
        SELECT raw_owner_email, source, match_tier
        FROM owns
        WHERE device_id = %s AND person_id IS NULL
        """,
        (device_id,),
    )

    # No device_fleet_crosswalk in this pipeline (see module docstring) — Fleet
    # provenance for a device is every raw row sharing its serial number.
    serial_number = device.iloc[0]["serial_number"]
    fleet_raw = (
        _df(
            conn,
            """
            SELECT r.* FROM raw_fleet_devices r
            WHERE UPPER(TRIM(r.serial_number)) = %s
            ORDER BY r.enrollment_date
            """,
            (serial_number,),
        )
        if serial_number
        else pd.DataFrame()
    )

    edr_raw = _df(
        conn,
        """
        SELECT r.* FROM raw_edr_hosts r
        JOIN device_edr_crosswalk cw ON cw.raw_edr_id = r.agent_id
        WHERE cw.device_id = %s
        """,
        (device_id,),
    )

    return {
        "device": device.iloc[0].to_dict(),
        "owner": owner.iloc[0].to_dict() if not owner.empty else None,
        "unresolved_owner_hint": unresolved_hint.iloc[0].to_dict() if not unresolved_hint.empty else None,
        "source_records": {"fleet_mdm_devices": fleet_raw, "sentry_edr_hosts": edr_raw},
    }


def list_persons(conn: psycopg2.extensions.connection) -> pd.DataFrame:
    """All persons, for a UI dropdown that filters client-side as you type."""
    return _df(
        conn,
        """
        SELECT person_id, full_name, primary_email, department, title, status, kind
        FROM person
        ORDER BY full_name
        """,
    )


def list_devices(conn: psycopg2.extensions.connection) -> pd.DataFrame:
    """All devices, for a UI dropdown that filters client-side as you type."""
    return _df(
        conn,
        """
        SELECT device_id, display_name, serial_number, platform, seen_in_fleet, seen_in_edr
        FROM device
        ORDER BY display_name
        """,
    )
