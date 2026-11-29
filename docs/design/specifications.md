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
        └── Specification   named freely, e.g. spec-1001, with numbered versions
            └── Version     v1, v2, v3...
```

| Concept | Meaning |
| --- | --- |
| **Workspace** | Owns projects. Every user has a personal workspace; organization workspaces come later. |
| **Project** | A development program, identified by a short **code** (e.g. `BX-100`), with optional title, compound, indication and description. |
| **Study** | A clinical study inside a project, identified by its **study number** (e.g. `1001`), with optional title, phase and description. Study details are entered once and reused by its specifications. |
| **Specification** | One analysis dataset specification for **one study** (never pooled). A study can have several, each with its own **name**. (Specifications used to have a dataset type, one per type in a study; it was removed in favour of free names, see TODO.md.) |
| **Version** | A numbered state of a specification (v1, v2...). A new specification has **no version** until step 1 of its wizard is saved (B0), which creates the **v1 draft**. |

Copying: later, a specification can be **copied from any study of any project**; the copy becomes a new **draft** in the target study (Part B, since it copies content).

## A2. Naming

Every specification has a name, and each version a name made from it:

| Part | Example | Rule |
| --- | --- | --- |
| Name | `spec-1001` | Typed when it's created (suggested `spec-<study number>`): letters, digits, dots, dashes, underscores. Older ones kept their generated name (`SPEC-1001-PPK`). |
| With version | `spec-1001-v2` | Name + `-v` + version number. The first version's number is chosen at creation (usually 1); later ones count up. Used in titles, exports and file names. |
| Custom name | *"PopPK Phase 1 dose escalation"* | Optional, free text (up to 200 characters), shown next to the identifier. Editable. |

Version names are unique within the study: two specifications may share a name as long as no version name repeats (checked when a specification is created, a version is added and on rename).

## A3. Access

People are added at one of three levels; each level gives a role (owner, editor, reviewer, viewer):

| Membership | Sees |
| --- | --- |
| **Project member** | The project, all its studies and all their specifications |
| **Study member** | That study and all its specifications (plus the project's name, to navigate) |
| **Specification member** | That one specification (plus its study's and project's names) |

- A person's **effective role** on anything is the **highest** role that applies (project, study or specification level). Workspace owners and admins are owners of every project in the workspace.
- Someone who sees a project or study only through access to something inside it has no role on it (`myRole: null`). Its `innerAccess` gives their highest role inside and where (`{role: "reviewer", places: ["SPEC-1001-PPK"]}`); the UI shows that role, with a note on hover saying it applies there only.
- What each role may do comes from `MEMBER_ROLE_PERMISSIONS` (view, export, comment, review, edit, share, delete). Approving is part of **review**: there's no separate approve permission.
- Anything you can't see answers **404** (never 403), so it looks like it doesn't exist. Things you can see but not change answer **403** with the reason.
- The creator becomes **owner** of what they create.

### Sharing (built)

- **Share** on a project, study or specification page opens a dialog: who has access there (granted at that level), and for owners an invite form (email + role, with what each role can do), role changes, removing people, and the open invitations (resend, cancel). Anyone can leave; the last owner can't be removed or demoted.
  - Owners see **Share**. Other members (viewer, reviewer, editor) see **People** instead: the same dialog with only who has access, and leaving. Someone who sees the place only through something inside it has no button, and the member list answers 403 for them.
- **Invitations** are emailed with a link to `/invitations/{token}` (only the token's hash is stored). They expire after **72 hours** (`INVITATION_EXPIRE_HOURS`). Inviting the same address again renews the invitation (new link, new expiry, the new role); cancelling stops the link.
- **Accepting** needs a signed-in account whose **verified** email is the **invited one** (others get `invitation_other_email`; unverified `email_not_verified`). The invitation page shows what it's for before signing in, and leads to sign-in or sign-up with `?next=` back to it (sign-up carries it in the verification email too, so verifying continues to the invitation; only paths within the app are accepted); signed in as someone else, it offers to sign out and switch. Accepting adds the membership (never lowering a role someone already has) and opens the place.
- API: `GET /{projects|studies|specs}/{id}/members`, `POST …/invitations` (owners; rate-limited), `PATCH|DELETE …/members/{userId}`, `DELETE /invitations/{id}`, `GET /invitations/token/{token}` (no sign-in), `POST /invitations/token/{token}/accept`.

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
    string name "spec-1001; versions are name-vN, unique per study"
    int start_version "the first version's number"
    string profile "nonmem"
    int current_version
    string current_status
  }
  spec_versions {
    uuid id PK
    uuid spec_id FK
    int number "unique per spec"
    string status "draft, in_review, approved, changes_requested"
    jsonb content "one section per wizard step (B0); validated by specs/content.py"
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
| `POST /v1/studies/{id}/specs` | edit (study) | Create a specification (name, first version number); no version yet |
| `GET /v1/specs/recent` | Signed in | Recently updated specifications you can see (dashboard) |
| `GET /v1/specs/{id}` | Can see it | Specification, its versions, study and project, your role |
| `PATCH` / `DELETE /v1/specs/{id}` | edit / delete | Rename (its versions' names follow) or delete |
| `POST /v1/specs/{id}/versions` | edit | Step 1: create **v1** as a draft from its output dataset (B0); 409 once the specification has versions |
| `POST /v1/specs/{id}/versions/next` | edit | Start the next version as a draft **copy of the latest one**, once that is approved (B1) |
| `DELETE /v1/specs/{id}/versions/{n}` | delete (owners) | Delete the **latest** version while it's a draft or has changes requested; the one before becomes current again (none: back to no version) |
| `GET /v1/specs/{id}/versions/{n}` | Can see it | One version with its content (output, sources) |
| `PUT /v1/specs/{id}/versions/{n}/output` | edit, draft only | Step 1 again: replace the output dataset; send the loaded `revision` (409 if someone saved since) |
| `PUT /v1/specs/{id}/versions/{n}/sources` | edit, draft only | Step 2: replace the source datasets (at least one); same revision check |
| `PUT /v1/specs/{id}/versions/{n}/columns` | edit, draft only | Step 3: replace the specification table columns, in order (new ones get an id); same revision check; deleting a column deletes its values |
| `POST /v1/specs/{id}/versions/{n}/rows` | edit, draft only | Add a row (variable): empty or a copy (`copyFrom`), at `position` or the end |
| `PATCH /v1/specs/{id}/versions/{n}/rows/{rowId}` | edit, draft only | Set some cells by column id (`""` empties one); others kept |
| `POST /v1/specs/{id}/versions/{n}/rows/{rowId}/move` | edit, draft only | Move a row to `position` |
| `DELETE /v1/specs/{id}/versions/{n}/rows/{rowId}` | edit, draft only | Delete a row; returns the version |
| `PATCH /v1/specs/{id}/versions/{n}/rows` | edit, draft only | Set cells in many rows and add rows at the end, in one save, all or nothing (used by paste) |

## A6. Screens (this part)

| Page | Shows |
| --- | --- |
| Dashboard | Recent specifications; your projects |
| `/projects` | Projects list, search, "New project" |
| `/projects/[id]` | Project details and its studies, "Add study" |
| `/studies/[id]` | Study details and its specifications, "New specification" |
| `/specs/[id]` | No page of its own: opens its latest version, or setup before v1. The study page lists every version |
| `/specs/[id]/versions/new` | Wizard step 1 (output dataset); saving creates the next version as a draft |
| `/specs/[id]/versions/[n]` | A version's content, read-only: Output dataset and Source datasets as collapsed sections, and the **Specification** shown as a document (text before, the table, text after), the way it reads in Word / PDF / Excel: the table fits the page width and long text wraps in its cells (no side scrolling), with a "Full width" switch (Notion-style) remembered per browser. "Continue setup" until setup is finished, then "Edit" while a draft |
| `/specs/[id]/versions/[n]/edit?step=output|sources|table` | The wizard on an existing draft, one step per page |

Every page shows breadcrumbs (Projects / BX-100 / 1001 / SPEC-1001-PPK). Create and edit forms for projects, studies and specification names open in a modal dialog; the specification wizard is full pages.

# Part B: specification content

## B0. Setup wizard: output dataset and sources (agreed and built)

A specification is created (study page: name and first version number) without a version. On its page the user clicks **Create specification**, which opens a step-by-step wizard (full pages, a stepper at the top):

1. **Output dataset**: "Save and continue" creates the **v1 draft**.
2. **Source datasets**: at least one; "Save and continue".
3. **Specification table**: its **columns**, then the **variables** as its rows (both built).
   - The step starts with just two buttons, **Add column** and **Add row** (disabled until a column exists). No columns are declared up front: a column is only a name.
   - A fixed first column, **#** (row numbers): can't be edited, moved or deleted, stays in view when scrolling; not stored with the other columns.
   - **Add column** adds a column at once, named "Column N" with the name selected in its header to type over. Click a column name to rename it in place (unique, not "#", max 60).
   - Each column header has a menu in sections (Field type; Column: rename, move left / right, lock / unlock; delete). Hovering a header shows a **drag handle** (drag the column to reorder it; a line shows where it lands) and a **delete** icon (confirmed). Locked columns have no handle and can't be deleted, and nothing is dropped among them. Every change saves at once.
   - **Field types** (each shown in the menu with an icon, its name and a one-line description; the header shows the icon): **Text** (default; plain text, one or more lines), **Rich text** (formatted: bold, italic, underline, code, superscript, subscript, bullet and numbered lists; edited in a quick editor over the cell with a toolbar (Enter is a new paragraph, Tab moves on, Esc cancels, clicking outside saves) whose ⤢ button continues in a large modal editor (Save / Cancel, Ctrl+Enter saves, asks before discarding changes); shown formatted in the table, clipped to a few lines) and **List** (cells are picked from a list; "Edit list" changes it). The list's values come from (`values_from`): **its own values** (a fixed list the user sets, e.g. Draft / To check / Done; one per cell; `options`), **the source datasets** of step 2, or **another column** of the table (`values_column`, a text column such as Variable; it can't be deleted or change type while a list uses it). The linked lists allow several values per cell, stored as "DM, EX", and follow their source as it changes. **Codelists** and **people** are planned as further kinds (shown as "Soon"): each is one more `ListSource` value plus how its values are found. (List columns were "status" columns until content schema 4.) Changing a column's type keeps the content: plain text becomes rich-text paragraphs, rich text becomes its plain text (lines, "- " and "1. " for list items); a list cell whose value isn't in the list is marked, never removed. Stored as `type`, `options`, `values_from` and `values_column` on the column.
   - Rich-text values are Tiptap (ProseMirror) documents stored as JSON strings in the cell. The server ([rich_text.py](../../app/modules/specs/rich_text.py)) accepts only the node and mark types above, drops unknown attributes and refuses anything else, so stored content is always safe to show; the client renders it as React elements, never as raw HTML.
   - **Lock** freezes the column and every column to its left, like freezing panes in a spreadsheet: they stay in view on the left (after #) while the rest scroll with the bar below, so the locked columns are always the first ones. Locked columns can be renamed, but not moved or deleted, and nothing moves past them; new columns go at the end. **Unlock** frees the column and the locked ones to its right. The API enforces it: locked columns keep their position. A tiny lock icon sits at the top of a locked column's header.
   - **Column widths**: drag a header's right edge to resize (80 to 800 px; arrow keys on the edge too; double-click for the automatic width). Saved on the column as `width` (null = automatic), so everyone sees the same; the document view and exports use the widths as proportions of the page.
   - Columns have a stable id, so values stored per column later survive renames and moves. They belong to this version; reusable column sets ("templates") may come later.
   - **Rows** are the variables. "Add row" adds an empty row at the end and starts typing in its first cell. Cells are edited in place, like a spreadsheet: click (or Enter, or just type) to edit; Enter saves and moves down (Shift+Enter: new line), Tab moves right (from the last cell it adds a row and starts in its first cell), Esc cancels, arrows move, Delete empties. Every cell is plain text (Variable included) and saves when you leave it; long text gets a larger editor over the cell.
   - The # column is narrow: it shows the row number, and on hover the row's **drag handle** and **delete** icon in its place. Dragging the handle reorders the row; clicking it (or Enter) opens the row menu: insert above / below, duplicate, move up / down, delete (confirmed). The menus' move items are the keyboard way to reorder.
   - Saving: cells and rows save individually, without the revision check, so people editing different rows don't block each other (same cell: last save wins). Column changes check `columnsRevision`, which only column changes move, so other people's cell saves never make a column change look like a conflict. The client sends one request at a time, in order; the server locks the version row while writing.
   - **Undo**: deleting a column or row shows an "Undo" in its confirmation toast; a row is put back with its values at its place (`POST …/rows` takes `values`), a column with its id, type and width at its place, then its values.
   - Cell saves (`PATCH …/rows/{rowId}`) return only the row and the new revision (`RowSaved`), not the whole table; the client merges it into what it has. (The server still rewrites the version's whole JSON per save; rows in their own table would be the next step if tables grow large.)
   - Cell limits: plain text and status cells up to 5,000 characters; rich-text cells up to 20,000 (stored as JSON).
   - Live refresh: while nothing is being typed or saved, the table reloads every 15 s and when the tab regains focus, so other people's changes show up.
   - **Paste from Excel / Sheets**: with a cell selected, pasting a copied block fills the cells from there (tab-separated, quoted cells may hold line breaks); rows beyond the end are added, columns beyond the last are left out (the message says how many). Rich-text columns get the text as paragraphs. One save for the whole paste.
   - **Text before / after the table** (optional, one each): a faint "+ Add text before the table" / "+ Add text after the table" line (Notion-style); clicking it places a borderless rich-text block there (same formatting as rich-text cells; the toolbar shows while writing). It saves on its own shortly after typing stops and when it loses focus; a remove icon on hover deletes it (confirmed when it has text). Stored as `text_before` / `text_after` (rich-text JSON, "" when absent), saved with `PUT /specs/{id}/versions/{n}/texts` (only the fields sent change, no revision check). The version page shows them above and below the table.
   - "Finish" needs at least one column and one row.
   - Later: paste a block of cells from Excel; on phones, a row opens as a form.

Each step is saved as you go, so a half-finished setup is kept; the version page shows "Setup isn't finished" with **Continue setup** (to the first unfinished step) until it has sources, columns and rows. Finished steps can be revisited from the stepper.

| Field | Rules |
| --- | --- |
| Dataset name | Required. The output file name without extension: letters, digits, `.`, `-`, `_` (max 64) |
| Label | Optional (max 200) |
| Format | Required, default CSV. Suggestions CSV, XPT, SAS7BDAT, TXT; any other text allowed (max 40) |
| Sort keys | Optional ordered list of variable names (stored upper case, no duplicates, max 20). Checked against the variables once those exist |
| Source datasets | Required list, 1 to 50, of name (unique; SDTM domains and ADaM datasets suggested, e.g. PC, ADPC; any name allowed), model (SDTM or ADaM suggested and filled in when a suggested name is picked; free text allowed, e.g. "Raw") and description. Names only: source data is never uploaded |

- Stored in `spec_versions.content` as `{"output": {...}, "sources": [...], "columns": [...], "rows": [...]}`, one section per step (`schema_version` 3; 2 had one `basics` object, 1 a domain instead of a model per source). The variables (rows) will be the next section.
- Each step stays editable while the version is a draft (or has changes requested), with revision checks against overwriting someone else's save.
- A new version can start only once the latest one is approved; the API says why when it can't (`newVersionBlocked`).

## B1. Version lifecycle (agreed)

A version number means a version that was released: rework during review doesn't create new numbers.

- **One open version at a time.** v1 comes from the setup wizard; every later version starts with **New version** on the specification page, as a draft **copy of the latest approved version** (output, sources, columns, rows and texts, with the same ids, so versions can be compared). It's offered only when the latest version is approved.
- **Whole numbers**: v1, v2, v3 (no minor versions).
- **Changes requested** sends the **same version** back for fixing: it stays editable (like a draft), keeps the review comments, and is submitted again. No new number.
- **Approved** versions are frozen forever: never edited or deleted.
- **Deleting a draft**: owners can delete the latest version while it's a draft or has changes requested (e.g. a v2 started by mistake). The version before it becomes current again; deleting an unapproved v1 takes the specification back to not created yet. In review: not deletable (withdraw first, with the review workflow).
- **Change note** (optional): written when submitting a version for review, shown in the versions table (`spec_versions.change_note`, from the latest submission that had one).
- **Compare** (`GET …/versions/{n}/compare?base={m}`, anyone who can see it): what changed between two versions. Rows and columns are matched by id (kept by the copy), so a row with the same id is the same variable even if it moved or all its values changed. It lists output dataset fields and source datasets that changed; every column (added, removed, renamed or another type); every row in the newer order with removed rows put back where they were, each added, removed, changed (with its changed cells, old and new value) or unchanged, and whether it **moved** (the fewest rows that explain the new order: one row moved up isn't every row below it); texts before/after the table; and a summary of counts. Cells are compared in columns both versions have (an added or removed column is its own change). The app shows it as a page from the version (Compare with an earlier version).
- Built: the copy (`POST …/versions/next`), deleting drafts, compare, and the review workflow (B1b).

The states, in line with the list above and B1b:

### States

```
  v1 draft ──submit──► v1 in_review ──approve──► v1 approved (frozen)
     ▲                      │                         │
     └── request changes ───┘                         │ New version
         (changes_requested: same version, editable)  ▼
                                               v2 draft (copy of v1) ──► …
