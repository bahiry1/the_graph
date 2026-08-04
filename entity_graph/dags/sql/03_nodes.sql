-- `groups` is a reserved word in Postgres (window-frame GROUPS mode), so it's
-- double-quoted everywhere it's referenced as a table name. Passthrough — no
-- dedup needed, unlike Person/Device below.
DROP TABLE IF EXISTS "groups" CASCADE;
CREATE TABLE "groups" AS
SELECT group_id, name, description
FROM stg_directory_groups;

-- Person dedup: collapse rows sharing an employeeId (e.g. Grace's base +
-- "+admin" alias) to one canonical person_id. Tie-break: prefer whichever
-- row's account status is most "alive" (ACTIVE )
-- an operational signal, not a guess about naming), then the most recent
-- last_login, then the login without a "+alias" as the final fallback when
-- status and recency don't disambiguate (as with Grace's two rows here, which
-- share identical status/last_login and only differ by the alias).

DROP TABLE IF EXISTS person_crosswalk CASCADE;
CREATE TABLE person_crosswalk AS
WITH keyed AS (
    SELECT *, COALESCE(employee_id, id) AS dedup_key
    FROM stg_directory_users
),
ranked AS (
    SELECT *,
        ROW_NUMBER() OVER (
            PARTITION BY dedup_key
            ORDER BY
                CASE status
                    WHEN 'ACTIVE' THEN 0
                    ELSE 1
                END ASC,
                last_login DESC,
                (login_norm LIKE '%+%') ASC,
                id ASC
        ) AS rn
    FROM keyed
),
canonical AS (
    SELECT dedup_key, id AS person_id FROM ranked WHERE rn = 1
)
SELECT k.id AS raw_person_id, c.person_id
FROM keyed k
JOIN canonical c USING (dedup_key);

DROP TABLE IF EXISTS person CASCADE;
CREATE TABLE person AS
SELECT
    u.id AS person_id,
    u.full_name,
    u.first_name,
    u.last_name,
    u.email_norm AS primary_email,
    u.department,
    u.title,
    u.employee_id,
    u.status,
    u.mfa_enrolled,
    u.last_login,
    u.kind,
    mgr_cw.person_id AS manager_person_id,
    src_count.source_record_count
FROM stg_directory_users u
JOIN person_crosswalk self_cw
    ON self_cw.raw_person_id = u.id AND self_cw.person_id = u.id
LEFT JOIN person_crosswalk mgr_cw
    ON mgr_cw.raw_person_id = u.manager_raw_id
JOIN (
    SELECT person_id, COUNT(*) AS source_record_count
    FROM person_crosswalk
    GROUP BY person_id
) src_count ON src_count.person_id = u.id;

-- DEPARTMENT: one row per distinct department. Not an explicit AcmeDirectory
-- entity the way Group is (no departments.json, no department_members) —
-- it's a free-text field on the user record — but it's the org-chart
-- categorization that actually covers 45 of 49 people, versus Group's 8 of
-- 49, so it earns a node the same way Group did. department_id is a
-- synthetic lowercase slug since the source data has no id for it.
DROP TABLE IF EXISTS department CASCADE;
CREATE TABLE department AS
SELECT DISTINCT
    LOWER(department) AS department_id,
    department AS name
FROM person
WHERE department IS NOT NULL;

DROP TABLE IF EXISTS person_email_index CASCADE;
CREATE TABLE person_email_index AS
SELECT DISTINCT pc.person_id, u.login_norm AS email
FROM stg_directory_users u
JOIN person_crosswalk pc ON pc.raw_person_id = u.id
WHERE u.login_norm IS NOT NULL
UNION
SELECT DISTINCT pc.person_id, u.email_norm AS email
FROM stg_directory_users u
JOIN person_crosswalk pc ON pc.raw_person_id = u.id
WHERE u.email_norm IS NOT NULL;

DROP TABLE IF EXISTS person_name_index CASCADE;
CREATE TABLE person_name_index AS
SELECT DISTINCT pc.person_id, u.full_name_norm AS full_name
FROM stg_directory_users u
JOIN person_crosswalk pc ON pc.raw_person_id = u.id
WHERE u.full_name_norm IS NOT NULL;

