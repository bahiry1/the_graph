"""Read-only lookup UI over the Postgres warehouse built by entity_graph/.

Run with: streamlit run app/ui.py
Requires the Postgres/Airflow stack to be up: `docker compose up -d` in `entity_graph/`.

For a person or device, shows three things (per the brief): what it resolved
to, which source records fed it, and the graph immediately around it.
"""

import os
import sys
from pathlib import Path

import psycopg2
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from app import pg_queries as queries

st.set_page_config(page_title="Acme Identity & Device Graph", layout="wide")


@st.cache_resource
def get_connection() -> psycopg2.extensions.connection:
    try:
        return psycopg2.connect(
            host=os.environ.get("WAREHOUSE_HOST", "localhost"),
            port=os.environ.get("WAREHOUSE_PORT", "5432"),
            dbname=os.environ.get("WAREHOUSE_DB", "warehouse"),
            user=os.environ.get("WAREHOUSE_USER", "warehouse"),
            password=os.environ.get("WAREHOUSE_PASSWORD", "warehouse"),
        )
    except psycopg2.OperationalError as e:
        st.error(
            "Couldn't connect to Postgres. Is the stack up? "
            "Run `docker compose up -d` in `entity_graph/` first.\n\n"
            f"```\n{e}\n```"
        )
        st.stop()


con = get_connection()

st.title("Acme Identity & Device Graph")
st.caption("Read-only lookup over the resolved graph — not the raw exports.")

tab_person, tab_device, tab_answers = st.tabs(["Person lookup", "Device lookup", "The 4 questions"])

# --------------------------------------------------------------------------
# Person lookup
# --------------------------------------------------------------------------
with tab_person:
    all_persons = queries.list_persons(con)
    person_options = {
        f"{r.full_name}  —  {r.primary_email or '(no email)'}  [{r.person_id}]": r.person_id
        for r in all_persons.itertuples()
    }
    choice = st.selectbox(
        "Search or pick a person",
        list(person_options.keys()),
        index=None,
        placeholder="Type a name, email, or department to filter…",
        key="person_choice",
    )
    if choice:
        person_id = person_options[choice]
        data = queries.person_360(con, person_id)

        st.subheader("Resolved to")
        p = data["person"]
        cols = st.columns(4)
        cols[0].metric("Name", p["full_name"] or "(blank)")
        cols[1].metric("Status", p["status"])
        cols[2].metric("Kind", p["kind"])
        cols[3].metric("Systems present", ", ".join(data["systems_present"]))
        st.json(p, expanded=False)

        st.subheader("Graph neighborhood")
        n1, n2, n3 = st.columns(3)
        with n1:
            st.markdown("**Devices owned**")
            if data["devices"].empty:
                st.caption("None")
            else:
                st.dataframe(
                    data["devices"][["device_id", "display_name", "ownership_source", "seen_in_fleet", "seen_in_edr"]],
                    hide_index=True,
                )
        with n2:
            st.markdown("**Groups**")
            if data["groups"].empty:
                st.caption("None")
            else:
                st.dataframe(data["groups"][["name", "description"]], hide_index=True)
        with n3:
            st.markdown("**Manager**")
            if data["manager"] is None:
                st.caption("None (top of the org, or unresolved)")
            else:
                m = data["manager"]
                st.write(f"{m['full_name']} — {m['title']}")
            if not data["direct_reports"].empty:
                st.markdown("**Direct reports**")
                st.dataframe(data["direct_reports"], hide_index=True)

        st.subheader("Source records that fed this person")
        src = data["source_records"]
        st.markdown(f"AcmeDirectory raw rows ({len(src['acme_directory_users'])}):")
        st.dataframe(src["acme_directory_users"], hide_index=True)
        if not src["fleet_mdm_users"].empty:
            st.markdown(f"FleetMDM `users.json` rows referencing this person ({len(src['fleet_mdm_users'])}):")
            st.dataframe(src["fleet_mdm_users"], hide_index=True)

# --------------------------------------------------------------------------
# Device lookup
# --------------------------------------------------------------------------
with tab_device:
    all_devices = queries.list_devices(con)
    device_options = {
        f"{r.display_name}  —  {r.serial_number or '(no serial)'}  [{r.device_id}]": r.device_id
        for r in all_devices.itertuples()
    }
    device_choice = st.selectbox(
        "Search or pick a device",
        list(device_options.keys()),
        index=None,
        placeholder="Type a device name, serial number, or platform to filter…",
        key="device_choice",
    )
    if device_choice:
        device_id = device_options[device_choice]
        data = queries.device_360(con, device_id)

        st.subheader("Resolved to")
        d = data["device"]
        cols = st.columns(4)
        cols[0].metric("Device", d["display_name"])
        cols[1].metric("Seen in Fleet", "Yes" if d["seen_in_fleet"] else "No")
        cols[2].metric("Seen in EDR", "Yes" if d["seen_in_edr"] else "No")
        cols[3].metric("Compliant", str(d["is_compliant"]))
        st.json(d, expanded=False)

        st.subheader("Graph neighborhood")
        if data["owner"] is not None:
            o = data["owner"]
            st.markdown(
                f"**Owner**: {o['full_name']} ({o['person_id']}) — "
                f"resolved via `{o['ownership_source']}` / `{o['match_tier']}`"
            )
        elif data["unresolved_owner_hint"] is not None:
            h = data["unresolved_owner_hint"]
            st.warning(
                f"No resolvable owner. Raw reference was `{h['raw_owner_email']}` "
                f"(via `{h['source']}`) — matched no AcmeDirectory person (`{h['match_tier']}`)."
            )
        else:
            st.warning("No resolvable owner. No assignment or login-user email exists on either source at all.")

        st.subheader("Source records that fed this device")
        src = data["source_records"]
        if not src["fleet_mdm_devices"].empty:
            st.markdown(f"FleetMDM raw rows ({len(src['fleet_mdm_devices'])}):")
            st.dataframe(src["fleet_mdm_devices"], hide_index=True)
        if not src["sentry_edr_hosts"].empty:
            st.markdown(f"SentryEDR raw rows ({len(src['sentry_edr_hosts'])}):")
            st.dataframe(src["sentry_edr_hosts"], hide_index=True)

# --------------------------------------------------------------------------
# The 4 questions
# --------------------------------------------------------------------------
with tab_answers:
    st.subheader("2. Offboarding gaps")
    st.caption("Devices Fleet still assigns to someone suspended or deprovisioned.")
    st.dataframe(queries.offboarding_gaps(con), hide_index=True)

    st.subheader("3. Shadow & unowned devices")
    st.caption("Devices with no resolvable owner: no assignment/login at all, or one matching nobody.")
    st.dataframe(queries.shadow_and_unowned_devices(con), hide_index=True)

    st.subheader("4. Monitoring & management coverage")
    st.caption("Devices known to only one of FleetMDM / SentryEDR.")
    st.dataframe(queries.coverage_gaps(con), hide_index=True)

    st.subheader("1. Person 360")
    st.caption("Use the 'Person lookup' tab — this question is a lookup, not a fixed list.")
