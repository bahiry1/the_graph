# Data Model

## Entities

### Person

**Grain**: one real-world identity — a human employee/contractor, or a non-human
directory identity (service account, shared mailbox) — after collapsing duplicate
AcmeDirectory logins for the same identity. Source: `acme_directory/users.json` only;
Fleet/EDR never mint new people, they only reference existing ones (see "External
references" below).

**Identity key**: `employeeId` when present. Two raw rows share `employeeId E1001`
(`idp-usr-grace` and `idp-usr-grace-admin` — a base account and a `+admin` alias for
the same VP Engineering) and collapse into one person. Rows with `employeeId: null`
(the contractor, four service/shared identities) have no other AcmeDirectory row to
collide with, so each is its own person.

**Conflict resolution**: when two raw rows collapse, one has to "win" as the canonical
record. Tie-break: prefer whichever row's `status` is `ACTIVE`, then the most recent
`last_login`, then the login *without* a `+alias` as the final fallback when
status/recency don't disambiguate — status and recency are operational signals about
which account is actually live, not a guess about naming. Grace's two rows are
identical on status/last_login, so the alias check is what actually decides it:
`grace.kim@acme.com` (not the `+admin` alias) is the canonical email on her Person
node. Both raw rows stay linked via `person_crosswalk` for provenance regardless of
which one won.

**Fields kept**: name, primary email (lowercased/trimmed), department, title,
`employeeId`, `status`, `mfaEnrolled`, `lastLogin`, resolved manager, and a derived
`kind` (`human` / `non_human` — non_human when both name fields are blank, or when
title is "Shared Mailbox"; this is inferred from the data rather than hardcoded to
specific ids). Left out: `createdAt` (used only to pick the canonical row)

### Device

**Grain**: one physical machine, merged from FleetMDM + SentryEDR records about it.

**Identity key**: serial number (normalized), when present. Two Fleet rows share
serial `C02REENROLL` (Sam's laptop was retired non-compliant, then re-enrolled) and
collapse into one device by keeping only the compliant Fleet row as the current
snapshot (today's export never has two compliant rows sharing a serial, so a plain
`WHERE is_compliant = true` filter is enough — no ranking needed beyond that; see
`DECISIONS.md` for the edge case this assumption doesn't cover). Both raw rows are
still recoverable in the UI's device lookup, found directly by serial number rather
than via a separate crosswalk table. When one side has no serial (Dana's EDR host has
`serialNumber: null`), it's joined to the existing device by normalized hostname
(`mb-dana` == Fleet's `MB-DANA`, case-insensitively). When *neither* a serial nor a
hostname match exists (the EDR-only `unknown-vm`), the device gets a synthetic key
(`hostname:unknown-vm`) since there's no real serial to identify it by.

**Conflict resolution**: asset-descriptive fields (`model`, `platform`, `osVersion`,
display name) prefer FleetMDM when both sources report the device, since Fleet is the
asset-management source of truth; EDR contributes fields Fleet doesn't have
(`lastSeen`, `firstSeen`). `isCompliant`/`lastCheckIn`/`enrollmentDate` are Fleet-only
by definition. MAC address was **not** used for anything — every hand-authored record
in this export shares the identical placeholder MAC (`AA:BB:CC:DD:EE:00`); only the
mechanically-generated filler devices have unique MACs, and those are already
identified by serial, so MAC adds no matching signal here.

**Fields kept**: `serial_number` (nullable — the synthetic `hostname:`-keyed devices
have none), `display_name`, `model` (Fleet-only, no EDR equivalent), `platform` and
`os_version` (either source can supply these, Fleet wins per the conflict-resolution
rule above), `is_compliant`/`last_check_in`/`enrollment_date` (Fleet-only fields —
EDR doesn't track MDM compliance), `last_seen`/`first_seen` (EDR-only — Fleet doesn't
track agent check-in history the same way), and `seen_in_fleet`/`seen_in_edr` — these
two booleans *are* the answer to Question 4, since coverage is a property of the
device, not a relationship. Left out: `mac_address` — see above, no matching or
display value to add.

### Group

**Grain**: one AcmeDirectory group (an access/security group people are explicitly
added to, e.g. "Engineering", "Leadership"). Straight passthrough of `groups.json`.

**Identity key**: `group_id`, straight from `groups.json` — no dedup needed, since
this is the only source that mints groups at all.

**Fields kept**: `group_id`, `name`, `description` — the entire source record kept
as-is; nothing to trim or normalize, since there's no messiness in this file (only
4 records, no duplicates, no casing issues).

**Conflict resolution**: none needed — single source, no duplicate rows, nothing to
disagree about.

### Department

**Grain**: one distinct value of `person.department`. Added after noticing `Group`
covers only 8 of 49 people (`member_of` has 9 rows total) while `department` is set  
on 46 of 49 — the near-universal org-chart categorization. 10 departments in this dataset.

**Identity key**: none exists in the source data — AcmeDirectory has no
`departments.json`, `department` is just a free-text field on the user record. Key
is a synthetic lowercase slug of the name (`Engineering` → `engineering`).

**Fields kept**: `department_id` (the synthetic slug) and `name` (the original-cased
department string, e.g. "Engineering") — that's the entire entity; no other
attributes exist for a department anywhere in the source data.

**Conflict resolution**: none needed — derived directly from the already-resolved
`person.department`, not from raw rows, so there's nothing to dedupe or disagree on.

## Relationships

### `OWNS` (Person → Device)

The one genuinely non-obvious modeling call in this project. Ownership is derived with
a precedence, recorded per-edge in a `source` column:

1. `**fleet_assignment`** — FleetMDM's `assignedUserEmail` is the authoritative MDM
  assignment; used whenever a device has a Fleet record at all (even if
   `assignedUserEmail` is null, e.g. the `SHARED-01` device — Fleet's silence on
   ownership isn't overridden by anything else).
2. `**edr_last_login`** — only consulted when a device has **no** Fleet record at all.
  SentryEDR's `lastLoginUser` becomes the ownership signal for EDR-only devices (the
   Jenkins build box, Nora's laptop), but only if that email actually resolves to a
   known person — the `unknown-vm` host's `temp.admin@acme.com` doesn't match anyone in
   AcmeDirectory, so that device stays unowned rather than inventing a person.

Devices with no resolvable owner either way (no assignment email *and* no resolvable
EDR login) are exposed through the `device_owner` view as `owner_person_id IS NULL` —
that single condition covers both flavors of Question 3 regardless of *why* the device
is unowned.

**Email/name matching** (used both to resolve `OWNS` and to check which systems a
person appears in): normalize to lowercase, then match tier-by-tier —

1. Direct match against the person's own AcmeDirectory emails (`login` + `profile.email`).
2. If no direct match: bridge through FleetMDM's own `fleet_mdm/users.json`, which
  pairs an email with a real name — look up the email there, then match *that* name
   against AcmeDirectory. This is what resolves Ivy: her IdP login is
   `ivy@contractor.io` (no employeeId, contractor), but Fleet/EDR both know her only as
   `ivy.martinez@acme.com`. No email in common — but Fleet's `users.json` has
   `ivy.martinez@acme.com` paired with `"Ivy Martinez"`, which matches her directory
   name. Fleet's light user list turns out to be exactly this: a name↔email bridge for
   the one identity whose Fleet/EDR email disagrees with its IdP login — not an
   independent ownership source in its own right.
3. Anything matching neither tier (`temp.admin@acme.com`) is left unresolved rather
  than guessed at, and the raw email is kept on the edge as a debugging hint.

### `MEMBER_OF` (Person → Group)

Means "this person is an explicit member of this AcmeDirectory access/security
group" — a direct passthrough of `group_members.json`, with the `userId` resolved
through the person dedup mapping (matters in principle for Grace, though group
membership only ever references her base account in this export). No conflict to
resolve: a person is either listed as a member or isn't, there's no competing source
with an opinion on group membership.

### `REPORTS_TO` (Person → Person)

Means "this person's direct manager is that person" — connects two `person`
rows via the same person, since a manager is just another Person, not a distinct
entity type. Sourced from `profile.managerId`, resolved through the same person
dedup mapping. Materialized as its own edge table (not just a foreign key column
on `person`) so it's queryable as a relationship in its own right, per the brief's
requirement that relationships not be "rebuilt by hand inside each question's query."

### `WORKS_IN` (Person → Department)

Means "this person's department is that department" — the same relationship
`Group`/`MEMBER_OF` represents, just for the org-chart categorization instead of an
explicit access group. Derived directly from `person.department` — no separate raw
source, no dedup step of its own, since the same string that produces the
`department` node also produces this edge in one pass. No conflict to resolve, same
reason as `Department` itself: it's computed from the one already-resolved field,
not compared across sources. 46 rows (one per person with a non-blank department; the
3 pure-automation service accounts — `svc-ci`, `svc-backup`, `jenkins-agent` — have
none, though the `reception` shared mailbox does, since its department field is set
to "Facilities").

## Flow

```
data/*.json (raw exports)
        │  ingest (Airflow task, Python) — reads JSON verbatim, source-tagged (raw_* tables)
        ▼
raw_* tables            ← original exports stay fully recoverable here
        │  transform.normalize (SQL) — flatten JSONB, normalize emails/serials/hostnames
        ▼
stg_* tables
        │  transform.nodes (SQL)     — dedupe Person (employeeId) and Device (serial/hostname),
        │                              build crosswalks + email/name matching indexes,
        │                              derive Department
        ▼
person, device, groups, department (nodes)  +  *_crosswalk, *_email_index (provenance/matching)
        │  edges (SQL)   — derive OWNS / MEMBER_OF / REPORTS_TO / WORKS_IN from the resolved nodes
        ▼
owns, member_of, reports_to, works_in  (edges)  +  device_owner (view)
        │  app/pg_queries.py   — the 4 questions + person_360/device_360 lookups
        ▼
answers (below)  +  app/ui.py (Streamlit, reads the same Postgres warehouse)
```

Everything lives in one Postgres database (`warehouse`), rebuilt from scratch by
triggering the `entity_graph_postgres_pipeline` Airflow DAG (see `README.md` /
`entity_graph/README.md`) — every stage drops and rebuilds its own tables, so re-triggering
leaves the warehouse identical. Because raw tables are never mutated and every
resolved row is reachable back to its raw source via a crosswalk table (or, for
Fleet devices, a direct serial-number lookup — see `DECISIONS.md`), any answer below
can be traced to the exact record(s) behind it — that's also what the UI's "source
records" panel reads from.

## Answers to the four questions

Output below is copied verbatim from a real run against the warehouse.

**1. Person 360** — profile + owned devices + groups + manager, for a given person.
Not a fixed list like the other three; shown here for Grace (the duplicate IdP
account) as an example — try `idp-usr-ivy` too (the contractor domain mismatch), or
use the UI's Person lookup tab, which also shows source records and the full graph
neighborhood.

```sql
SELECT person_id, full_name, primary_email, department, title, status, kind, manager_person_id
FROM person WHERE person_id = 'idp-usr-grace';
```

```
 person_id     | full_name | primary_email       | department  | title           | status | kind  | manager_person_id
 idp-usr-grace | Grace Kim | grace.kim@acme.com  | Engineering | VP Engineering  | ACTIVE | human | idp-usr-frank
```

**2. Offboarding gaps** — devices Fleet still assigns to someone `SUSPENDED` or
`DEPROVISIONED`:

```sql
SELECT
    p.person_id, p.full_name, p.status,
    d.device_id, d.display_name, d.serial_number, d.is_compliant, d.last_check_in
FROM owns o
JOIN person p ON p.person_id = o.person_id
JOIN device d ON d.device_id = o.device_id
WHERE o.source = 'fleet_assignment'
  AND p.status IN ('SUSPENDED', 'DEPROVISIONED')
ORDER BY p.full_name, d.device_id;
```

```
 person_id     | full_name  | status        | device_id | display_name | serial_number | is_compliant | last_check_in
 idp-usr-kevin | Kevin Park | DEPROVISIONED | C02KEVIN1 | MB-Kevin     | C02KEVIN1     | t            | 2026-07-01 10:00:00+00
```

One hit: Kevin's laptop is still Fleet-assigned to him, still checking in, a month
after he was deprovisioned. (Nora is `SUSPENDED` with EDR activity but no Fleet
assignment — see `DECISIONS.md` for why she's called out separately rather than folded
into this answer.)

**3. Shadow & unowned devices** — devices with no resolvable owner at all:

```sql
SELECT
    d.device_id, d.display_name, d.serial_number, d.platform,
    d.seen_in_fleet, d.seen_in_edr,
    dvo.raw_owner_email, dvo.match_tier
FROM device d
JOIN device_owner dvo ON dvo.device_id = d.device_id
WHERE dvo.owner_person_id IS NULL
ORDER BY d.device_id;
```

```
 device_id           | display_name | serial_number | platform | seen_in_fleet | seen_in_edr | raw_owner_email     | match_tier
 C02NOOWNER          | SHARED-01    | C02NOOWNER    | macOS    | t             | t           |                     |
 hostname:unknown-vm | unknown-vm   |               | Windows  | f             | t           | temp.admin@acme.com | unresolved
```

Two hits, and they're genuinely different flavors: `SHARED-01` is a legitimate shared
device with no assignment on either side; `unknown-vm` *has* a login user according to
EDR, but that user doesn't correspond to any AcmeDirectory record — a real shadow IT
case.

**4. Monitoring & management coverage** — devices known to only one system:

```sql
SELECT
    device_id, display_name, serial_number, platform,
    seen_in_fleet, seen_in_edr,
    CASE
        WHEN seen_in_fleet AND NOT seen_in_edr THEN 'fleet_only'
        WHEN seen_in_edr AND NOT seen_in_fleet THEN 'edr_only'
    END AS gap
FROM device
WHERE seen_in_fleet != seen_in_edr
ORDER BY gap, device_id;
```

```
 device_id           | display_name    | serial_number | platform | seen_in_fleet | seen_in_edr | gap
 C02BUILD01          | build-runner-01 | C02BUILD01    | Linux    | f             | t           | edr_only
 C02NORA1            | mb-nora         | C02NORA1      | macOS    | f             | t           | edr_only
 hostname:unknown-vm | unknown-vm      |               | Windows  | f             | t           | edr_only
 C02BENIPAD          | iPad            | C02BENIPAD    | iPadOS   | t             | f           | fleet_only
 C02CHLIPAD          | iPad            | C02CHLIPAD    | iPadOS   | t             | f           | fleet_only
```

Five hits. The `fleet_only` pair (both iPads) has a plausible benign explanation —
SentryEDR likely doesn't run on iPadOS at all, so this may be an inherent platform
limitation rather than a monitoring gap to chase. The three `edr_only` hits are more
actionable: a Linux build box tied to the Jenkins service account, and two laptops
never enrolled in Fleet at all.