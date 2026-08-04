# Graph connections

Every entity type and relationship type in the graph, each shown with one real
example from the resolved data. Full detail on each entity/edge (grain, identity
key, conflict resolution) is in `DATA_MODEL.md`.

`Department`/`WORKS_IN` were added after noticing department (46 of 49 people) is a
far less sparse, more universal grouping than AcmeDirectory's explicit `Group`
(8 of 49), yet wasn't a node.

```mermaid
flowchart LR
    classDef person fill:#e0f2fe,stroke:#0369a1,color:#0c4a6e;
    classDef device fill:#fef9c3,stroke:#a16207,color:#713f12;
    classDef group fill:#dcfce7,stroke:#15803d,color:#14532d;
    classDef dept fill:#ede9fe,stroke:#6d28d9,color:#4c1d95;

    Frank["Person<br/>e.g. Frank Owens (manager)"]:::person
    Grace["Person<br/>e.g. Grace Kim"]:::person
    MBGrace[["Device<br/>e.g. MB-Grace"]]:::device
    Eng(("Group<br/>e.g. Engineering")):::group
    EngDept(["Department<br/>e.g. Engineering"]):::dept

    Grace -->|REPORTS_TO| Frank
    Grace ==>|OWNS| MBGrace
    Grace -.->|MEMBER_OF| Eng
    Grace ==>|WORKS_IN| EngDept
```

- **Person** — one real-world identity (human or non-human/service). 49 in this dataset.
- **Device** — one physical machine. 46 in this dataset.
- **Group** — one AcmeDirectory group. 4 in this dataset.
- **Department** — one distinct value of `person.department`. 10 in this dataset;
  no source id, so `department_id` is a synthetic lowercase slug.
- **REPORTS_TO** — Person → Person (manager), from `profile.managerId`.
- **OWNS** — Person → Device, resolved from FleetMDM assignment first, SentryEDR
  last-login only as a fallback (see `DATA_MODEL.md` for the precedence rule).
- **MEMBER_OF** — Person → Group, from `group_members.json`.
- **WORKS_IN** — Person → Department, straight from `person.department` (no
  separate raw source or dedup — the same string that produced the `department`
  node also produces this edge).