```

- **draft**: editable by owner and editors. Saved continuously (autosave); no new version per save.
- **in_review**: frozen. A picked reviewer approves or requests changes (B1b).
- **approved**: frozen for good. Programmers build from it.
- **changes_requested**: back to editable (same version), then submitted again.
- Editing after `approved` means starting a **new draft version (v+1)** copied from it. Approved versions are never modified, so any two can be compared.

These states use the existing status colours: Draft (slate), In review (amber), Approved (green), Changes requested (red).

## B1b. Review (agreed and built, phase 1)

- **Submit for review** (owners and editors; `POST …/versions/{n}/submit`): once setup is finished (sources, columns, at least one row). The submitter **picks the reviewers** (`GET /specs/{id}/reviewers`: everyone with **review permission on that specification**, through the specification, its study or its project, i.e. reviewers, editors and owners there; **never the submitter**) and may write a **change note**. Each picked reviewer gets an email. The version is **In review** and read-only.
- **Inviting reviewers by email** (in the same submit, `inviteEmails`, beside or instead of picked `reviewerIds`): for someone without access yet, with or without an account. They get a **Reviewer invitation to this specification only** (owners **and editors** can send it this way; the share dialog stays owners-only) and one email asking them to review, linking to the invitation. Until they accept, the review lists them as `invited`; accepting makes them a reviewer of the specification **and** of the open review (`spec_review_invitees` → `spec_review_reviewers`), and the accept response's `path` takes them to the version. An expired or cancelled invitation drops out. An address that already can review is simply picked; one that can only **view** is made a reviewer of this specification if the submitter is an owner, otherwise the submit is refused ("ask an owner"). Your own address is refused.
- **Decision** (`POST …/decision`, `approve` or `request_changes`): **only the picked reviewers**, never the submitter; **the first decision settles the review**. Approving takes an optional comment, requesting changes a required one. The submitter gets an email.
  - **Approved**: frozen for good; **New version** becomes available; exports show "Approved: date by name" and lose the "not approved" marker.
  - **Changes requested**: the **same version** is editable again; it's submitted again when fixed (the earlier comments stay in its history).
- **Withdraw** (`POST …/withdraw`): its submitter or an owner takes it back from review; it's a draft again.
- **No signature** for now: approving is one click (re-entering the password may come later).
- **Waiting for my review** (`GET /reviews/waiting`): the versions where you're a picked reviewer of the open review and still have review permission, oldest submission first, with who submitted it, the change note and the number of open comments; shown on the dashboard.
- **History**: each submission is a `spec_reviews` row (submitter, change note, picked reviewers in `spec_review_reviewers`, outcome, who decided, when, comment); a version's reviews come with it (`reviews`, oldest first) and the version page shows them as a timeline.
- **Phase 2** (to discuss): comments on rows and cells, as threads that can be resolved.

## B1c. Comments on the table (agreed and built)

- **Where**: on a **cell** or on a **whole row** (the "#" cell). The version's general review comment stays on the decision (B1b).
- **Threads**: a comment starts a thread; replies are a flat list under it. Each comment shows its author and time. **Authors can edit their own** comments while the thread is open; an edited comment shows as edited. (No deleting.)
- **@mentions**: typing "@" in a comment offers everyone who can see the specification (`GET /specs/{id}/mentionable`); the text shows "@Name" and the comment stores who is mentioned (`mentionIds`, at most 20, in `spec_comment_mentions`). Each person mentioned gets one email with the comment and a link that opens the thread (`…/versions/{n}?thread={id}`); editing a comment emails only people newly mentioned. People who can't see the specification can't be mentioned.
- **Who**: anyone with **comment** permission (reviewers, editors, owners) starts, replies, **resolves** and **reopens**; viewers read. Resolved threads take no replies until reopened.
- **When**: in any state except **approved**: an approved version's comments are kept as a record (its `permissions` lose `comment`).
- **With the review**: open threads **don't block approval**; the reviewer is only warned ("3 open comments, approve anyway?"). **Request changes** needs a general comment **or** at least one open thread.
- **Across versions**: threads belong to the version they were written on. **A new version starts without any** (no carry-over); the earlier version keeps its own. A row deleted later leaves its threads, shown as "deleted row".
- **API** (`comments` tag): `GET/POST /specs/{id}/versions/{n}/threads`, `POST …/threads/{t}/comments` (reply), `PATCH …/threads/{t}/comments/{c}` (edit), `POST …/threads/{t}/resolve` and `…/reopen`. Tables `spec_comment_threads` (version, row id, column id or none, resolved) and `spec_comments`.
- **Screens**: on the version page and in the table editor (step 3), a marker with the count of open threads on each commented cell and "#" cell, and a comment button on a cell on hover (in the editor, a row's comments start from its menu, "Comment on row", since hovering "#" shows its actions); a side panel with the selected cell's threads, or all threads filtered (open, resolved, all), opened from a Comments button with the open count.

## B1d. Notifications (agreed and built)

- **Every email except the sign-in ones** (verification, password reset, account exists) is also an **in-app notification**: mentions, review requested, review decided, invitations (to a place, or to review). Shown under the **bell** in the top bar with an unread count; clicking one marks it read and opens its page (`path`). `notifications` table: user, kind, title, body, path, actor, read, `digest_pending`.
- **Setting per person, for mentions only** (`GET/PUT /notifications/settings`, Settings page): mention emails **immediately**, in a **digest** (the default) or **never** (always in the app). **Digest interval**: every hour, every 4 hours or **once a day (default)**. Review requests, decisions and invitations are always emailed straight away. No row in `notification_settings` means the defaults.
- **Digests**: a job in the API process (every 5 minutes) emails a user, in one email, their unread notifications waiting for a digest once the oldest is older than their interval. Notifications read before then aren't emailed; each is in one digest at most (rows locked, so several servers don't send twice).
- **Invitations** are always emailed (the email carries the link to accept). People who already have an account also get a notification, and the dashboard lists their open invitations (`GET /invitations/mine`, only once their email is verified) to accept there (`POST /invitations/{id}/accept`).
- API: `GET /notifications?show=all|unread|read` (latest 50 of those, and the unread count), `GET /notifications/unread-count` (polled for the bell), `POST /notifications/{id}/read`, `POST /notifications/read-all`.

## B1e. Programming an approved version: assignments and workspaces (agreed and built)

Once a version is approved, programmers derive the dataset from it.

- **Assignments** (`GET/PUT …/versions/{n}/assignments`): the **owner** picks the **main programmers** and **QC programmers** of an approved version, **only among people who already have access** to the specification. It's a label of responsibility, not access: nobody's role changes and nobody is invited (access stays the owner's job, through sharing). The newly assigned get an email and a notification linking to their workspace (`assigned`). Anyone who can see the version sees who's assigned; **owners also see each person's progress counts** (to do, in progress, done, blocked), never their marks.
- **Workspace** (`GET …/versions/{n}/workspace`, `PATCH …/workspace/marks`): **everyone with access has their own, private one** per approved version (owner, editors, reviewers, viewers, programmers alike); no one else sees it. It's the approved table, read-only, where they select rows and give each a **status** (To do, In progress, Done, Blocked: fixed colours, reserved for them), an optional **row colour** (a preset or any custom colour, except ones too close to the status colours) and an optional **note**. Stored as `row_marks` (version, user, row id); a row with none is To do. Not on drafts: 409.
- **Groups** (`POST …/workspace/groups`, `PATCH/DELETE …/workspace/groups/{id}`; rows join or leave through `groupId` in `PATCH …/workspace/marks`): each person can make their own groups of rows (Dosing, PK concentration…) in their workspace, each with a **name** (unique in the workspace) and a **colour**, at most 50. A row is in **one group at most** (`row_marks.group_id`); sending it to another moves it. The client shows each group as its own table below the full table, which keeps every row: a group is a view of rows, and a row's status, colour and note are the same wherever it shows. Deleting a group ungroups its rows.
- **Next version**: the first time someone opens their workspace on a newer approved version, their marks and groups are copied from the last approved version they marked or grouped (`workspace_starts` records it, so it happens once). Unchanged rows keep their status; changed rows go back to To do (keeping colour, note and group); removed rows are left behind.

## B1a. Export (agreed and built)

`GET /v1/specs/{id}/versions/{n}/export?format=xlsx|docx|pdf` (export permission: viewer and up; 60 per hour per client) returns one version as a file named after it (`SPEC-1001-PPK-v2.xlsx`). Built on the server ([app/modules/exports/](../../app/modules/exports/)): `document.py` turns a version into a format-neutral `ExportDocument`; `excel.py`, `word.py` and `pdf.py` write it. Every export is recorded in `spec_exports` (who, which version, which format, when).

- **Any version**, drafts included. Anything not approved is marked **"DRAFT: not approved"** (or "IN REVIEW", "CHANGES REQUESTED"): under the title, and in Word and PDF in the page header of every page.
- **Excel**: sheet *Specification* (title, the marker, details: dataset, label, format, sort keys, project, study, status, last updated, exported by whom; then the table with "#", the header row in the brand colour, the app's column widths, the header row and locked columns frozen, a filter, landscape printing with the header row repeated), sheet *Sources* (name, model, description), sheet *Notes* (text before/after the table, only when there is any).
- **Word**: the document view: title, marker, details, source datasets table, text before, the specification table (header row repeated on every page, widths in the app's proportions), text after. Landscape when the table has more than 4 columns.
- **PDF** (reportlab): the same layout as Word, with the label and marker at the top and the page number at the bottom of every page; a row taller than a page continues on the next. Fonts: DejaVu Sans and Mono (the server image installs `fonts-dejavu-core`/`-extra`, which cover Greek such as θ, η, ω), Arial/Consolas on Windows, else Bitstream Vera from reportlab (no Greek).
- **Rich text keeps its formatting** in all three (bold, italic, underline, code, subscript, superscript; lists as "•" / "1." lines).
- No company template. Approved versions name who approved them and when.
- In the app: **Export** menu (Excel / Word / PDF) on the version page and in each row's ⋯ menu of the versions table, for anyone with the export permission.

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
