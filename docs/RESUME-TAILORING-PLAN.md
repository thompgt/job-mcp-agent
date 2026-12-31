# Resume tailoring plan

Status: proposed.

## Goal

Given a resume and one job description, produce a tailored resume that puts the
most relevant evidence first, uses the posting's wording where the resume
already supports it, and lists what is missing. The user reviews every change
before exporting.

## What exists today

| Capability | Today |
|---|---|
| Key terms from a job description | Partly: a fixed skill vocabulary, with no weights and no required/preferred split |
| Matched and missing skills | Yes, in `match_jobs`, the API and the web UI |
| Prioritising roles, projects and bullets | No |
| Rewriting bullets | No: the `resume_feedback` prompt only asks for advice in chat |
| Tailored skills section | No |
| Resume export | No |

Cover letters are tailored to a job. Resumes are not.

## Rules

1. **Nothing invented.** No new employers, dates, numbers or skills. This is
   checked in code, not only requested in a prompt.
2. **A gap stays a gap.** A skill the resume does not evidence is reported and
   never added to the skills section.
3. **Works without a model.** Ranking, reordering, skills and export are
   deterministic. Rewriting is optional.
4. **The original is never overwritten.** A tailored version is a separate
   record linked to its resume and job.
5. **Resumes stay on the user's machine.** Tailored versions are never
   published, since they reveal where someone is applying.

## Phase 0: prerequisites

- [x] Get CI green. The last run fails on `ResourceWarning: unclosed database`
      from SQLite connections, which `filterwarnings = ["error"]` makes fatal.
      Find what leaves them open; do not silence the warning.
- [x] Fix bullet parsing in `core/resume/parse.py`. Markers are stripped before
      wrapped lines are rejoined, so bullets without a closing full stop merge
      and a short one can become a fake employer. Keep the marker as a boundary
      in both the experience and project parsers.
- [x] Preserve summary, certifications, awards and grouped skills in
      `ParsedResume` as optional fields. They are dropped today, so an export
      would lose them.
- [x] Add regression fixtures (synthetic only) for each case above.

**Done when:** a three-bullet role without full stops parses to one employer and
three highlights, no detected section is lost, and CI passes.

## Phase 1: job description key terms

- [x] Accept a pasted job description as well as a stored `job_id`. Today only
      jobs returned by the search provider can be used.
- [x] Keep line breaks when cleaning posting HTML (`core/jobs/jobicy.py`), so
      requirement headings and lists survive.
- [x] Add `core/tailoring/keywords.py`, returning
      `KeyTerm{term, kind, weight, requirement, source_quote}`:
  - `kind`: skill, tool, domain or responsibility
  - `requirement`: required, preferred or mentioned, from the nearest heading
    and cues such as "must have" and "nice to have"
  - `weight`: requirement level first, then frequency and position
- [x] Combine the skill vocabulary with frequent multi-word phrases, so terms
      outside the vocabulary (for example "Salesforce CRM") are found.
- [x] Use an alias map (`k8s` = Kubernetes, `Postgres` = PostgreSQL), and pass
      the user's custom vocabulary to the job side, which currently ignores it.

The service methods are `add_job` and `job_key_terms`. The tools, routes and UI that
expose them come with phase 5.

**Done when:** labelled synthetic postings give the expected required and
preferred terms, including terms outside the vocabulary.

## Phase 2: description prioritisation

- [x] Add `core/tailoring/rank.py`. Score each bullet by the weighted key terms
      it evidences, with small boosts for a measurable result and recency. Reuse
      the TF-IDF scorer for similarity.
- [x] Reorder **bullets within a role** by score. Keep **roles in date order**,
      as recruiters and applicant tracking systems expect.
- [x] Reorder **projects** by score, since their order carries no chronology.
- [x] Fit a length budget (default one page): trim the weakest bullets first,
      keep at least one per role, and list everything trimmed.
- [x] Attach a reason to each move, such as "matches required: Kubernetes, SQL".
- [x] Report coverage before and after against the **full** resume text. The
      existing match score reads only two bullets per role, so reordering alone
      would change it.

**Done when:** output is deterministic, no bullet disappears without being
listed, and roles stay in date order.

## Phase 3: skills section

