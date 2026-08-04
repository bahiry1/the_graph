# Decisions, conflicts, trade-offs, gaps

This file collects the judgment calls that didn't fit neatly into `DATA_MODEL.md`,
plus known limitations and what I'd do next with more time.

## Judgment calls

**Service accounts/shared mailboxes are a `kind` flag on Person, not a separate
entity.** `svc-ci`, `svc-backup`, `jenkins-agent`, and `reception` behave identically to
human people for every relationship in this model (they can own devices, show up in
group membership, have a manager) — a second entity type would mean duplicating all
that plumbing for no behavioral difference. A flag is enough to filter them out of
analyses where "real employee" matters (e.g. you could argue Q2 should be
human-only — in this dataset it doesn't change the answer, since Kevin is human, but
I'd revisit this if the flag ever needed to gate a query result).

**Grace's duplicate account tie-break (status, then recency, then `+alias` as the
final fallback)** — status (`ACTIVE` wins) and most-recent `last_login` are real
operational signals about which account is actually live, so they're checked first;
the `+alias` check only matters when those tie, which is exactly Grace's case (both
her rows are `ACTIVE` with identical `last_login`). Even then it's still a guess at
intent, not a certainty — I don't actually know whether `grace.kim@acme.com` or
`grace.kim+admin@acme.com` is "more canonical" from Acme's point of view, I picked
the non-alias address because `+admin` reads like a provisioned secondary account.
Both raw rows are preserved in `person_crosswalk` regardless, so this choice only
affects which email is *displayed* as primary, not whether Grace is correctly
recognized as one person.

**Ivy's contractor domain mismatch is resolved via FleetMDM's `users.json` as a
name↔email bridge**, not via any fuzzy string matching invented for this exercise.
That bridge only exists for identities where Fleet/EDR's email disagrees with the IdP
login — in this dataset, only Ivy. If a future export had a *different* domain
mismatch with no matching Fleet `users.json` row, it would stay unresolved rather than
being force-matched by name similarity — I'd rather show an honest gap than a
speculative match.

`**OWNS` precedence (Fleet assignment first, EDR last-login only when Fleet has no
record at all)** treats Fleet as authoritative for ownership and EDR as a fallback
signal, not a competing one. This is why Nora and the Jenkins build box get a resolved
owner via EDR (no Fleet record exists at all for either), while `unknown-vm`'s
`temp.admin@acme.com` — which matches no directory record — stays unowned instead of
minting a phantom person.

**Q2 (offboarding gaps) is scored strictly on `fleet_assignment` edges.** Nora is
`SUSPENDED` and has an active EDR-derived login, but no Fleet-assigned device — so she
doesn't appear in the Q2 answer. I considered treating any resolved ownership
(including `edr_last_login`) as "assigned" for Q2, but that would conflate two
different signals: Fleet assignment is a deliberate administrative record ("this
person has this laptop"), while an EDR last-login is just observed activity. Blurring
them would make Q2 answer a question it wasn't asked. Instead: **Nora is a related but
distinct finding** — a suspended employee whose laptop is still showing login activity
according to EDR, even though MDM never formally assigned her one. Worth a look from
whoever owns offboarding, just not through the same query as Kevin's case.

**The two iPads (`fleet_only` in Q4) likely reflect a platform limitation, not a
monitoring gap** — SentryEDR agents plausibly don't run on iPadOS at all, so "coverage
gap" may overstate the actionability of that finding compared to the Linux build box
and the two EDR-only laptops. I flagged this in `DATA_MODEL.md` rather than filtering
it out, since I can't confirm the platform-support claim from the data alone.

## Known gaps / what I'd do with more time

- **No automated tests.** Verification was manual SQL spot-checks against every  
messy case I found, plus running the pipeline twice to confirm idempotency. 
- **Fleet device dedup is a plain compliance filter, not a ranked tiebreak** — a  
serial collapses to whichever row has `is_compliant = true` (today's export never has  
two compliant rows sharing a serial, so this never needs to pick between them). If a  
future export ever does have two compliant rows for one serial, this would produce  
two rows for one `device_id` rather than one — worth adding back a `last_check_in`  
tiebreak if that stops being true. Also: a serial whose *every* row is non-compliant  
would disappear from the device entirely rather than surface as a non-compliant  
device — verified against today's export that this doesn't happen, but it's an  
assumption baked into the filter, not a guarantee.
- **Name-based matching is narrow by design** (exact normalized full-name match  
against a Fleet-provided bridge), which is precise but not robust to typos or  
nicknames. It was enough for this dataset's one contractor case; a larger real  
export would probably need fuzzy matching with a confidence score surfaced in the  
UI, not a binary resolved/unresolved.
- `**reports_to` cycles/orphans aren't validated** — I trust `managerId` as given.  
A real pipeline would assert the manager graph is acyclic and that every  
`managerId` resolves to a known person.
- **The `hostname:` synthetic device key** for serial-less, hostname-unmatched EDR
hosts is a minimal fallback (there was exactly one such case, `unknown-vm`). It
works but doesn't have a real-world identity behind it the way a serial number does —
worth a more principled fallback key (e.g. a hash of available attributes) if this
pattern showed up more than once.

