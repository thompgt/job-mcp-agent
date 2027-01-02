# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- MongoDB as an optional store for everything CareerCraft keeps, with the
  `[mongodb]` extra and `CAREERCRAFT_MONGODB_URL`. SQLite is still the default.
- `ParsedResume` keeps the summary, certifications, awards, publications,
  interests, other education lines, and the skills section with its categories,
  wording and order. These were dropped before.
- Key terms from a job description, each with a weight, the line it came from,
  and whether it is required, preferred or only mentioned. Terms outside the
  skill vocabulary are found too.
- Pasted job descriptions can be stored as jobs, and are never pruned.
- Resume prioritisation for one job: bullets and projects are ordered by what the
  posting asks for, roles keep their order, and the weakest bullets are trimmed
  to fit a page. Every move and cut is listed with its reason.
- Skills section tailoring: relevant skills move forward, and skills the resume
  shows but does not list are proposed with the line that shows them. Skills it
  does not show are reported as gaps and cannot be added.
- Bullet rewording towards a job, written by a local model or by the calling model
  from a brief. Each rewrite is checked in code, and one that adds a figure, skill,
  name or level of responsibility is rejected. New words are listed for review.
- Tailored resumes can be saved, reviewed change by change and exported as Markdown,
  HTML or Word. New MCP tools: `analyze_job_fit`, `tailor_resume`, `apply_tailoring`
  and `export_resume`, with a `tailor_resume_workflow` prompt and `/api/tailor` routes.
- A Tailor step in the web UI. Cover letters can use the tailored version.
- `ParsedResume` keeps the section order and other header details, such as a city.
- `careercraft import-profile` reads a resume kept as JSON, such as a portfolio's data
  file, and `careercraft skills-report` compares its skills list with saved jobs.

### Changed

- The check on reworded bullets is stricter. It now refuses a figure moved to
  another subject, a reversed "from … to", a lost "not", "helped" or "up to", work
  described as further along than it was, and any new word the original does not
  explain. It also accepts equal figures such as `$1.5M` and `$1,500,000`.
  `evals/rewrites` measures it on labelled pairs.
- CI runs unit tests, lint and type checks only. The PyPI release workflow is gone,
  and MongoDB tests run locally with `pytest -m requires_mongodb`.

### Fixed

- Resume bullets without a closing full stop no longer merge, and a short one
  no longer becomes an employer or a project.
- Title-first roles, promotions within one employer, and employers with dates on
  the same line are parsed as written.
- PDF text on one visual line, such as a title with right-aligned dates, stays
  together, and bold text is detected.
- A second experience section is added to the first instead of replacing it, and
  `C++` is no longer rewritten as `C + +`.
- Job descriptions keep their headings and lists. A degree under "Nice to have"
  does not hide a job from candidates without it.
- Skills from `CAREERCRAFT_SKILL_VOCAB_PATH` are recognised in postings, not only
  in resumes.
- SQLite connections are closed after each operation.
- Bullets in Word resumes are recognised when Word draws them from a list style.
- Degrees are matched as whole words. "BS Information Systems" no longer reads as
  a master's, and a posting asking for an "information systems degree" no longer
  counts as requiring one.
- Whether a candidate is early-career depends on years worked, read from each
  role's dates, not on how many roles are listed. Someone with two long jobs no
  longer has senior roles filtered out.
- "Excel in a fast-paced team", "react quickly", "spark ideas" and "job security"
  no longer count as skills. Those words need a capital, a list or a telling
  neighbour, such as "MS Excel" or "information security".

## [0.1.0] — 2026-07-26

First release as a packaged MCP server. This is a rewrite; the tag
`v0-legacy` marks the last commit of the previous codebase.

### Added

- **MCP server** with seven tools (`search_jobs`, `get_job`, `parse_resume`,
  `list_resumes`, `match_jobs`, `generate_cover_letter`, `save_job`), seven
  resources and three prompts, over stdio or streamable HTTP.
- **`careercraft-mcp` / `careercraft` console scripts**, installable with
  `uvx` or `pipx`. `careercraft doctor` reports what an install can do and
  the exact command to enable what it cannot.
- **Letter briefs.** When no local model is reachable,
  `generate_cover_letter` returns grounded themes, evidence and a paragraph
  plan for the calling model to write from, instead of failing.
- **Missing-skills reporting.** Every match names the skills a posting asks
  for that the resume does not mention.
- **Optional extras** — `[pdf]`, `[nlp]`, `[ocr]`, `[embeddings]`, `[api]` —
  so the base install is ~75 MB rather than ~3 GB, with keyword matching as a
  genuine default rather than a degraded fallback.
- **HTTP API** and OpenAPI schema behind the `[api]` extra.
- **SQLite storage** in the platform data directory, WAL mode, schema
  versioned by `PRAGMA user_version`.
- Path allow-listing, streamed uploads with the size cap enforced as bytes
  arrive, and a bind-safety guard that refuses to expose an unauthenticated
  server on a routable interface.
- 211 tests, including one that spawns the real console script and asserts
  every byte on stdout is a JSON-RPC frame.

### Changed

- **Job ids are content-addressed on title, company and URL** rather than on
  the whole payload. Previously any upstream edit — a reformatted
  description, a changed view counter — minted a new id and the same posting
  reappeared as a duplicate.
- **Providers raise instead of returning `[]`.** A failed fetch and an empty
  result set are now distinguishable, so a model can no longer report "no such
  roles exist" when the job board was simply down.
- **Failed tools raise `ToolError`** carrying the remedy, instead of returning
  `{"status": "error"}` inside a success frame that reads to the calling model
  as a result.
- **Matching thresholds are comparable across strategies.** The keyword path
  now produces a TF-IDF cosine blended with skill coverage, so `min_score`
  means the same thing whichever strategy runs.
- One HTTP client per provider for the process lifetime, rather than one per
  call — constructing an `AsyncClient` loads a TLS trust store, roughly 0.8s
  per search on Windows.

### Removed

- MongoDB, replaced by SQLite. The one collection in use was
  `{source_hash, payload}`.
- LangChain, replaced by direct calls to the Ollama HTTP API — ~120 MB of
  dependencies for one `invoke()` against a single JSON endpoint.
- The duplicate implementations: two MCP servers, three FastAPI apps and two
  UIs, which had already drifted into disagreeing with each other.
