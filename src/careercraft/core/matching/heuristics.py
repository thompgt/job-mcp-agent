"""Seniority and degree filters.

These exist because pure text similarity happily ranks "Principal ML
Architect, PhD required" as the top match for a new graduate. The similarity
is real; the recommendation is useless. Ported from v1 with the naive
``datetime.now()`` replaced by a timezone-aware clock.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from careercraft.core.jobs.text import read_posting
from careercraft.models import Job, ParsedResume

SENIOR_TERMS = (
    "senior",
    "sr.",
    "sr",
    "staff",
    "principal",
    "lead",
    "manager",
    "director",
    "vp",
    "vice president",
    "head of",
    "architect",
)

#: Matched on word boundaries rather than as substrings. Plain ``in`` checks
#: made "architect" fire on "architecture" and "lead" on "lead time", so roles
#: that were not senior at all were dropped from a graduate's results with no
#: way to see why.
_SENIOR_RE = re.compile(
    r"(?<![A-Za-z])(?:" + "|".join(re.escape(t) for t in SENIOR_TERMS) + r")(?![A-Za-z])",
    re.IGNORECASE,
)

#: Phrases where a seniority word is doing a different job. Word boundaries
#: cannot separate "Lead Generation Specialist" — an entry-level sales role —
#: from "Lead Data Engineer", so the phrase is removed before matching.
_NOT_SENIORITY = (
    "lead generation",
    "lead gen",
    "leads",
    "solution architect intern",
    "account manager assistant",
)


def _words(*terms: str) -> re.Pattern[str]:
    """Match any of ``terms``, each a regex fragment, as whole words.

    Degree abbreviations are short enough to sit inside ordinary words: a
    plain ``in`` check finds "ms degree" in "Information systems degree".
    """
    return re.compile(rf"(?<![A-Za-z0-9])(?:{'|'.join(terms)})(?![A-Za-z0-9])", re.IGNORECASE)


#: A dotted abbreviation may carry on, as in "M.S.E." or "B.S.Ed".
_MASTERS_RE = _words(
    r"master's",
    r"masters degrees?",
    r"ms degrees?",
    r"m\.s\.\w*",
    r"m\.sc",
    r"mscs?",
    r"ma degrees?",
    r"m\.eng",
    r"meng",
    r"graduate degrees?",
)
_PHD_RE = _words(r"phds?", r"ph\.ds?", r"doctorates?", r"doctoral degrees?")

#: Phrases that turn a stated degree into a preference rather than a gate.
#: "Master's degree preferred" and "MS or equivalent experience" are not
#: reasons to hide a posting from someone with a bachelor's — treating them as
#: such was dropping ordinary analyst roles from a new graduate's results.
_SOFTENERS = (
    "preferred",
    "prefer ",
    "a plus",
    "plus:",
    "nice to have",
    "nice-to-have",
    "bonus",
    "desirable",
    "ideally",
    "or equivalent",
    "equivalent experience",
    "equivalent practical",
    "advantage",
)

#: A bachelor's named alongside the higher degree means the higher one is an
#: alternative, not a floor.
_BACHELOR_RE = _words(
    r"bachelors?",
    r"b\.s\.\w*",
    r"bs degrees?",
    r"b\.sc",
    r"bscs?",
    r"undergraduate degrees?",
)

#: What a resume calls each degree. Looser than the posting side, because an
#: education entry names a degree outright and "MS" there needs no "degree".
_HELD_DOCTORATE_RE = _words(
    r"phds?", r"ph\.d", r"doctor", r"doctorate", r"(?:post)?doctoral", r"dphil"
)
_HELD_MASTERS_RE = _words(
    r"m\.sc", r"msc[si]?", r"ms", r"m\.s\.\w*", r"masters?", r"m\.eng", r"meng"
)
_HELD_BACHELOR_RE = _words(
    r"b\.sc", r"bscs?", r"bs", r"b\.s\.\w*", r"b\.eng", r"beng", r"bachelors?"
)

_SENTENCE_SPLIT = re.compile(r"[.;\n•]")

_YEAR_RE = re.compile(r"(?:19|20)\d{2}")

#: Below this much work outside internships, a candidate is early-career.
JUNIOR_YEARS = 3

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DATE_RE = re.compile(
    rf"(?:\b(?P<name>{'|'.join(_MONTHS)})[a-z]*\.?,?\s+|\b(?P<number>0?[1-9]|1[0-2])/)?"
    r"(?<!\d)(?P<year>(?:19|20)\d{2})(?!\d)",
    re.IGNORECASE,
)
_ONGOING_RE = re.compile(
    r"\b(?:present|current(?:ly)?|now|today|ongoing|to date|since)\b|[-\u2013\u2014]\s*$",
    re.IGNORECASE,
)

#: Words, not substrings: "International Sales" is not an internship.
_INTERN_RE = re.compile(
    r"\b(?:interns?|internship|student|research assistant|teaching assistant)\b", re.IGNORECASE
)
#: An "intern-like" title held for longer than this was a job.
_LONGEST_INTERNSHIP_MONTHS = 24

#: Degree ladder used by both the resume side and the posting side.
UNKNOWN, BACHELOR, MASTER, DOCTORATE = 0, 1, 2, 3


def job_is_senior(job: Job) -> bool:
    """Whether the title or the board's own level marks this as senior.

    The description is deliberately not consulted: almost every posting
    mentions senior colleagues, senior stakeholders or a senior leadership
    team, and none of that says anything about the role being advertised.
    """
    combined = f"{job.title} {job.level}".lower()
    for phrase in _NOT_SENIORITY:
        combined = combined.replace(phrase, " ")
    return bool(_SENIOR_RE.search(combined))


def _demands_degree(text: str, degree: re.Pattern[str]) -> bool:
    """Whether ``text`` makes ``degree`` a requirement, not a preference.

    Checked one clause at a time. A posting routinely says "Bachelor's degree
    required; Master's preferred" in a single sentence, and reading the whole
    description as one blob turns that into a hard master's gate.
    """
    clauses = [
        clause
        for statement in read_posting(text)
        # Under "Nice to have", nothing is a requirement.
        if statement.section != "preferred"
        for clause in _SENTENCE_SPLIT.split(statement.text.lower())
    ]
    for clause in clauses:
        if not degree.search(clause):
            continue
        if any(soft in clause for soft in _SOFTENERS):
            continue
        if _BACHELOR_RE.search(clause):
            continue  # named as one option among several
        return True
    return False


def job_requires_masters(job: Job) -> bool:
    return _demands_degree(f"{job.title}.\n{job.description}", _MASTERS_RE)


def job_requires_phd(job: Job) -> bool:
    return _demands_degree(f"{job.title}.\n{job.description}", _PHD_RE)


def highest_degree(resume: ParsedResume) -> int:
    """Infer the candidate's highest degree from the education section."""

    def classify(text: str) -> int:
        if _HELD_DOCTORATE_RE.search(text):
            return DOCTORATE
        if _HELD_MASTERS_RE.search(text):
            return MASTER
        if _HELD_BACHELOR_RE.search(text):
            return BACHELOR
        return UNKNOWN

    return max(
        (classify(f"{entry.degree or ''} {entry.text}") for entry in resume.education),
        default=UNKNOWN,
    )