- [x] Sort each key skill into one of three groups:
  - **Listed:** already in the skills section; move it forward.
  - **Evidenced but unlisted:** appears in a bullet; propose adding it and show
    that bullet.
  - **Gap:** not evidenced; report only.
- [x] Keep the user's categories. Order categories, then items, by relevance.
- [x] Use the posting's spelling only for a true alias.

**Done when:** a test shows that a gap skill can never reach the output.

## Phase 4: optional rewriting

- [x] Follow the cover-letter fallback: Ollama if available, otherwise a
      structured brief for the MCP host's model, otherwise leave the text as is.
      Default to the brief, because the default 1B local model is weak at
      faithful rewriting.
- [x] Rewrite one bullet at a time, given only that bullet and its supported key
      terms. Reuse the existing prompt-injection fence for job text.
- [x] Add `core/tailoring/verify.py`. Reject a rewrite containing a number,
      skill or proper noun that is absent from the source bullet, and fall back
      to the original.
- [x] Run rewrites returned by the host model through the same check.

The check catches invented facts of those kinds. It cannot catch every
overstatement ("helped" becoming "led"), so user review remains required.

**Done when:** adversarial tests with invented metrics, employers and skills, and
a posting containing injected instructions, are all rejected.

## Phase 5: storage, export and interfaces

- [x] Add a `tailored_resumes` table: resume ID, job ID or pasted text, content,
      and changes as `{original, proposed, reason, accepted}`. Include it in the
      delete cascade and in the rule that protects referenced jobs from pruning.
- [x] Export Markdown and HTML in the base install and DOCX through
      `python-docx`. Use a single column with standard headings and no tables,
      for applicant tracking systems. PDF is printed from the HTML.
- [x] Service methods, then thin wrappers:
  - MCP: `analyze_job_fit`, `tailor_resume`, `apply_tailoring`, `export_resume`,
    and a `tailor_resume_workflow` prompt
  - API: `POST /api/tailor`, `GET` and `PATCH /api/tailor/{id}`,
    `GET /api/tailor/{id}/export`
- [x] Web: add a **Tailor** step between Match and Letter, with key-term
      coverage, a before/after view, accept or reject per change, and download.
- [x] Let cover letters use the accepted tailored version.
- [x] Update the exact tool and prompt lists in `tests/mcp/test_server.py`, the
      OpenAPI file and generated types, README, CHANGELOG and capabilities.

**Done when:** paste, review, accept and download works end to end in the web UI
and through MCP with Ollama stopped.

## Phase 6: GitHub Pages

This repo has no Pages site. The portfolio, `thompgt.github.io`, already has a
CareerCraft project page and deploys on every push to `master`, so use that
instead of a second site. Changes there go in a separate pull request.

**Workflow and project page** (`src/content/projects/career-craft.md`)
- [x] Show the new workflow: parse, match, extract key terms, prioritise, update
      skills, review, export.
- [x] Add a before/after example using a synthetic resume and posting.
- [x] Update the stack, tool counts and test counts to the released values.

**Skills and resume data** (`src/data/resume.ts`)
- [x] Move the data to `resume.json`, imported by `resume.ts`, so CareerCraft
      can read it as a master resume. It already has separate bullets and grouped
      skills, so this avoids PDF parsing errors.
- [x] Add `careercraft import-profile resume.json`.
- [x] Add `careercraft skills-report`: across saved jobs, list skills that are
      evidenced but missing from the public list, and those in frequent demand
      but not evidenced. The user edits the public list from this report.
- [x] Validate `resume.json` in `resume.ts` on every build, so a malformed edit
      cannot deploy. This needs no extra workflow step and also runs in development.

A live tool on Pages is out of scope. Pages is static, so it would need a hosted
backend that receives resumes, which breaks rule 5.

**Done when:** the site builds from `resume.json` with unchanged resume content
and the project page describes the released feature.

## Order

Phase 0 blocks everything. Phases 1 to 3 give a useful result without a model.
Phase 5 can start once phase 3 is done; phase 4 can land before or after it.
Phase 6's data move is independent, but the project page waits for the release.
Each phase is its own pull request, with small commits.

## Decisions to confirm

| Decision | Proposed |
|---|---|
| Rewriting model | Keep Ollama only, plus the brief for the host's model |
| Export formats | Markdown, HTML and DOCX; PDF by printing |
| Pages | Extend the portfolio; no hosted tool |
| Length | One page by default, configurable |