-- Two-tier resolution for every external email reference (Fleet
-- assignedUserEmail, EDR lastLoginUser): (1) direct match against a
-- person's own AcmeDirectory emails, (2) bridge through FleetMDM's
-- users.json (email + real name) when no direct match exists — this is
-- what resolves Ivy's contractor mismatch. Anything matching neither tier
-- stays unresolved rather than guessed at.
DROP TABLE IF EXISTS external_email_resolution CASCADE;
CREATE TABLE external_email_resolution AS
WITH refs AS (
    SELECT DISTINCT assigned_email_norm AS email
    FROM stg_fleet_devices WHERE assigned_email_norm IS NOT NULL
    UNION
    SELECT DISTINCT last_login_user_norm AS email
    FROM stg_edr_hosts WHERE last_login_user_norm IS NOT NULL
),
tier1 AS (
    SELECT r.email, pei.person_id, 'direct_email' AS match_tier
    FROM refs r
    JOIN person_email_index pei ON pei.email = r.email
),
tier2 AS (
    SELECT r.email, pni.person_id, 'fleet_name_bridge' AS match_tier
    FROM refs r
    JOIN stg_fleet_users fu ON fu.email_norm = r.email
    JOIN person_name_index pni ON pni.full_name = fu.full_name_norm
    WHERE r.email NOT IN (SELECT email FROM tier1)
),
resolved AS (
    SELECT * FROM tier1
    UNION ALL
    SELECT * FROM tier2
)
SELECT r.email, res.person_id, COALESCE(res.match_tier, 'unresolved') AS match_tier
FROM refs r
LEFT JOIN resolved res ON res.email = r.email;


DROP TABLE IF EXISTS fleet_device_current CASCADE;
CREATE TABLE fleet_device_current AS
SELECT
    f.serial_norm AS device_id,
    f.id AS raw_fleet_id,
    f.device_name,
    f.device_name_norm,
    f.model,
    f.platform AS fleet_platform,
    f.os_version AS fleet_os_version,
    f.assigned_email_norm,
    f.is_compliant,
    f.last_check_in,
    f.enrollment_date
FROM stg_fleet_devices f
WHERE f.is_compliant = true;

-- EDR rows with no serial (Dana) join to an existing Fleet device by
-- normalized hostname; if that also fails (the unknown-vm shadow host), a
-- synthetic hostname-based key stands in for the missing serial.
DROP TABLE IF EXISTS device_edr_crosswalk CASCADE;
CREATE TABLE device_edr_crosswalk AS
SELECT
    e.agent_id AS raw_edr_id,
    COALESCE(
        e.serial_norm,
        (SELECT fc.device_id FROM fleet_device_current fc
         WHERE fc.device_name_norm = e.hostname_norm),
        'hostname:' || e.hostname_norm
    ) AS device_id
FROM stg_edr_hosts e;

DROP TABLE IF EXISTS edr_host_current CASCADE;
CREATE TABLE edr_host_current AS
WITH joined AS (
    SELECT e.*, cw.device_id,
        ROW_NUMBER() OVER (PARTITION BY cw.device_id ORDER BY e.last_seen DESC) AS rn
    FROM stg_edr_hosts e
    JOIN device_edr_crosswalk cw ON cw.raw_edr_id = e.agent_id
)
SELECT
    device_id,
    agent_id AS raw_edr_id,
    hostname,
    hostname_norm,
    mac_address,
    platform AS edr_platform,
    os_version AS edr_os_version,
    last_login_user_norm,
    last_seen,
    first_seen
FROM joined
WHERE rn = 1;

-- Device
DROP TABLE IF EXISTS device CASCADE;
CREATE TABLE device AS
WITH all_ids AS (
    SELECT device_id FROM fleet_device_current
    UNION
    SELECT device_id FROM edr_host_current
)
SELECT
    a.device_id,
    CASE WHEN a.device_id LIKE 'hostname:%' THEN NULL ELSE a.device_id END AS serial_number,
    (f.device_id IS NOT NULL) AS seen_in_fleet,
    (e.device_id IS NOT NULL) AS seen_in_edr,
    COALESCE(f.device_name, e.hostname) AS display_name,
    f.model,
    COALESCE(f.fleet_platform, e.edr_platform) AS platform,
    COALESCE(f.fleet_os_version, e.edr_os_version) AS os_version,
    f.is_compliant,
    f.last_check_in,
    f.enrollment_date,
    e.last_seen,
    e.first_seen
FROM all_ids a
LEFT JOIN fleet_device_current f ON f.device_id = a.device_id
LEFT JOIN edr_host_current e ON e.device_id = a.device_id;