def graduation_year(resume: ParsedResume) -> int | None:
    years: list[int] = []
    for entry in resume.education:
        years.extend(int(y) for y in entry.years if y.isdigit())
        years.extend(int(m.group(0)) for m in _YEAR_RE.finditer(entry.text))
    return max(years) if years else None


def _months_worked(period: str | None, now: datetime) -> set[int] | None:
    """The calendar months a role covers, counted from year 0.

    ``None`` means the period is missing or cannot be read, which is not the
    same as a role that lasted no time.
    """
    text = period or ""
    dates = list(_DATE_RE.finditer(text))
    if not dates:
        return None
    this_month = now.year * 12 + now.month - 1

    def month_of(date: re.Match[str]) -> int | None:
        if date["name"]:
            return _MONTHS.index(date["name"].lower())
        return int(date["number"]) - 1 if date["number"] else None

    first, last = dates[0], dates[-1]
    start = int(first["year"]) * 12 + (month_of(first) or 0)
    if _ONGOING_RE.search(text):
        end = this_month
    elif len(dates) == 1 and re.search(r"\d", _DATE_RE.sub("", text)):
        return None  # "2015-19": there is an end date, in a form not read here
    else:
        year, month = int(last["year"]), month_of(last)
        if month is not None:
            end = year * 12 + month
        elif year == int(first["year"]):
            end = year * 12 + 11
        else:
            # "2019 - 2021" is two years, not three.
            end = year * 12 - 1
        if end < start:
            return None
    return set(range(start, min(end, this_month) + 1))


