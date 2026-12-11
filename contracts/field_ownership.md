# Field ownership - FROZEN v1 (G3, 2026-12-11)

Change policy: see `schema.md` (additive = minor, breaking = new major + migration).

Three kinds of fields. The kind decides who may change a value and where it lives.

| Kind | Examples | Stored in | Who changes it | In the app |
|---|---|---|---|---|
| **Portal** | acronym, title, status, call, topic, dates, amounts, partners | `proposals`, `projects`, `*_partners` | only the sync import (from the EU portal) | read-only, never editable, never in a changeset |
| **User** | `pi` and every field created with `define_field` (notes, priority, ...); types text, number, date, bool, choice, user (a user name) | `field_definitions` + `entity_field_values` (`owner = 'user'`) | every user, via `set_value` changesets; dropdown values via `add_choices` (v1.2); the operator may predefine fields and choices with `portal-sync fields apply` | editable (typed input), conflict check by `value_version` |
| **Computed** | "PI missing", partner counts, days to deadline, display-only derived columns | nowhere (never in the snapshot) | nobody; recomputed locally | read-only; may be exported |

Rules
1. A portal value is never overwritten by a user value and vice versa; a user cannot create a
   field with the key of a portal column (ingest rejects it; keys exist per entity type).
2. **Match keys** (`is_match_key = 1`, first `pi`) are user fields: editable by every user, used
   by the matcher. They are predefined by migration `0005` (`pi` for proposals and projects) and
   cannot be archived. Changing a match key can create or supersede match candidates.
3. Any user may define new fields (plan D13); the field becomes active when the operator
   ingests the changeset. Only the operator can remove one; users can `archive_field` (hides,
   keeps values).
4. Merging records (accepted `same_proposal`/`duplicate`): user values move to the survivor;
   if both have a value for the same field the survivor's is kept, the other goes to
   `edit_log` and is surfaced as a conflict. Portal values stay on their own records.
5. **Team fields (v1.3, plan D18):** a user field with `team_key` set belongs to a team; only the
   members of that team (`team_members`) can change its values (`set_value`), dropdown values
   (`add_choices`) or archive it, and define a field for the team; ingest answers anything else
   with a conflict. Fields without `team_key` (global, e.g. `pi`) stay open to everyone. Teams
   are visible to everybody and **not access control**: the author is a self-declared name.
   **Personal fields (v1.4, B9a):** a user field with `owner_user` set is a personal field of its
   creator; only the creator (compared like a team member) can change its values, dropdown values
   or archive it; ingest answers anyone else (also a member of the creator's team) with a conflict.
   Mutually exclusive with a team. The same limits apply: visible to everybody in the snapshot, the
   author is a self-declared name, **not privacy**.
6. The app writes nothing except changesets to `inbox/<user>/`; it never modifies the snapshot.
7. Computed fields must never be written back as user values by the app or by exports re-import.
