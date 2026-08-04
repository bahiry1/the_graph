-- Normalize stage: Postgres port of src/normalize.py.
-- Still 1:1 with the raw rows (no dedup here) — flattens JSONB `profile`,
-- normalizes join keys, derives `kind`. Postgres has no CREATE OR REPLACE
-- TABLE, so each stage drops and rebuilds for idempotency.

DROP TABLE IF EXISTS stg_directory_users CASCADE;
CREATE TABLE stg_directory_users AS
SELECT
    id,
    login,
    LOWER(TRIM(login)) AS login_norm,
    profile->>'email' AS email,
    LOWER(TRIM(profile->>'email')) AS email_norm,
    profile->>'firstName' AS first_name,
    profile->>'lastName' AS last_name,
    TRIM(BOTH FROM (profile->>'firstName') || ' ' || (profile->>'lastName')) AS full_name,
    NULLIF(
        LOWER(TRIM(BOTH FROM regexp_replace((profile->>'firstName') || ' ' || (profile->>'lastName'), '\s+', ' ', 'g'))),
        ''
    ) AS full_name_norm,
    NULLIF(profile->>'department', '') AS department,
    NULLIF(profile->>'title', '') AS title,
    profile->>'employeeId' AS employee_id,
    profile->>'managerId' AS manager_raw_id,
    status,
    mfa_enrolled,
    last_login,
    created_at,
    CASE
        WHEN (profile->>'firstName') = '' AND (profile->>'lastName') = ''
        OR (profile->>'employeeId' IS NULL AND profile->>'managerId' IS NULL) THEN 'non_human'
        ELSE 'human'
    END AS kind
FROM raw_directory_users;

DROP TABLE IF EXISTS stg_directory_groups CASCADE;
CREATE TABLE stg_directory_groups AS
SELECT id AS group_id, name, description
FROM raw_directory_groups;

DROP TABLE IF EXISTS stg_directory_group_members CASCADE;
CREATE TABLE stg_directory_group_members AS
SELECT group_id, user_id
FROM raw_directory_group_members;

DROP TABLE IF EXISTS stg_fleet_devices CASCADE;
CREATE TABLE stg_fleet_devices AS
SELECT
    id,
    NULLIF(UPPER(TRIM(serial_number)), '') AS serial_norm,
    device_name,
    NULLIF(LOWER(TRIM(device_name)), '') AS device_name_norm,
    model,
    platform,
    os_version,
    assigned_user_email AS assigned_email,
    NULLIF(LOWER(TRIM(assigned_user_email)), '') AS assigned_email_norm,
    is_compliant,
    last_check_in,
    enrollment_date
FROM raw_fleet_devices;

DROP TABLE IF EXISTS stg_fleet_users CASCADE;
CREATE TABLE stg_fleet_users AS
SELECT
    id,
    NULLIF(LOWER(TRIM(email)), '') AS email_norm,
    full_name,
    NULLIF(LOWER(TRIM(regexp_replace(full_name, '\s+', ' ', 'g'))), '') AS full_name_norm
FROM raw_fleet_users;

DROP TABLE IF EXISTS stg_edr_hosts CASCADE;
CREATE TABLE stg_edr_hosts AS
SELECT
    agent_id,
    hostname,
    NULLIF(LOWER(TRIM(hostname)), '') AS hostname_norm,
    NULLIF(UPPER(TRIM(serial_number)), '') AS serial_norm,
    mac_address,
    platform,
    os_version,
    last_login_user,
    NULLIF(LOWER(TRIM(last_login_user)), '') AS last_login_user_norm,
    last_seen,
    first_seen
FROM raw_edr_hosts;
