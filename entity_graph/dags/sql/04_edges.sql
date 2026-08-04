-- OWNS: Fleet's assignedUserEmail is authoritative whenever a device has any
-- Fleet record at all; SentryEDR's lastLoginUser is only consulted as a
-- fallback for devices Fleet never enrolled (Nora's laptop, the Jenkins
-- build box) — and only kept if it actually resolves to a known person.
DROP TABLE IF EXISTS owns CASCADE;
CREATE TABLE owns AS
WITH candidate AS (
    SELECT
        d.device_id,
        CASE WHEN d.seen_in_fleet THEN fdc.assigned_email_norm
             ELSE ehc.last_login_user_norm END AS owner_email,
        CASE WHEN d.seen_in_fleet THEN 'fleet_assignment'
             ELSE 'edr_last_login' END AS source
    FROM device d
    LEFT JOIN fleet_device_current fdc ON fdc.device_id = d.device_id
    LEFT JOIN edr_host_current ehc ON ehc.device_id = d.device_id
)
SELECT
    c.device_id,
    r.person_id,
    c.source,
    c.owner_email AS raw_owner_email,
    COALESCE(r.match_tier, 'unresolved') AS match_tier
FROM candidate c
LEFT JOIN external_email_resolution r ON r.email = c.owner_email
WHERE c.owner_email IS NOT NULL;

-- Covers "no owner" as a single IS NULL check regardless of whether that's
-- because no assignment/login email exists at all, or one exists but
-- resolves to nobody (temp.admin@acme.com on the unknown-vm shadow host).
DROP VIEW IF EXISTS device_owner;
CREATE VIEW device_owner AS
SELECT
    d.device_id,
    o.person_id AS owner_person_id,
    o.source AS owner_source,
    o.raw_owner_email,
    o.match_tier
FROM device d
LEFT JOIN owns o ON o.device_id = d.device_id;

DROP TABLE IF EXISTS member_of CASCADE;
CREATE TABLE member_of AS
SELECT pc.person_id, gm.group_id
FROM stg_directory_group_members gm
JOIN person_crosswalk pc ON pc.raw_person_id = gm.user_id;

-- WORKS_IN: Person -> Department. No separate raw source or dedup needed —
-- the same person.department string that produced the department node also
-- produces this edge.
DROP TABLE IF EXISTS works_in CASCADE;
CREATE TABLE works_in AS
SELECT person_id, LOWER(department) AS department_id
FROM person
WHERE department IS NOT NULL;

DROP TABLE IF EXISTS reports_to CASCADE;
CREATE TABLE reports_to AS
SELECT person_id, manager_person_id
FROM person
WHERE manager_person_id IS NOT NULL;
