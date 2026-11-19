# Specifications: design

**Status:** proposal for review. Nothing here is built yet. Decisions marked **Decision needed** are open (see the end).

## 1. What we're building

A **specification** describes how programmers must build one NONMEM analysis dataset from source data (SDTM, ADaM or external files): which records it has, which variables, how each variable is derived, and how missing data, BLQ values and exclusions are handled. People create a spec from a template, edit it, send it for review, and approve it. Every approved state is kept as a numbered version.

The app never sees source data: sources are described by name and location only.

## 2. Concepts

| Concept | Meaning |
| --- | --- |
| **Spec** | One dataset specification, e.g. "PopPK dataset for ABC-101". Belongs to a workspace (today: the creator's personal workspace). |
| **Version** | A numbered state of a spec's content (v1, v2…). Exactly one version is the working **draft** at a time; earlier versions are frozen history. |
| **Content** | Everything inside a version: general info, sources, dataset definition, variables, derivations, codelists… Stored as one validated document. |
| **Profile** | The dataset standard a spec follows. Only `nonmem` exists now; ADaM/SDTM profiles can be added later without changing the core. |
| **Template** | A starting content for a profile, e.g. "NONMEM PopPK" (pre-filled variables and derivations) or "Blank". |
| **Library** | Standard variables (with label, type, units, role and default derivation) people can add to a spec. |
| **Member** | A user's role on a spec: owner, editor, reviewer or viewer (already defined in `SPEC_ROLE_PERMISSIONS`). |

## 3. Version lifecycle

```
            edit (autosave)            submit                 approve
  ┌────────┐ ───────────────► ┌───────┐ ─────► ┌───────────┐ ──────► ┌──────────┐
  │ (new)  │                  │ draft │        │ in_review │         │ approved │
  └────────┘                  └───────┘        └───────────┘         └──────────┘
                                  ▲                  │ request changes      │
                                  │                  ▼                      │ edit again
                                  │         ┌───────────────────┐           │
                                  └─────────│ changes_requested │◄──────────┘ (new draft = v+1)
                                  new draft └───────────────────┘
```

- **draft**: editable by owner and editors. Saved continuously (autosave); no new version per save.
- **in_review**: frozen. Reviewers comment and give a verdict (approve / request changes).
- **approved**: frozen for good. Programmers build from it.
- **changes_requested**: frozen; the owner or an editor starts the next draft from it.
- Editing after `approved` or `changes_requested` creates a **new draft version (v+1)** copied from the latest version. Old versions are never modified, so any two can be compared.

These states use the existing status colours: Draft (slate), In review (amber), Approved (green), Changes requested (red).

## 4. Data model

Relational tables for what we list, filter and secure; one JSONB document for the content of each version.

```mermaid
erDiagram
  workspaces ||--o{ specs : owns
  specs ||--o{ spec_versions : has
  specs ||--o{ spec_members : "shared with"
  users ||--o{ spec_members : "is member"
  spec_templates ||--o{ specs : "created from"

  specs {
    uuid id PK
    uuid workspace_id FK
    string title
    string profile "nonmem"
    uuid template_id FK "nullable"
    int current_version "number of the latest version"
    string current_status "status of the latest version (for lists)"
    uuid created_by_id FK
    timestamptz created_at
    timestamptz updated_at
    timestamptz deleted_at "soft delete"
  }
  spec_versions {
    uuid id PK
    uuid spec_id FK
    int number "1, 2, 3… unique per spec"
    string status "draft | in_review | approved | changes_requested"
    jsonb content "validated SpecContent"
    int revision "increments on every draft save (conflict detection)"
    int schema_version "content format version"
    string change_note "what changed, set on submit"
    uuid created_by_id FK
    uuid updated_by_id FK
    uuid submitted_by_id FK
    uuid approved_by_id FK
    timestamptz created_at
    timestamptz updated_at
    timestamptz submitted_at
    timestamptz decided_at
  }
  spec_members {
    uuid spec_id PK
    uuid user_id PK
    string role "owner | editor | reviewer | viewer"
    uuid added_by_id FK
    timestamptz created_at
  }
  spec_templates {
    uuid id PK
    string profile
    string key "nonmem-poppk, nonmem-blank"
    string name
    string description
    jsonb content "starter SpecContent"
    bool is_system
  }
  library_variables {
    uuid id PK
    string profile
    string name "e.g. CRCL"
    string label
    string type "Num | Char"
    string units
    string role "NONMEM role"
    text default_derivation
    string category "identifier, time, dosing, covariate, flag…"
  }
```

Why JSONB for content:
- A version is read, saved, compared and exported **as a whole**. One document makes saves atomic and version comparison simple.
- Configurable columns add fields at runtime; a document holds them without database migrations.
- The content is still **strictly validated** by a Pydantic model on every save, so it's never free-form.
- Searching across specs ("how did we derive ATFD before?") uses PostgreSQL JSONB queries with an index, added when that feature comes.

Access rules:
- The creator is added as **owner** in `spec_members`.
- Every spec query goes through one helper: "spec with this user's role, or **404**" (never 403, so specs you can't access look like they don't exist).
- Allowed actions come from the existing `SPEC_ROLE_PERMISSIONS` table.

## 5. Content format (NONMEM profile, schema version 1)

Field names below are the JSON (camelCase) form. Every list item has a stable `id` (UUID) so the editor, comments and version comparison can refer to it even after reordering.

```jsonc
{
  "general": {
    "analysisType": "poppk",               // poppk | pkpd | er | other
    "compound": "ABC-101",
    "studies": ["ABC-101-001", "ABC-101-002"],
    "purpose": "Population PK model development",
    "population": "Adults with ...",
    "analytes": ["ABC-101", "M1 metabolite"],
    "plannedModel": "Two-compartment, first-order absorption"
  },
  "dataset": {
    "name": "adppk",
    "label": "Population PK analysis dataset",
    "format": "csv",                        // csv | xpt
    "recordUnit": "One record per dose or PK sample per subject",
    "inclusionCriteria": "...",
    "exclusionCriteria": "...",
    "sortKeys": ["STUDYID", "USUBJID", "AFRLT", "EVID"],
    "uniqueKeys": ["USUBJID", "AFRLT", "EVID", "CMT"]
  },
  "sources": [
    { "id": "…", "standard": "sdtm", "domain": "PC", "description": "PK concentrations",
      "location": "/studies/abc101/sdtm/pc.xpt", "dataCut": "2026-10-01", "testCodes": ["ABC101"] }
  ],
  "columns": [                              // the variable table's columns, in display order
    { "key": "name", "label": "Variable", "kind": "core" },
    { "key": "rounding", "label": "Rounding", "kind": "template", "type": "text" },
    { "key": "reviewerNote", "label": "Reviewer note", "kind": "custom", "type": "longText", "showIn": ["excel"] }
  ],
  "variables": [
    {
      "id": "…",
      "name": "DV", "label": "Dependent variable", "type": "Num", "units": "ng/mL",
      "role": "DV",                         // NONMEM role (below)
      "sources": [{ "sourceId": "…", "variables": ["PCSTRESN"] }],
      "derivation": "PCSTRESN for observation records; missing for dose records",
      "codelistId": null, "missingValue": ".", "nonmemInput": "keep",   // keep | drop
      "custom": { "rounding": "3 significant digits" }               // values of template/custom columns
    }
  ],
  "recordConstruction": {
    "dose":        { "source": "EX", "rules": "One record per administration; EVID=1, AMT=EXDOSE…" },
    "observation": { "source": "PC", "rules": "One record per sample; EVID=0, MDV=0 unless BLQ…" },
    "other":       [],
    "ordering":    "Within subject by time; dose before sample at the same time"
  },
  "time":          { "reference": "First dose", "rules": "…", "partialDates": "…" },
  "concentrations": { "blqMethod": "M3", "lloq": "0.1 ng/mL", "outliers": "…" },
  "covariates":    [{ "id": "…", "variable": "WTBL", "timeVarying": false, "source": "VS", "testCode": "WEIGHT", "window": "Last value before first dose", "imputation": "Median of study" }],
  "derivations":   [{ "id": "…", "title": "Actual time since first dose (AFRLT)", "algorithm": "…" }],
  "flags":         [{ "id": "…", "variable": "EXCLF", "description": "Exclusion flag", "values": "0 = included, 1 = excluded" }],
  "codelists":     [{ "id": "…", "name": "CMT", "items": [{ "code": "1", "decode": "Depot" }, { "code": "2", "decode": "Central" }] }],
  "missingData":   "…",
  "programmingNotes": "…"
}
```

**NONMEM roles** for variables: `ID`, `TIME`, `DV`, `MDV`, `EVID`, `AMT`, `RATE`, `CMT`, `SS`, `II`, `ADDL`, `LLOQ`, `BLQ`, `covariate`, `flag`, `identifier`, `other`.

**Columns:**
- **Core** columns are fixed fields of every variable (name, label, type, units, role, sources, derivation, codelist, missing value, NONMEM input). App logic (consistency hints, `$INPUT` export) uses only these.
- **Template** columns come with the template (e.g. Rounding).
- **Custom** columns are added per spec by its editors. Their values live in each variable's `custom` object; they never drive logic, so adding one can't break anything.

## 6. Consistency hints

The backend checks each saved draft against NONMEM-profile rules and returns **hints** with the version. They are warnings: they never block saving or submitting. Examples:

| Hint | Rule |
| --- | --- |
| Missing required variable | No variable with role `ID`, `TIME` or `DV` |
| Paired variables | `EVID` without `MDV`; `ADDL` without `II`; `SS` without `II` |
| Name too long | Variable name over 8 characters (SAS transport/XPT limit) when format is `xpt` |
| Duplicates | Two variables with the same name |
| Character data passed to NONMEM | A `Char` variable with NONMEM input `keep` (NONMEM reads numbers only) |
| Undefined codelist | `codelistId` pointing to a codelist that doesn't exist |
| Missing derivation | A variable with no source and no derivation |

Each hint names the item it's about (`variableId`, `section`) so the editor can highlight it.

## 7. API

All under `/v1`. "Role" is the user's role on that spec; others get 404.

| Method & path | Who | What it does |
| --- | --- | --- |
| `GET /spec-templates` | Signed in | Templates to start from (PopPK, Blank) |
| `POST /specs` | Signed in | Create a spec from a template (title, compound, studies): spec + v1 draft; creator becomes owner |
| `GET /specs?scope=mine\|shared&status=&searchTerm=&page=` | Signed in | Spec list for the dashboard and specs page |
| `GET /specs/{id}` | Any role | Spec summary, my role and permissions, version list |
| `PATCH /specs/{id}` | Owner, editor | Rename |
| `DELETE /specs/{id}` | Owner | Delete (soft) |
| `GET /specs/{id}/versions/{number}` | Any role | Full content of a version, with hints |
| `PUT /specs/{id}/draft` | Owner, editor | Save the draft: `{ revision, content }` → new revision + hints. **409** if someone else saved since (`revision` mismatch) |
| `POST /specs/{id}/draft/submit` | Owner, editor | Draft → in review, with a change note |
| `POST /specs/{id}/versions/{number}/decision` | **Decision needed** | Approve or request changes |
| `POST /specs/{id}/drafts` | Owner, editor | Start the next draft from the latest version |
| `GET /specs/{id}/versions/{a}/compare/{b}` | Any role | Differences between two versions (later milestone) |
| `GET /library/variables?profile=nonmem&searchTerm=` | Signed in | Standard variables to add |

Later milestones add members and invitations (`/specs/{id}/members`, `/invitations`), comments and reviews, and exports.

**Saving and concurrent editing:** the editor autosaves the whole draft about a second after the last change, sending the `revision` it started from. If another editor saved in between, the API answers 409 and the editor offers to reload their changes on top. Real-time co-editing is out of scope for now.

## 8. Screens

```
Dashboard        My specifications / Shared with me (cards with title, status badge, version, updated)
/specs           Full list: search, filter by status, paging (URL-driven)
/specs/new       Pick a template → title, compound, studies → Create
/specs/[id]      The editor

┌─ Spec header: title · v3 · [In review] · "Saved 10s ago" ·  [Send for review] ───────────────┐
├──────────────┬───────────────────────────────────────────────────────────┬───────────────┤
│ Sections     │ Selected section                                          │ Hints (3)     │
│  General     │  - forms for text sections                                │  ⚠ EVID has   │
│  Sources     │  - the editable variable grid for "Variables"             │    no MDV     │
│  Dataset     │                                                           │  ⚠ DV has no  │
│  Records     │                                                           │    derivation │
│  Variables ● │                                                           │               │
│  Derivations │                                                           │               │
│  Covariates  │                                                           │               │
│  Concentr.   │                                                           │               │
│  Flags       │                                                           │               │
│  Codelists   │                                                           │               │
│  Notes       │                                                           │               │
└──────────────┴───────────────────────────────────────────────────────────┴───────────────┘
```

- Read-only for viewers, and for every frozen version (in review, approved, changes requested).
- The variable grid: keyboard navigation (arrows, Enter to edit, Esc to cancel), add from the library, add a custom variable, reorder, delete, and show/hide or add columns. Built with **TanStack Table** (headless: table logic only, our own shadcn-styled cells), in line with the "own components" direction.

## 9. NONMEM PopPK template (starter content)

A first version with the variables most PopPK datasets need, named after CDISC ADaM popPK conventions where they exist. **Your PMx team should review this list before release**; it's starting material, not a standard.

| Group | Variables |
| --- | --- |
| Identifiers | `STUDYID`, `USUBJID`, `ID` (numeric subject ID for NONMEM) |
| Time | `AFRLT` (actual time from first dose), `ARRLT` (actual time from last dose), `NFRLT` (nominal time from first dose), `TIME` |
| Records & dosing | `EVID`, `MDV`, `AMT`, `CMT`, `RATE`, `ADDL`, `II`, `SS` |
| Observations | `DV`, `LLOQ`, `BLQ` |
| Baseline covariates | `AGE`, `SEXN`, `WTBL`, `HTBL`, `BMIBL`, `RACEN`, `EGFRBL` |
| Flags | `EXCLF`, `EXCLFCOM` |

Plus starter codelists (`EVID`, `MDV`, `CMT`, `SEXN`, `BLQ`), default derivation texts for the time and record variables, and record-construction rules for dose (EX) and observation (PC) records. A **Blank** template starts with only `ID`, `TIME`, `DV`, `EVID`, `MDV`.

## 10. Build order

Each milestone ends working and tested, backend first.

| # | Milestone | Backend | Frontend |
| --- | --- | --- | --- |
| 1 | **Create and list** | Tables + migration, content schema, templates (seeded PopPK + Blank), create/list/get endpoints, access helper, tests | Spec cards on the dashboard, `/specs` list, `/specs/new` |
| 2 | **Edit text sections** | Save draft with revision check, hints | Editor shell: header, section nav, forms for general/sources/dataset/records/time/concentrations/notes, autosave state |
| 3 | **Variables grid** | Library variables + endpoint, column definitions | Grid with keyboard editing, library picker, custom columns, hints highlighted in rows |
| 4 | **Review workflow** | Submit, decisions, new drafts, version history, compare | Status actions, history page, version compare |
| 5 | **Sharing** | Members, email invitations (requires verified email) | Share panel, accept invitation page |
| 6 | **Exports** | Word, Excel, `$INPUT` | Export menu |

## 11. Decisions needed

1. **Approval:** who decides? Proposal: reviewers give verdicts (approve / request changes); the **owner** makes the final decision. Alternative: a spec is approved once N reviewers approve.
2. **Who can submit for review:** owner and editors (proposal), or the owner only?
3. **Can reviewers edit?** Proposal: no, they comment; editors edit.
4. **Template list (section 9):** fine as a starting point, or do you have a preferred variable set?
5. **Variables grid:** TanStack Table with our own cells (proposal), or something else?