def candidate_is_junior(resume: ParsedResume, *, now: datetime | None = None) -> bool:
    """Whether to treat the candidate as early-career.

    Decided by time worked: the months covered by dated roles, with
    overlapping roles counted once and internships left out.

    Deliberately conservative in one direction: any senior-sounding title in
    the work history disqualifies the label outright, because wrongly
    filtering senior roles out of a senior person's results is far more
    damaging than leaving a few senior roles in a graduate's. For the same
    reason a job whose dates cannot be read is assumed to be a long one,
    unless the candidate has only just graduated.
    """
    titles = " ".join(entry.title for entry in resume.experience)
    if _SENIOR_RE.search(titles):
        return False

    if highest_degree(resume) >= MASTER and len(resume.experience) > 1:
        # A master's or doctorate still counts as junior only if there is
        # essentially no work history behind it.
        return False

    now = now or datetime.now(timezone.utc)
    year = graduation_year(resume)
    recently_graduated = year is not None and year >= now.year - 2

    worked: set[int] = set()
    undated_job = False
    for entry in resume.experience:
        months = _months_worked(entry.period, now)
        if _INTERN_RE.search(entry.title) and len(months or ()) <= _LONGEST_INTERNSHIP_MONTHS:
            continue
        if months is None:
            undated_job = True
        else:
            worked |= months

    if recently_graduated and year is not None:
        # Jobs held alongside a degree do not make a new graduate senior, but
        # a career that came before it does.
        worked -= set(range((year - 4) * 12, year * 12 + 6))

    if len(worked) >= JUNIOR_YEARS * 12:
        return False
    return recently_graduated or not undated_job


def filter_jobs(
    resume: ParsedResume,
    jobs: list[Job],
    *,
    filter_seniority: bool = True,
) -> tuple[list[Job], int]:
    """Drop postings the candidate is structurally ineligible for.

    Returns ``(kept, dropped_count)``.
    """
    kept, dropped = filter_jobs_explained(resume, jobs, filter_seniority=filter_seniority)
    return kept, sum(dropped.values())


def filter_jobs_explained(
    resume: ParsedResume,
    jobs: list[Job],
    *,
    filter_seniority: bool = True,
) -> tuple[list[Job], dict[str, int]]:
    """As :func:`filter_jobs`, but with a breakdown of why postings went.

    On a real search this filter can remove most of the pool — a query for
    "data" returns a great many Senior and Director roles — and "46 filtered
    out" with no reason reads like a bug. The breakdown is what makes the
    number believable, and tells the user whether to turn the filter off.
    """
    if not filter_seniority:
        return list(jobs), {}

    junior = candidate_is_junior(resume)
    degree = highest_degree(resume)

    kept: list[Job] = []
    dropped: dict[str, int] = {}
    for job in jobs:
        reason: str | None = None
        if junior and job_is_senior(job):
            reason = "senior or management roles"
        elif degree <= BACHELOR and job_requires_phd(job):
            reason = "roles requiring a doctorate"
        elif degree <= BACHELOR and job_requires_masters(job):
            reason = "roles requiring a master's"
        elif degree == MASTER and job_requires_phd(job):
            reason = "roles requiring a doctorate"

        if reason is None:
            kept.append(job)
        else:
            dropped[reason] = dropped.get(reason, 0) + 1
    return kept, dropped
