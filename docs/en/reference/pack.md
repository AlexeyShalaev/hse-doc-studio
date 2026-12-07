---
title: Packs and templates
description: The Studio is the engine, the pack is the content — everything about your work is declared by a template pack, with the version pinned at project creation.
tags:
  - Reference
  - Templates
---

# Packs and templates

<p class="hds-lede">The Studio is the engine; the pack is the content. Everything the product “knows” about your work — which documents exist, which standards they follow, what to check and what to submit — is declared in a pack, not hard-coded.</p>

Pack
:   A set of templates for an institution or a programme. A pack declares documents, metadata fields, check rules, forms and submission profiles — the app and this site read the same manifests.

Template
:   A type of academic work inside a pack — a graduation thesis or a course project, for instance. Each template has its own document set and its own checkpoints.

Version
:   A snapshot of the template's requirements. It is pinned in the project at creation: the requirements never shift under you mid-year, and moving to a newer version is a deliberate action.

Track
:   A branch inside a template (applied or research). It changes the document set: the template declares which documents exist on each track.

Language
:   A template's documents may exist in several languages; the work's language is chosen at project creation and defines which editions get built.

## What this buys you

- **Requirements cannot be broken “by accident”** — the document set, mandatory fields and check rules all come from a single source.
- **The product is not tied to one programme** — a different pack means different documents and points; the engine stays the same.
- **The numbers on the [landing page](../index.md) are not written by hand** — they are computed from the pack manifests when the site is built.

## Template versions and updates

A template version number is `YEAR.MINOR.PATCH`. The year is the intake whose regulations the version follows (2026 is the 2026/27 academic year); version `2026.1` reads as `2026.1.0`.

| Class | What changes | How it is offered |
|---|---|---|
| Fixes (patch) | Template bugs without new requirements: colours, typos, false check alarms, form fixes; optional fields that change nothing in the output when empty; signing presets and deadline hints (below) | A card on the project overview |
| New features (minor) | New sections, documents, required fields or fields that change the output, submission profiles, renames that carry your data over | Only in project settings, "Template version" |
| New edition (major) | Next academic year's regulations | Only in project settings, only when you decide |

Besides fixes, the patch class covers signing presets and deadline hints: the order of signers, signature places and dates on the pages, signatures needed only under certain conditions (for example, when the supervisor is not from HSE), optional signatures, and a hint on when a checkpoint deadline usually falls. Template files and requirements do not change. Presets apply to new signing routes; signature places you set yourself and routes already sent are left as they are.

The patch class also covers form fixes and optional fields that change nothing in the output when empty. A form fix brings a document in line with the official form or the project data: for example, the city and the year come from the settings instead of being hard-coded in the template, and an “if any” line is printed only when the project has such a person. An optional field in a patch only refines such a form: an empty field leaves the document as the fixed form made it (for example, “City in English” is empty and the city is translated automatically). A field the document cannot be built without, or one that changes the document as soon as the project is created, is a minor.

A released version never changes: a project created on it is built and checked against the same requirements until you update it yourself.

How an update works:

