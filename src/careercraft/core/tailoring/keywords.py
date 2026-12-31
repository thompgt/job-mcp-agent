"""What a job description is asking for, and how strongly.

Two sources are combined. The skill vocabulary is precise and maps aliases to
one name. Phrases found in the posting itself cover everything the vocabulary
has never heard of, which for most jobs outside software is nearly all of it.

No model is involved, so the same posting always gives the same terms.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from careercraft.core.jobs.text import Section, Statement, read_posting
from careercraft.core.resume.skills import find_skills
from careercraft.models import KeyTerm, KeyTermKind, Requirement

MAX_TERMS = 40
_MAX_QUOTE = 240

#: Vocabulary entries that name an ability rather than a product.
_ABILITIES = frozenset(
    {
        "Machine Learning",
        "Deep Learning",
        "NLP",
        "Computer Vision",
        "Statistics",
        "Data Analysis",
        "Data Visualization",
        "ETL",
        "CI/CD",
        "Testing",
        "Agile",
        "Microservices",
        "System Design",
        "Security",
        "Technical Writing",
        "Financial Modeling",
        "Quantitative Analysis",
        "Risk Management",
    }
)

_DOMAINS: dict[str, str] = {
    "Fintech": r"fintech|financial technology",
    "Financial Services": r"financial services|capital markets|investment banking",
    "Insurance": r"insurance|insurtech",
    "Healthcare": r"health\s?care|clinical|health\s?tech",
    "Life Sciences": r"life sciences|biotech|pharmaceuticals?",
    "E-commerce": r"e-?commerce|online retail",
    "Education": r"edtech|higher education",
    "Logistics": r"logistics|supply chain",
    "Energy": r"renewable energy|energy sector|utilities sector",
    "Public Sector": r"public sector|government agenc(?:y|ies)",
    "Nonprofit": r"non-?profits?",
    "SaaS": r"saas",
    "Advertising": r"ad\s?tech|programmatic advertising",
    "Gaming": r"video games?|gaming industry",
}
_DOMAIN_RES = [(name, re.compile(rf"\b(?:{rx})\b", re.I)) for name, rx in _DOMAINS.items()]

# ------------------------------------------------------------ requirement cues

_OPTIONAL_CUE = re.compile(
    r"nice[\s-]to[\s-]have|\bpreferred\b|\bpreferably\b|\ba (?:big |huge |strong )?plus\b"
    r"|\bbonus\b|\bideally\b|\bdesir(?:ed|able)\b|\badvantage(?:ous)?\b|\bhelpful\b"
    r"|\boptional\b|\bnot (?:strictly )?(?:required|necessary|essential)\b",
    re.I,
)
_REQUIRED_CUE = re.compile(
    r"\brequired\b|\brequires?\b|\bmust\b|\bessential\b|\bmandatory\b|\byou(?:'ll)? need\b"
    r"|\bminimum\b|\bat least \d|\b\d+\+? years\b",
    re.I,
)
#: "Strong Python, Rust a plus" is only about Rust, unlike "Python, Rust preferred".
_LAST_ITEM_ONLY = re.compile(r"\b(?:plus|bonus|helpful|advantage(?:ous)?)\b", re.I)
_WAIVED_CUE = re.compile(r"\bno\b[^.;]{0,80}\b(?:required|necessary|needed)\b", re.I)

_SECTION_REQUIREMENT: dict[Section, Requirement] = {
    "required": "required",
    "preferred": "preferred",
}
_RANK: dict[Requirement, int] = {"required": 2, "preferred": 1, "mentioned": 0}

#: The weight range of each level. They do not overlap, so a bonus skill can
#: never outrank a required one however often the posting repeats it.
_BANDS: dict[Requirement, tuple[float, float]] = {
    "required": (0.7, 1.0),
    "preferred": (0.4, 0.65),
    "mentioned": (0.1, 0.35),
}

# --------------------------------------------------------------- phrase words

#: Words that end a phrase: grammar, and the filler postings are made of.
_FILLER = frozenset(
    """
    a an the and or but if then than that this these those of in on at to for with by from as is
    are was were be been being have has had do does did will would shall should can could may
    might must not no we you your our their his her its it they them he she i me my us who whom
    which what when where why how all any both each few more most other others some such only own
    same so too very just also about into over under again once here there while across within
    through between among per via using including include includes included etc eg ie e.g i.e
    ability able strong excellent good great solid proven demonstrated deep broad extensive
    relevant related similar equivalent basic advanced working hands-on practical professional
    prior previous exceptional outstanding effective successful high highly new modern large
    small various multiple different key several complex fast-paced dynamic exciting
    experience experienced expertise knowledge understanding familiarity familiar proficiency
    proficient background fluency fluent skills skill skilled comfortable passion passionate
    interest track record degree bachelor bachelors bachelor's master masters master's phd
    diploma certification year years month months day days week time full-time part-time
    required requirement requirements preferred plus bonus nice must-have ideally desirable
    essential minimum least job role position company team teams candidate candidates applicant
    work works world environment environments opportunity opportunities responsibilities
    responsible qualifications people person someone field fields industry technologies technology
    tools tool one two three four five six seven eight nine ten
    build builds building develop develops developing design designing write writing manage
    managing lead leading own owning drive driving support supporting ensure ensuring deliver
    delivering help helping create creating maintain maintaining collaborate collaborating
    partner partnering work use used uses like need needs join looking seeking bring care love
    remote hybrid onsite office location salary employer us uk usa eu emea english
    january february march april june july august september october november december
    monday tuesday wednesday thursday friday
    """.split()  # noqa: SIM905 - readable as a block
)
_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+#&./'-]*")
_LEAD_IN_RE = re.compile(
    r"\b(?:experience|expertise|knowledge|proficien(?:cy|t)|background|familiar(?:ity)?|fluen(?:cy|t)"
    r"|understanding|skill(?:s|ed)?|command|certified|trained|versed)"
    r"\s+(?:with|in|of|using|on)\s+",
    re.I,
)
_DUTY_RE = re.compile(r"^(?:you(?:'ll| will)\s+)?([A-Za-z]{3,})\s+(.+)$", re.I)
_DUTY_END = re.compile(
    r"[,;:.()]|\s(?:to|for|with|by|from|across|in|on|at|that|which|so|using|through|within|while"
    r"|as|into|and)\s",
    re.I,
)
#: Short or English-looking names, accepted only next to another known skill.
_NEIGHBOUR_RE = re.compile(
    r"(?:\b(?:and|or)\s+|[,/]\s*)(Go|R|C|Swift)\b(?!\s*[+#])|\b(Go|R|C)\s+or\b"
)


#: The vocabulary only accepts "ml" inside a list, since resumes also say "5 ml".
_ML_RE = re.compile(r"\bML\b")
_DEGREE_RE = re.compile(r"\b(?:degree|bachelor|master|ph\.?d|diploma)", re.I)
_TRAILING_RE = re.compile(r"((?:[A-Za-z][\w-]*\s+){1,3})(?:experience|skills|background)\b", re.I)


@dataclass(slots=True)
class _Found:
    name: str
    wording: str
    kind: KeyTermKind
    requirement: Requirement
    quote: str
    position: int
    count: int = 1


def extract_key_terms(
    description: str,
    *,
    title: str = "",
    company: str = "",
    extra_terms: tuple[str, ...] = (),
    limit: int = MAX_TERMS,
) -> list[KeyTerm]:
    """The terms a posting asks for, most important first."""
    found: dict[str, _Found] = {}
    order = 0

    def add(name: str, wording: str, kind: KeyTermKind, level: Requirement, quote: str) -> None:
        nonlocal order
        order += 1
        existing = found.get(name.lower())
        if existing is None:
            found[name.lower()] = _Found(name, wording, kind, level, quote, order)
            return
        existing.count += 1
        if _RANK[level] > _RANK[existing.requirement]:
            # Quote the line that sets the requirement, not the first mention.
            existing.requirement, existing.quote = level, quote
            existing.wording = wording

    # A skill in the title is what the job is, whatever the body says.
    for name, start, end in find_skills(title, extra_terms=extra_terms):
        add(name, title[start:end], _kind(name), "required", title.strip())

    excluded = {w.lower() for w in _WORD_RE.findall(company)}
    title_text = f" {title.lower()} "
    for statement in read_posting(description):
        if statement.section == "ignored":
            continue
        quote = _shorten(statement.text)
        for clause, level in _levels(statement):
            terms_found = [
                term
                for part in _chunks(clause)
                for term in _terms(
                    part, statement.section, extra_terms=extra_terms, excluded=excluded
                )
            ]
            for name, wording, kind in terms_found:
                if f" {name.lower()} " in title_text and name.lower() not in found:
                    continue  # the job's own title, not something it asks for
                add(name, wording, kind, level, quote)

    _drop_fragments(found)
    total = max((f.position for f in found.values()), default=1)
    terms = [
        KeyTerm(
            term=f.name,
            wording=f.wording,
            kind=f.kind,
            requirement=f.requirement,
            weight=_weight(f, total),
            count=f.count,
            source_quote=f.quote,
        )
        for f in found.values()
    ]
    terms.sort(key=lambda t: (-t.weight, t.term.lower()))
    return terms[:limit]


def _kind(name: str) -> KeyTermKind:
    return "skill" if name in _ABILITIES else "tool"


def _chunks(text: str, size: int = 1000) -> list[str]:
    """Bound the text analysed at once, so cost grows in line with length."""
    return (
        re.findall(rf"\S.{{0,{size}}}(?:\s|$)|\S{{1,{size}}}", text) if len(text) > size else [text]
    )


def _shorten(text: str) -> str:
    """Cut on a word boundary. The result is still an exact excerpt."""
    return text if len(text) <= _MAX_QUOTE else text[:_MAX_QUOTE].rsplit(" ", 1)[0]


def _weight(found: _Found, total: int) -> float:
    low, high = _BANDS[found.requirement]
    frequency = min(math.log2(1 + found.count) / 2, 1.0)
    earliness = 1 - (found.position - 1) / total
    return round(low + (high - low) * (0.6 * frequency + 0.4 * earliness), 3)


# ---------------------------------------------------------------- requirement


def _split_clauses(text: str) -> list[str]:
    """Split on commas, but not inside brackets."""
    return [c for c in re.split(r",(?![^(]{0,200}\))\s*", text) if c.strip()]


def _cue(text: str) -> tuple[Requirement, int, int] | None:
    for level, rx in (
        ("mentioned", _WAIVED_CUE),
        ("preferred", _OPTIONAL_CUE),
        ("required", _REQUIRED_CUE),
    ):
        if match := rx.search(text):
            return level, match.start(), match.end()  # type: ignore[return-value]
    return None


def _levels(statement: Statement) -> list[tuple[str, Requirement]]:
    """Pair each part of a statement with how strongly it is asked for.

    "Strong SQL and Python required, AWS a plus" holds two answers. A cue at
    the start of a clause covers what follows it ("Must have Python, SQL"), and
    one at the end covers what came before ("Python, SQL required").
    """
    default = _SECTION_REQUIREMENT.get(statement.section, "mentioned")
    out: list[tuple[str, Requirement]] = []
    # A semicolon or "but" starts a new thought, so no cue reaches across it.
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])|;\s*|\s+but\s+", statement.text):
        clauses = _split_clauses(sentence)
        cues = [_cue(clause) for clause in clauses]
        if not any(cues):
            # Keep the sentence whole, so no phrase is cut by the split.
            out.append((sentence, default))
            continue
        carried: Requirement | None = None
        pending: list[str] = []
        for clause, cue in zip(clauses, cues, strict=True):
            if cue is None:
                if carried is None:
                    pending.append(clause)
                else:
                    out.append((clause, carried))
                continue
            level, start, end = cue
            leads = not re.search(r"\w{2,}", clause[:start]) or start < len(clause) - end
            reaches_back = not leads and not _LAST_ITEM_ONLY.search(clause[start:end])
            out.extend((earlier, level if reaches_back else default) for earlier in pending)
            pending = []
            out.append((clause, level))
            carried = level if leads else None
        out.extend((clause, default) for clause in pending)
    return out


# ---------------------------------------------------------------------- terms


def _terms(
    text: str, section: Section, *, extra_terms: tuple[str, ...], excluded: set[str]
) -> list[tuple[str, str, KeyTermKind]]:
    out: list[tuple[str, str, KeyTermKind]] = []
    taken: list[tuple[int, int]] = []

    def free(start: int, end: int) -> bool:
        return not any(start < e and s < end for s, e in taken)

    for name, start, end in find_skills(text, extra_terms=extra_terms):
        if free(start, end):
            taken.append((start, end))
            out.append((name, text[start:end], _kind(name)))
    if out:
        for match in _NEIGHBOUR_RE.finditer(text):
            group = 1 if match.group(1) else 2
            if free(*match.span(group)):
                taken.append(match.span(group))
                out.append((match.group(group), match.group(group), "tool"))
    for name, rx in _DOMAIN_RES:
        if (hit := rx.search(text)) and free(*hit.span()):
            taken.append(hit.span())
            out.append((name, hit.group(0), "domain"))

    for match in _ML_RE.finditer(text):
        if free(*match.span()):
            taken.append(match.span())
            out.append(("Machine Learning", match.group(0), "skill"))

    if section == "about":
        # Company prose is full of names that are not requirements.
        return out

    for start, end in _named_phrases(text) + _described_phrases(text):
        phrase = text[start:end]
        if free(start, end) and not excluded & {w.lower() for w in phrase.split()}:
            taken.append((start, end))
            kind: KeyTermKind = "tool" if any(c.isupper() for c in phrase) else "skill"
            if _DEGREE_RE.search(text):
                kind = "domain"  # a field of study
            out.append((phrase, phrase, kind))

    if section == "duties" and (duty := _duty(text)):
        out.append((duty, duty, "responsibility"))
    return out


def neighbour_skills(text: str) -> list[str]:
    """Short names such as Go, accepted because a known skill is beside them."""
    return [m.group(1) or m.group(2) for m in _NEIGHBOUR_RE.finditer(text)]


def _words(text: str, offset: int = 0) -> list[tuple[str, int, int]]:
    words = []
    for m in _WORD_RE.finditer(text):
        word = m.group(0).rstrip(".'-/&")
        words.append((word, offset + m.start(), offset + m.start() + len(word)))
    return words


def _named_phrases(text: str) -> list[tuple[int, int]]:
    """Product and method names: "Salesforce CRM", "HubSpot", "SOC 2"."""
    spans: list[tuple[int, int]] = []
    run: list[tuple[str, int, int]] = []

    def close() -> None:
        if not run:
            return
        first = run[0]
        distinctive = any(re.search(r"[A-Z].*[A-Z0-9]|[a-z][A-Z]", w) for w, _, _ in run)
        # Any sentence starts with a capital, so one there proves nothing,
        # unless the word is an item of a list: "- Epic" or "Epic, Cerner".
        listed = re.match(r"\s*(?:[,/]|\.?$|(?:and|or)\b)", text[run[-1][2] :]) is not None
        if len(run) > 1 or distinctive or first[1] > 0 or listed:
            spans.append((first[1], run[-1][2]))
        run.clear()

    for word, start, end in _words(text):
        joined = bool(run) and text[run[-1][2] : start] == " "
        is_name = word[:1].isupper() and word.lower() not in _FILLER
        if run and not joined:
            close()
        if is_name or (run and word.isdigit() and len(word) < 4):
            run.append((word, start, end))
        else:
            close()
    close()
    return [(s, e) for s, e in spans if e - s > 1 and len(text[s:e].split()) <= 4]


def _described_phrases(text: str) -> list[tuple[int, int]]:
    """Abilities in plain words, as in "experience with demand forecasting"."""
    spans: list[tuple[int, int]] = []
    for lead in _LEAD_IN_RE.finditer(text):
        tail = re.split(r"[.:()]", text[lead.end() :], maxsplit=1)[0]
        offset = lead.end()
        for item in re.finditer(r"(?:(?!\s(?:and|or)\s)[^,;/])+", tail):
            run: list[tuple[str, int, int]] = []
            for word, start, end in _words(item.group(0), offset + item.start()):
                if word.lower() in _FILLER:
                    if run:
                        break
                    continue
                run.append((word, start, end))
            if 2 <= len(run) <= 3:
                spans.append((run[0][1], run[-1][2]))
    # "pediatric experience", "communication skills"
    for match in _TRAILING_RE.finditer(text):
        run = []
        for word, start, end in _words(match.group(1), match.start(1)):
            if word.lower() in _FILLER:
                run.clear()
            else:
                run.append((word, start, end))
        if run:
            spans.append((run[0][1], run[-1][2]))
    return spans


def _duty(text: str) -> str | None:
    """The verb and object of a duty: "Reconcile vendor invoices"."""
    match = _DUTY_RE.match(text)
    if not match or match.group(1).lower() in {"the", "this", "our", "you", "your", "with", "and"}:
        return None
    rest = _DUTY_END.split(match.group(2), maxsplit=1)[0]
    words = [w for w in rest.split() if w.lower() not in {"a", "an", "the", "our", "your", "new"}]
    if not 1 <= len(words) <= 4:
        return None
    return f"{match.group(1).capitalize()} {' '.join(words)}"


def _drop_fragments(found: dict[str, _Found]) -> None:
    """Fold "Salesforce" into "Salesforce CRM" when both were picked up."""
    names = sorted(found, key=len, reverse=True)
    for short in names[::-1]:
        item = found[short]
        for long in names:
            other = found.get(long)
            if (
                other is not None
                and long != short
                and item.kind == other.kind
                and item.name == item.wording
                and other.name == other.wording
                and re.search(rf"\b{re.escape(short)}\b", long)
                and not find_skills(item.name)
            ):
                other.count += item.count
                if _RANK[item.requirement] > _RANK[other.requirement]:
                    other.requirement, other.quote = item.requirement, item.quote
                other.position = min(other.position, item.position)
                del found[short]
                break
