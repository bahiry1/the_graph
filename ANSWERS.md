# Answers to the four questions

Each answer shows the actual Postgres query against the resolved graph (`entity_graph/`)
and its real output — copied verbatim from a run against the warehouse. See
`DATA_MODEL.md` for why each entity/edge is defined the way it is, and `DECISIONS.md`
for the judgment calls behind specific results below.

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