- **Preview.** Before updating you see what happens to every file: which ones update silently (you didn't edit them), which merge with your edits and where your decision is needed. For each file you can see what the template changes, what you changed and the result.
- **Conflicts.** If you and the template changed the same spot, choose: keep yours, take the template's, or merge with `<<<<<<<` markers to sort it out by hand. Yours is kept by default.
- **Nothing is lost.** Before updating, the Studio saves a project snapshot in Versions. The update can be reverted; edits made after it stay.
- **PowerPoint and RevealJS slides.** While you have not edited them, the Studio redraws them with current project data and moves the update base along, so a template update takes the new slides silently. For pack authors: this applies to the sources of variants with `engine: none`; LaTeX documents get the data through `dynamic_includes`.
- **Compare with the template.** The same settings section shows which template files you edited. A file you rewrote entirely can be untracked so updates never touch it.
- **Template signature places.** If the version sets signature places on the pages, the update moves the places you did not touch to the new version and says in the preview “Template signature places will be updated: N” and “Not updated: changed by you N, on a signing route N, signed N”. Places you set or moved yourself and documents under a signing route are left alone; undoing the update brings the places back. More: [Route from the template](../workbench/send-for-signing.md#preset).

If a project is opened in an older Studio than the one that saved it last (or that Studio's pack lacks the project's template version), the project opens read-only and its data stays untouched.

## For pack authors: what a pack consists of { #pack-layout }

A pack is a folder; in the Studio repository the packs live in `packs/`. The easiest way to edit a pack is [Template Studio](../pack-studio/index.md): an editor with checks, previews, signature places with the mouse, a copy of a version and sending for review with a merge request.

```text
<pack>/pack.yaml                                       id, ru and en names, description, maintainer, license, source
<pack>/templates/<template>/template.yaml              the template outside versions: names, icon, colour, default_version, group hint
<pack>/templates/<template>/releases.yaml              the release registry: version number, folder digest, class
<pack>/templates/<template>/examples/<name>.yaml       preview sample data, not part of a version
<pack>/templates/<template>/scenarios/<id>.yaml         scenarios: inputs and the expected outcome, not part of a version
<pack>/templates/<template>/versions/<version>/version.yaml   the version manifest
<pack>/templates/<template>/versions/<version>/files/  documents: doc.yaml, LaTeX sources, Jinja templates, common/
<pack>/templates/<template>/versions/<version>/checks/ check rules
```

- The ids of the pack, the template and the version match their folder names: the Studio catalog finds a version by the path built from the ids.
- `scenarios/*.yaml` lie next to `examples/`, outside the version folder: they do not change the digest of a released version, the catalog loader does not read them and projects do not receive them. The format and the run: [Scenarios in Template Studio](../pack-studio/index.md#scenarios).
- `template.yaml` is outside versions: the group hint or the icon can change without a release. `default_version` is the version the project wizard offers to new projects.
- `version.yaml` declares the documents, fields and field groups, questionnaires, signatures, submission profiles, languages and the engine. Service keys: `status` (`beta`, `stable`, `deprecated`), `released_at`, `release.kind` (the release class), `release.note` (the class explanation, the Studio does not show it), `changes` and `breaking_changes` (release notes, ru and en in pairs), `min_studio` (the lowest Studio version that understands the template version), `manifest_format` (the Studio hides a version with a newer format than its own).
- `releases.yaml` is written by a release (`pack freeze` or the "New version" wizard), nobody edits it by hand. The folder of a released version is immutable: `pack check` recounts the digest and fails on any edit.
- How to write the manifests is described by the JSON schemas in [`contracts/pack`](https://github.com/AlexeyShalaev/hse-doc-studio/tree/master/contracts/pack). `pack check` and the Template Studio "Problems" check against them; an unknown key is an error, though the Studio catalog itself skips it.

Where the Studio takes packs from: the packs built into the image of this Studio version and connected catalogs. On a server an administrator connects catalogs ([Pack catalogs](../deploy/pack-catalogs.md)); locally the "Connect to this Studio catalog" button in a Template Studio space connects a packs folder. From connected catalogs only released versions reach the project wizard.

## For pack authors: signing presets

A checkpoint's route preset is set in the template version's `version.yaml`. All keys are optional: a version without them works as before, and a Studio that does not know a key skips it.

| Key | Where | What it sets |
|---|---|---|
| `signatures.route` | version | the route steps: `[[author], [supervisor, co_supervisor], [academic_supervisor]]`, signers within a step sign in parallel. Without it: the authors, then the supervisor and the consultant, then the academic supervisor |
| `signing_route` | submission profile | this checkpoint's steps instead of `signatures.route` |
| `default_placement` | slot | the signature place `{page, x_mm, y_mm, width_mm}` on documents without their own entry in `placements` |
| `placements` | slot | the signature place per document: `{document_id: {page, x_mm, y_mm, width_mm}}` or on a template line `{anchor, ...}` (below, "Places on the template lines") |
| `default_dates` | slot | date marks per document: `{document_id: [{page, x_mm, y_mm, width_mm, height_mm, format, align}]}`; a mark can sit on an anchor too |
| `signatures.anchor_macros` | version | template wrappers that pass the anchor name as their first `[...]`: the linter counts their calls as anchors |
| `signing_slots` | submission profile | signatures beyond the checkpoint's items, when they appear, and whether they are optional on the checkpoint |
| `required: true` | slot | this slot's signature cannot be marked optional on any checkpoint |
| `deadline_hint` | submission profile | a hint on when the checkpoint deadline usually falls: `{ru, en}` text, without concrete dates |

Coordinates are millimetres from the top left corner of the page, pages count from 1. A signature place is 10 to 200 mm wide, inside the width of an A4 sheet (210 mm), with its top between 0 and 287 mm; its height depends on the signature image.

```yaml
signatures:
  slots:
    - id: supervisor
      applies_to:        [project_proposal, topic_application, report]
      default_placement: { page: 1, x_mm: 110, y_mm: 130, width_mm: 40 }
      placements:
        project_proposal:  { page: 1, x_mm: 80,  y_mm: 139, width_mm: 40 }
        topic_application: { page: 1, x_mm: 163, y_mm: 168, width_mm: 40 }
      default_dates:
        project_proposal:
          - { page: 1, x_mm: 81, y_mm: 156, width_mm: 7,  height_mm: 5, format: day }
          - { page: 1, x_mm: 90, y_mm: 156, width_mm: 24, height_mm: 5, format: month_word }

pack_submission:
  profiles:
    - id: topic-approval
      items:
        - doc_id: topic_application
          signatures: [author, supervisor]
      signing_slots:
        - { doc_id: topic_application, slot_id: co_supervisor, when: { person: co_supervisor } }
        - { doc_id: topic_application, slot_id: academic_supervisor, when: { person: supervisor, role: company } }
```

A `signing_slots` entry:

- `doc_id` is a document from the profile's `items`, `slot_id` a catalogue slot that applies to that document (`applies_to`);
- if the pair is not in the item's `signatures`, it is a signature beyond the checkpoint: the route adds it by itself;
- `when` only on a signature beyond the checkpoint: `{person: <role>}` the person is set in the project, `{person: <role>, role: university | company}` set and from HSE or from a company. Roles: `supervisor`, `co_supervisor`, `academic_supervisor`. Without `when` the signature is always added. The Studio skips an entry with any other condition entirely, so that it never adds a signature nobody needs;
- `optional: true` the signature is optional on this checkpoint (both for a checkpoint pair and for a signature beyond it); not allowed on a slot with `required: true`.

The deadline hint `deadline_hint` needs both locales, at most 200 characters and no concrete dates: “Usually mid-November; the exact date is announced in SmartLMS”. A date like “15.11”, a day with a month name or an ISO date is an error for the linter: deadlines change every year and a released version does not. The deadline itself is set by the student on the checkpoint page ([Submission deadline](../workbench/submit.md#deadline)).

A preset does not set the signing method: the signer picks it from the methods the checkpoint item allows (`methods`). Nor does it set people: they are project data.

The Studio applies the preset when the author first prepares the checkpoint's route, and leaves places the author set or moved alone. Presets can ship as a patch version: it differs from the previous one only in these keys and in `signatures.route` and `signing_route`, with the same template files and requirements. The exception for files is `common/anchors.tex` and anchor calls that do not change the PDF (below, "Reproducible build"). Anything else makes it a minor.

Check before releasing: `hse-doc-studio pack lint <version directory>` (the commands are below, in [The `hse-doc-studio pack` command](#pack-cli)). The linter reports as errors a box past the edge of the sheet, a place or marks on a document outside the slot's `applies_to` or outside the version's documents, a `signing_slots` entry whose document is not in the checkpoint or whose slot is unknown or does not apply, a repeated pair, `when` on a signature the checkpoint already requires, and `optional: true` on a slot with `required: true`. It warns when a signature beyond the checkpoint is missing from the route order (it will go as the last step), when a `per_author` slot has a place on a shared document of a team template and the template does not put an anchor on every author (below, "Team project: a line for every author"), and when a place is narrower than the detached e-signature plate where the checkpoint allows one (the box will widen leftwards to 70 mm). Whether a box lands on the right line the linter cannot know: build the documents and look at the boxes on the Signatures tab.

You do not have to retype coordinates. Place the boxes and date marks on a built document of a live project, then open the "⋯" menu on the Signatures tab and choose "Copy as template preset". The Studio copies a `signatures.slots` fragment with `placements` and `default_dates` of this document or of every project document: document and slot ids as in the pack (a team member's document `report--ivanov` becomes `report`), coordinates rounded to 1 mm. Custom project signatures, disabled places and boxes the pack loader would reject stay out of the fragment, and the dialog lists them as warnings. The fragment carries no names of people and no project name.

Checkpoints and the signing order can be edited without YAML too. In the Template Studio, `version.yaml` has a Form tab: checkpoints as cards (name, description, deadline hint), items with signatures and signing methods as checkboxes, files besides documents picked from the forms, the version and checkpoint signing order as steps, `signing_slots` with a condition from a closed list and an "optional" mark. Every change goes to `version.yaml` right away as a targeted edit: comments, alignment and keys the form does not know stay; a value the loader would not understand (a date in the deadline hint, a team slot instead of a catalog slot) is not written. Next to each checkpoint, "Route in this combination" shows who signs at each step with the preview switches, what the template added on a condition and what is left out in this combination.

### Places on the template lines (anchors)

The layout of a document depends on the project data: the English application has a shorter header, the consultant row is printed only when a consultant is set, a long title moves the date row down. A place in millimetres fits one layout only. So a place can be tied to a line of the template itself: a macro next to the signature line records where that line is when the document is built, and the Studio puts the box there.

1. Put `common/anchors.tex` into the version: a byte-for-byte copy of the Studio reference (`services/api/hse_doc_studio/infra/compile/tex/anchors.tex`). Load it in the document after the shared files: `\input{../common/anchors}`.
2. Put the anchor right before the line: `\hseSignAnchor[\linewidth]{supervisor}\rule{\linewidth}{0.4pt}` for a signature and `\hseDateAnchor[8mm]{supervisor}{day}\rule{8mm}{0.4pt}` for a part of the date row. The optional argument is the line width; without it the anchor is a point. A signature anchor is named by the catalog slot id, a date anchor by a "name, part" pair where the part is the mark format by convention (`day`, `month_word`, `month_number`, `year`, ...). The macro prints nothing in the PDF.
3. Template wrappers pass the name as their first optional argument (`\hseSignField[supervisor]{0.15\textwidth}{Signature}`) and are listed in `signatures.anchor_macros`, so that the linter sees their calls.
4. In `version.yaml` write the anchor instead of coordinates. This is how `hse-cs-sse/coursework` 2026.1.5 does it:

```yaml
signatures:
  anchor_macros: [hseSignField, signdateblank]
  slots:
    - id: author
      default_placement: { page: 1, x_mm: 160, y_mm: 208, width_mm: 30 }
      placements:
        # Application: the right edge of the box at the end of the "Signature" line, the top 11 mm higher.
        topic_application: { anchor: author, align: right, dy_mm: -11, width_mm: 30, page: 1, x_mm: 165, y_mm: 201 }
        # Report title page, "Signature, date": the box at the left end of the line, the date at the right end.
        report:            { anchor: author, align: left, dx_mm: 1, dy_mm: -11, width_mm: 28, page: 1, x_mm: 120, y_mm: 223 }
      default_dates:
        report:
          - { anchor: author.date_numeric, align: right, dx_mm: -1, width_mm: 20 }
    - id: supervisor
      default_placement: { page: 1, x_mm: 110, y_mm: 130, width_mm: 40 }
      placements:
        # Project description, item 6: the anchor at the start of the date row, the box in the empty cell above it.
        project_proposal:  { anchor: supervisor, align: left, dx_mm: 30, dy_mm: -22, width_mm: 40, page: 1, x_mm: 110, y_mm: 131 }
        topic_application: { anchor: supervisor, align: right, width_mm: 28, page: 1, x_mm: 168, y_mm: 177 }
      default_dates:
        # The Russian row "« __ » ______ 2026 г." and the English "__.__.2026": a mark whose anchor is not in the build is not placed.
        project_proposal:
          - { anchor: supervisor.day }
          - { anchor: supervisor.month_word }
          - { anchor: supervisor.month_number }
    - id: academic_supervisor
      # The consent line is printed only when the supervisor is not from HSE.
      default_placement: { anchor: academic_supervisor, align: right, width_mm: 28, page: 1, x_mm: 168, y_mm: 216 }
```

| Field | Meaning | Default |
|---|---|---|
| `anchor` | anchor id in the document: `supervisor` for a signature, `supervisor.day` for a date mark | required |
| `align` | how the box sits on the line: `left` (left edges together), `center`, `right` (right edges together) | `center` |
| `dx_mm` | horizontal shift after alignment, -200 to 200 | 0 |
| `dy_mm` | top of the box relative to the line, negative is higher, -287 to 287 | -10 for a signature; minus the height for a date mark (the mark stands on the line) |
| `width_mm` | box width: 10 to 200 for a signature | the line width, at least 10 for a signature |
| `height_mm`, `format` | for a date mark: height 2 to 20 and the format | 5; the anchor part if it is a format |
| `page`, `x_mm`, `y_mm` | fallback place in mm (with `width_mm`) while the build anchors are unknown | none: no place without anchors |

How the Studio places it: the build anchors are known and the anchor is there, the box follows the line; known but the anchor is missing, so the document has no such row, and there is no place; unknown (the document is not built, it was built by an older runner, the PDF came from the local Studio), so the fallback place in mm if it is set, otherwise no place. An uploaded PDF of your own gets no anchored place at all: a person places it. A date mark whose anchor is not in the build is not placed, so one entry covers both the Russian and the English date row. An anchored `default_placement` needs the full fallback place in mm: every Studio version reads it.

After every build the template places nobody moved follow the lines of the new build; if the line is gone, the place is switched off. Manual places, documents on a signing route (their place changes only with "Send a new version"), documents with an e-signature over the frozen PDF and uploaded PDFs are left alone.

#### `anchor_macros` wrappers

A template usually draws its signature lines with its own macro, and the anchor is easier to put inside it. The wrapper takes the anchor name as its first optional argument and prints the line as before without it. From `hse-cs-sse` 2026.1.5:

```latex
% topic_application.tex: a "Signature" line with the slot anchor
\newcommand{\hseSignField}[3][]{%
  \begin{minipage}[t]{#2}\centering
    \if\relax\detokenize{#1}\relax\else\hseSignAnchor[\linewidth]{#1}\fi%
    \rule{\linewidth}{0.4pt}\\[-2pt]{\footnotesize\itshape #3}
  \end{minipage}}
\newcommand{\hseSupervisorSign}[1]{\hseSignField[supervisor]{0.15\textwidth}{#1}}

% common/meta.tex: the date row with day and month anchors; without common/anchors it prints as before
\newcommand{\hseIfAnchor}[2]{\if\relax\detokenize{#1}\relax\else\ifdefined\hseDateAnchor#2\fi\fi}
\newcommand{\signdateblank}[1][]{«\hseIfAnchor{#1}{\hseDateAnchor[0.8cm]{#1}{day}}\rule{0.8cm}{0.4pt}» \hseIfAnchor{#1}{\hseDateAnchor[2.5cm]{#1}{month_word}}\rule{2.5cm}{0.4pt} \hseFormYear~г.}
```

List the wrapper names in `signatures.anchor_macros` (without the backslash): the linter counts a `\hseSignField[supervisor]` call as the `supervisor` anchor and takes a wrapper's date parts from its definition in the document files or in `common/` (for `\signdateblank[supervisor]` these are `supervisor.day` and `supervisor.month_word`). If the same line is on both the Russian and the English page of one file, move it into its own macro, like `\hseSupervisorSign` above: otherwise the anchor appears twice in the file and the linter warns about the repeat.

#### Team project: a line for every author

In a team the `per_author` slot is copied per author (`author--<slug>`), and a shared document (`scope: shared`, the shared technical specification for example) is signed by every author. If the template puts the same `author` anchor on each author's line, the Studio sees one anchor, so it does not set the pack place on the shared document: every author would land in the same box.

To place each author on their own line, put an anchor with the author's slug on that line: the slot name, two underscores and `{{ a.slug }}` in the loop over the authors. The ESPD approval sheet, the "Executors" block in `common/meta.tex.j2`:

```latex
((* for a in project.authors *))
студент группы {{ a.group | default('') | texesc }}

\hseSignAnchor[7cm]{author__{{ a.slug }}}\rule{7cm}{0.4pt} {{ a.name | texesc }}

\signdateblank
((* endfor *))
```

- Nothing changes in `version.yaml`: the entry stays `anchor: author`, and the Studio takes each author's own `author__<slug>` line. A date mark on the `author.day` anchor takes `\hseDateAnchor[8mm]{author__{{ a.slug }}}{day}` the same way.
- The anchor name may come through your own macros: a loop over authors in `common/` passes `author__{{ a.slug }}` as an argument and `\hseSignAnchor{#2}` sits in the row macro. The linter expands `\newcommand` macros starting from the document's files and the shared files it includes (`\input`).
- A wrapper from `anchor_macros` works too: `\authorsignatureline[author__{{ a.slug }}]{7cm}`, if the wrapper takes the anchor name as its first optional argument.
- Personal documents and solo projects keep the `author` anchor: lines per author are only needed where a page has more than one author.
- A double underscore in an anchor name is reserved for this separator; the whole name is at most 40 characters (a slug made from a surname fits).
- Older pack versions with one `author` anchor work as before: the team places the boxes on the shared document, and the linter warns. Once the sources of the shared document (or `common/`) put an anchor on every author, the warning goes away.
- In the Pack Studio the slot box on such a build sits on the first author's line: there is one entry for everyone, move it and every author's place moves. `pack_signature_check` and `pack_signature_render` show a box for every author (`author--<slug>`).

#### Fallback place

The `page`, `x_mm`, `y_mm` fields together with `width_mm` on an anchored entry are the fallback place: the Studio puts the box there while the build lines are unknown. That happens if the document is not built yet, if a runner older than 0.27.0 built it, or if the PDF was uploaded to the server from the local Studio. The fallback place works in Studios before 0.27.0 too: they read an entry with it as a plain place in mm, and drop an anchored entry without millimetres in favour of `default_placement`.

- Take the fallback place from the most common layout. In `hse-cs-sse` 2026.1.5 it is the Russian application without the consultant line, with millimetres taken from a build.
- An anchored `default_placement` without a full fallback place is a linter error: image upload and the signer page read it in every Studio version.
- Date marks can do without a fallback place. The course project has none on purpose: the Russian and English date rows differ, and a fallback mark would land on the wrong row. Without a fallback place the mark simply appears after a build.
- If the build lines are known and the anchor is missing, the fallback place does not apply: the document has no such line, so there is no place.

#### Reproducible build

Anchors do not change the PDF: `\savepos` and `\write` put nothing on the page, and PDFs with and without anchors are byte for byte the same. So a patch version that only adds anchors does not give "There are changes" on documents out for signing. The patch class check lets `common/anchors.tex` and anchor calls through as file changes.

To keep the PDF the same between builds too, the Studio calls latexmk with `-latexoption=-output-comment=hse-doc-studio`. Without it TeX writes the build date and minute into the XDV header, and xdvipdfmx puts them into the document `/Creator` when the document has no hyperref. A document rebuilt without edits in a different minute then gave a different PDF and a false "There are changes". If you compare PDFs of two pack versions outside the Studio, pass latexmk the same option and `SOURCE_DATE_EPOCH`. On the server runners 0.27.0 and newer build this way.

You do not need to place boxes by millimetres by hand: build a document with anchors, drag the box on the Signatures tab and choose "Copy as template preset" in the "⋯" menu. An anchored template place goes into the fragment as the pack entry as is, and a manual place is written relative to the slot anchor on the same page (`align: left`, `dx_mm`, `dy_mm`) with a `# by the build:` comment and the millimetres of this build. If the build has no anchors, the place is written in mm with a `# no anchor` comment.

The linter checks that every anchored entry has an anchor call or a call of a wrapper from `anchor_macros` with that name in the document files or in `common/`, that `common/anchors.tex` exists and the document loads it, and that an anchored `default_placement` has its fallback place. An author anchor `author__{{ a.slug }}` covers an entry on the `author` anchor. It warns when an anchor name in the sources is not a catalog slot id (a typo) and when one name appears twice in a file (the place follows the first one). The linter does not see an `\if` around an anchor: build the document with every combination of the data and check the boxes on the Signatures tab.

## For pack authors: the class of a new version

The pack linter works out the class of a new version from its contents: it compares the version with the previous released version of the template. There are two kinds of rules.

- **Hard** rules set the minimum. A new document, field, field group, form, submission profile, checkpoint item, signature slot, check rule or check file, language, work kind, staffing or build setup (`engine`, `latex_packages`, `dynamic_includes`) is minor. Removing a document, field, profile, slot or form is minor too, and major is suggested until there is a data migration declaration. Signing presets (a slot `default_placement` included), deadline hints and the texts of labels and hints are patch.
- **Soft** rules only suggest a class. Edits to template files and check settings are patch, and the author may raise them to minor. A change to `methods` of an item or to field defaults suggests minor. A new optional field (`required_at: never`, no `default` and no `auto`) suggests patch when it keeps the output while empty.

The version number and `release.kind` cannot be softer than the minimum: the linter reports such a version as an error. When a soft rule suggests more than you release, the linter warns. Explain the choice in `release.note`, and the explanation goes into the PR description:

```yaml
release:
  kind: patch
  note: "Signing methods narrowed to what SmartLMS requires: a fix, not a new requirement."
```

The linter checks a version that is not in `releases.yaml` and the last one entered there: a release enters the version in the same PR. Older released versions are not checked after the fact.

## For pack authors: the `hse-doc-studio pack` command {#pack-cli}

The command works on a packs folder without the Studio and without TeX. A directory for `lint` and `check` is a version, a template, a pack or a folder of packs; `<template>` is the `templates/<template>/` directory.

| Command | What it does |
|---|---|
| `pack lint <dir>...` | the linter for every version under the directory, the class of an unreleased version included |
| `pack check <dir>... [--base REF]` | the linter, immutability of released versions (`releases.yaml`), manifest schemas, the class of unreleased versions and parsing by the loader of this Studio: a pack, template or version the catalog will not show (a manifest not parsed, `manifest_format` newer than the Studio, an id that differs from the folder name) is an error. With `--base origin/master` the released versions are those in `releases.yaml` of the base branch, and the entry of a version released there cannot be removed or recomputed `pack check` also checks the outcome: the scenario files `scenarios/<id>.yaml` (the schema `contracts/pack/scenario.schema.json`, the file name is the `id`; a format violation is an **error**), the outcome linter for unreleased versions and the newest version of the template (rule errors only for unreleased ones, in a released version they are warnings, info is not printed) and a run of the scenarios on the newest version that matches their `versions`, and for snapshots by version line on the newest version of each line (a failed assertion, a snapshot mismatch and inputs that do not fit the version are **warnings**: CI prints them and does not fail until the scenario is updated deliberately). The report ends with a line per template: how many scenarios passed and the rule coverage, in `--json` it is the `scenarios` key. The rules: [Outcome linter and coverage](../pack-studio/index.md#outcome-lint) |
| `pack classify <template> [<base>] <new>` | the class of a new version with its reasons; without a base it compares with the previous released version |
| `pack new-version <template> [--from V] [--to V] [--class C]` | a copy of the latest version (or `--from`) under the number `--to` or by the class `--class` (patch, minor, major; patch by default): patch and minor count from the latest version, major is `<year+1>.1`. Only `id`, `status: beta` and `released_at` change in the copy; the `release` block is removed, `changes` and `breaking_changes` are empty, all other bytes stay the same |
| `pack freeze <template> <version> [--release] [--default] [--kind K] [--replace]` | a release: `--release` sets `status: stable`, `released_at` to today and `release.kind`, `--default` makes the version the template `default_version`, then the linter and schemas run and the version goes into `releases.yaml`. On an error every edit is undone. `--replace` recomputes the entry of the last entered version while the release is not merged (with `--base`, only for a version that is not in the base) |
| `pack ci init [<repository>] [--provider P]` | puts a CI file into a packs repository (GitHub Actions or GitLab CI), see [below](#pack-ci) |

The usual course: `pack new-version`, edits and `changes` notes, `pack classify` (if the class is above the number, run `pack new-version --class minor` again or set `release.kind` and `release.note`), `pack freeze --release --default`, `pack check`.

The release class in `releases.yaml` is `--kind`, else `release.kind`, else the class of the number. It cannot be softer than the class of the number. A schema error in a released version is a warning: only a new version fixes such a version.

`--json` prints one JSON object to stdout, `--strict` makes `lint` and `check` treat warnings as errors too. Exit codes: 0 all fine; 1 errors found, the number is softer than the class or the command refused; 2 wrong arguments, a directory not found or a git ref not resolved. The old `python -m hse_doc_studio.infra.template.pack_lint` works as `pack lint`.

### CI for a packs repository { #pack-ci }

`hse-doc-studio pack ci init` in the root of your packs repository puts a ready CI file there:

- `--provider github` (default): `.github/workflows/hse-packs.yml`, runs on PRs, pushes to the main branch and by hand;
- `--provider gitlab`: `.gitlab-ci.yml`, the `hse-packs` job on MRs, the main branch and runs from the web interface.

The job runs `hse-doc-studio pack check <packs folder>` in the published Studio image of the same version as the command (`ghcr.io/alexeyshalaev/hse-doc-studio:<version>`). On a PR or MR the released versions come from the base branch (`--base`). No TeX and no secrets are needed. Options: `--packs-path` (`packs` by default), `--image`, `--branch` (the main branch for GitHub, from `origin/HEAD` by default), `--stdout` (print only), `--force` (replace the file). An existing file is left alone without `--force`: `.gitlab-ci.yml` may hold your own jobs, so print the file with `--stdout` and move the job yourself. After a Studio update run the command again with `--force` to put the new image into CI.

Without a Python install the command is in the same image:

```bash
docker run --rm -v "$PWD:/repo" -w /repo --user "$(id -u)" ghcr.io/alexeyshalaev/hse-doc-studio:<version> \
  hse-doc-studio pack ci init
```

In the Studio repository the `Packs · Check` job of the same CI checks the packs: `pack check` against the base branch on every change to `packs/`, without TeX or a database.

## For pack authors: one-line texts { #flow-texts }

In a one-line YAML mapping an unquoted comma ends the value. `{ ru: Моноширинный шрифт (код, листинги), en: Monospace font }` gives the label “Моноширинный шрифт (код” and a stray key “листинги)”, and the interface shows the truncated label. Quote a text with a comma:

```yaml
label: { ru: "Моноширинный шрифт (код, листинги)", en: Monospace font }
```

The linter checks `version.yaml`, `checks/*.yaml` and the documents' `doc.yaml`. In a mapping with `ru` or `en`, a key that is not a language code or has no value, and an unquoted `ru`/`en` value with an unpaired bracket, are errors. As with the version class, the linter checks a version that is not released and the last one entered in `releases.yaml`; for older released versions this is a warning, and the fix ships as a new patch version (as `hse-cs-sse/coursework` 2026.1.6, `hse-cs-se/coursework` and `vkr` 2026.1.2, `hse-cs-se/pp` 2026.1.1 did). The classifier treats the quoting fix as a text edit, which is a patch.
