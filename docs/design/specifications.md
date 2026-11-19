# Specifications: design

Two parts:
- **Part A (agreed, being built):** projects, studies, specifications as containers, naming, access.
- **Part B (to be discussed next):** what goes *inside* a specification: content, editor, templates, review rules.

# Part A: projects, studies and specifications

## A1. Hierarchy

```
Workspace (personal now; organizations later)
└── Project            e.g. BX-100 (a compound / development program)
    └── Study          e.g. 1001, 1002, 1003
        └── Specification   one per dataset type, e.g. PopPK, exposure-response
            └── Version     v1, v2, v3...
```

| Concept | Meaning |
| --- | --- |
| **Workspace** | Owns projects. Every user has a personal workspace; organization workspaces come later. |
| **Project** | A development program, identified by a short **code** (e.g. `BX-100`), with optional title, compound, indication and description. |
| **Study** | A clinical study inside a project, identified by its **study number** (e.g. `1001`), with optional title, phase and description. Study details are entered once and reused by its specifications. |
| **Specification** | One analysis dataset specification for **one study** (never pooled). A study can have several, one per **dataset type**: `PPK` (PopPK), `PKPD` (PK/PD), `ER` (exposure-response), `OTH` (other). |
| **Version** | A numbered state of a specification (v1, v2...). A new specification starts as **v1 draft** with empty content. |

Copying: later, a specification can be **copied from any study of any project**; the copy becomes a new **draft** in the target study (Part B, since it copies content).

## A2. Naming

Every specification gets an automatic identifier, plus an optional custom name:

| Part | Example | Rule |
| --- | --- | --- |
| Identifier | `SPEC-1001-PPK` | `SPEC` prefix (marks the document as a specification) + study number + dataset type. Generated; never typed. |
| With version | `SPEC-1001-PPK-v2` | Identifier + `-v` + version number. Used in titles, exports and file names. |
| Custom name | *"PopPK Phase 1 dose escalation"* | Optional, free text (up to 200 characters), shown next to the identifier. Editable. |

A study can't have two specifications of the same dataset type, so the identifier is unique within the project.

## A3. Access

People are added at one of three levels; each level gives a role (owner, editor, reviewer, viewer):

| Membership | Sees |
| --- | --- |
| **Project member** | The project, all its studies and all their specifications |
| **Study member** | That study and all its specifications (plus the project's name, to navigate) |
| **Specification member** | That one specification (plus its study's and project's names) |

- A person's **effective role** on anything is the **highest** role that applies (project, study or specification level). Workspace owners and admins are owners of every project in the workspace.
- What each role may do comes from `MEMBER_ROLE_PERMISSIONS` (view, export, comment, review, edit, share, approve, delete).
- Anything you can't see answers **404** (never 403), so it looks like it doesn't exist. Things you can see but not change answer **403** with the reason.
- **Now:** the creator becomes **owner** of what they create. **Later (sharing step):** invitations by email at project, study or specification level.

## A4. Data model

```mermaid
erDiagram
  workspaces ||--o{ projects : owns
  projects ||--o{ studies : contains
  studies ||--o{ specs : contains
  specs ||--o{ spec_versions : has
  projects ||--o{ project_members : has
  studies ||--o{ study_members : has
  specs ||--o{ spec_members : has

  projects {
    uuid id PK
    uuid workspace_id FK
    string code "unique per workspace, case-insensitive"
    string title
    string compound
    string indication
    text description
  }
  studies {
    uuid id PK
    uuid project_id FK
    string number "unique per project"
    string title
    string phase
    text description
  }
  specs {
    uuid id PK
    uuid study_id FK
    string dataset_type "PPK, PKPD, ER or OTH; unique per study"
    string custom_name
    string profile "nonmem"
    int current_version
    string current_status
  }
  spec_versions {
    uuid id PK
    uuid spec_id FK
    int number "unique per spec"
    string status "draft, in_review, approved, changes_requested"
    jsonb content "empty until Part B"
    int revision "conflict detection when saving"
    int schema_version
  }
  project_members {
    uuid project_id PK
    uuid user_id PK
    string role
  }
```

`study_members` and `spec_members` have the same shape as `project_members`. Projects, studies and specifications are soft-deleted; uniqueness rules only apply to items that aren't deleted. Every table also has `created_by_id`, `created_at` and `updated_at`.

## A5. API (this part)

| Method & path | Needs | What it does |
| --- | --- | --- |
| `GET /v1/projects` | Signed in | Projects you can see (search, paging) |
| `POST /v1/projects` | Signed in | Create a project in your workspace; you become owner |
| `GET /v1/projects/{id}` | Can see it | Project details, your role and permissions |
| `PATCH /v1/projects/{id}` | edit | Change title, compound, indication, description |
| `DELETE /v1/projects/{id}` | delete | Delete (soft) |
| `GET /v1/projects/{id}/studies` | Can see it | Studies you can see in the project |
| `POST /v1/projects/{id}/studies` | edit (project) | Add a study |
| `GET /v1/studies/{id}` | Can see it | Study details, its project, your role |
| `PATCH` / `DELETE /v1/studies/{id}` | edit / delete | Change or delete a study |
| `GET /v1/studies/{id}/specs` | Can see it | Specifications you can see in the study |
| `POST /v1/studies/{id}/specs` | edit (study) | Create a specification (dataset type, custom name): creates v1 draft |
| `GET /v1/specs/recent` | Signed in | Recently updated specifications you can see (dashboard) |
| `GET /v1/specs/{id}` | Can see it | Specification, its versions, study and project, your role |
| `PATCH` / `DELETE /v1/specs/{id}` | edit / delete | Rename (custom name) or delete |

## A6. Screens (this part)

| Page | Shows |
| --- | --- |
| Dashboard | Recent specifications; your projects |
| `/projects` | Projects list, search, "New project" |
| `/projects/[id]` | Project details and its studies, "Add study" |
| `/studies/[id]` | Study details and its specifications, "New specification" |
| `/specs/[id]` | Identifier, custom name, status, versions; "Editor coming next" |

Every page shows breadcrumbs (Projects / BX-100 / 1001 / SPEC-1001-PPK). Create and edit forms open in a modal dialog.

# Part B: specification content (to be discussed)

Kept from the first proposal as a starting point for the next discussion; not agreed yet.

## B1. Version lifecycle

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

## B2. Content format (NONMEM profile)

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

## B3. Consistency hints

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

## B4. Editor

```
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

## B5. NONMEM PopPK template (starter content)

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

## B6. Open questions for the content discussion

1. **Approval:** reviewers give verdicts and the owner decides (proposal), or approved once N reviewers approve?
2. **Who can send for review:** owner and editors (proposal), or the owner only?
3. **Can reviewers edit?** Proposal: no, they comment.
4. **PopPK starter template (B5):** a fine starting point for your PMx team to review?
5. **Variables grid:** TanStack Table (table logic only) with our own shadcn-styled cells?
6. **Copy from another specification:** which parts are copied (everything, or everything except study-specific sources)?
