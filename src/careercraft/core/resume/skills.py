"""Skill vocabulary and extraction.

Extraction is plain regex over a curated vocabulary. That is deliberate: it
means skills work in the base install, with no spaCy and no model download.
v1 routed this through a spaCy ``PhraseMatcher``, which produced the same
answers but made a 500 MB dependency mandatory for a case-insensitive
substring search.

The vocabulary maps a canonical name to its aliases, so ``Postgres``,
``PostgreSQL`` and ``psql`` all normalise to one skill and matching does not
double-count them.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

#: canonical name -> aliases (the canonical name is always matched too)
SKILL_VOCABULARY: dict[str, tuple[str, ...]] = {
    # languages
    "Python": ("python", "python3"),
    "Java": ("java",),
    "JavaScript": ("javascript", "js", "es6"),
    "TypeScript": ("typescript", "ts"),
    "C++": ("c++", "cpp"),
    "C": ("c",),
    "C#": ("c#", "csharp"),
    "Go": ("go", "golang"),
    "Rust": ("rust",),
    "Ruby": ("ruby",),
    "PHP": ("php",),
    "Swift": ("swift",),
    "Kotlin": ("kotlin",),
    "Scala": ("scala",),
    "R": ("r",),
    "MATLAB": ("matlab",),
    "SQL": ("sql",),
    "Bash": ("bash", "shell scripting", "zsh"),
    "HTML": ("html", "html5"),
    "CSS": ("css", "css3", "sass", "scss"),
    # data / ML
    "pandas": ("pandas",),
    "NumPy": ("numpy",),
    "scikit-learn": ("scikit-learn", "sklearn", "scikit learn"),
    "TensorFlow": ("tensorflow", "keras"),
    "PyTorch": ("pytorch", "torch"),
    "Hugging Face": ("hugging face", "huggingface", "transformers"),
    "LangChain": ("langchain",),
    "Machine Learning": ("machine learning", "ml models", "supervised learning"),
    "Deep Learning": ("deep learning", "neural networks"),
    "NLP": ("nlp", "natural language processing"),
    "Computer Vision": ("computer vision", "opencv"),
    "LLMs": ("llm", "llms", "large language models", "prompt engineering", "rag"),
    "Statistics": ("statistics", "statistical analysis", "hypothesis testing"),
    "Data Analysis": ("data analysis", "data analytics", "exploratory data analysis", "eda"),
    "Data Visualization": ("data visualization", "matplotlib", "seaborn", "plotly", "d3.js"),
    "Tableau": ("tableau",),
    "Power BI": ("power bi", "powerbi"),
    "Excel": ("excel", "vba", "pivot tables"),
    # data engineering
    "Spark": ("spark", "pyspark", "apache spark"),
    "Hadoop": ("hadoop", "mapreduce"),
    "Airflow": ("airflow", "apache airflow"),
    "dbt": ("dbt",),
    "Kafka": ("kafka", "apache kafka"),
    "ETL": ("etl", "elt", "data pipelines"),
    "Snowflake": ("snowflake",),
    "BigQuery": ("bigquery",),
    "Redshift": ("redshift",),
    "Databricks": ("databricks",),
    # databases
    "PostgreSQL": ("postgresql", "postgres", "psql"),
    "MySQL": ("mysql", "mariadb"),
    "SQLite": ("sqlite",),
    "MongoDB": ("mongodb", "mongo"),
    "Redis": ("redis",),
    "Elasticsearch": ("elasticsearch", "opensearch"),
    "DynamoDB": ("dynamodb",),
    # cloud / infra
    "AWS": ("aws", "amazon web services", "ec2", "s3", "lambda"),
    "GCP": ("gcp", "google cloud"),
    "Azure": ("azure", "microsoft azure"),
    "Docker": ("docker", "containerization"),
    "Kubernetes": ("kubernetes", "k8s"),
    "Terraform": ("terraform",),
    "Linux": ("linux", "unix"),
    "CI/CD": ("ci/cd", "cicd", "continuous integration", "github actions", "jenkins", "gitlab ci"),
    "Git": ("git", "github", "gitlab", "version control"),
    "Ansible": ("ansible",),
    "Nginx": ("nginx",),
    # web / app
    "React": ("react", "react.js", "reactjs"),
    "Next.js": ("next.js", "nextjs"),
    "Vue": ("vue", "vue.js", "vuejs"),
    "Angular": ("angular", "angularjs"),
    "Node.js": ("node.js", "nodejs", "node"),
    "Django": ("django",),
    "Flask": ("flask",),
    "FastAPI": ("fastapi",),
    "Spring": ("spring", "spring boot"),
    "GraphQL": ("graphql",),
    "REST APIs": ("rest api", "rest apis", "restful", "rest"),
    "gRPC": ("grpc",),
    "Tailwind CSS": ("tailwind", "tailwind css"),
    # practice
    "Testing": ("unit testing", "pytest", "jest", "test automation", "tdd"),
    "Agile": ("agile", "scrum", "kanban"),
    "Microservices": ("microservices",),
    "System Design": ("system design", "distributed systems"),
    "Security": ("security", "penetration testing", "oauth", "cryptography"),
    "Technical Writing": ("technical writing", "documentation"),
    # finance / quant, since this codebase leans that way
    "Financial Modeling": ("financial modeling", "dcf", "valuation"),
    "Quantitative Analysis": ("quantitative analysis", "quantitative research", "econometrics"),
    "Bloomberg": ("bloomberg", "bloomberg terminal"),
    "Risk Management": ("risk management", "var modeling"),
}

#: Terms that also occur as ordinary English ("go to", "the rest of", "in
#: spring"). These are only accepted when they stand alone in a delimited list,
#: which is how skills sections are actually written.
#:
#: "js" and "ts" are deliberately *not* here. They are not English words, and
#: the only place they occur outside a skills list is a filename — where
#: "app.js" implying JavaScript is the right answer anyway.
_AMBIGUOUS = frozenset({"c", "r", "go", "ml", "rest", "node", "spring", "swift"})

#: Skills that are also everyday words in postings: "excel in a fast-paced
#: team", "react quickly", "spark ideas", "job security". Real mentions sit in
#: prose too ("dashboards in Excel"), so requiring a delimited list would lose
#: them. These are matched anywhere and then checked by :func:`_is_skill`.
_EVERYDAY = frozenset({"excel", "react", "spark", "security"})

#: A single delimiter character. Kept one char wide so it can sit inside a
#: look-behind, which Python requires to be fixed-width. The colon is included
#: because skills sections routinely start "Languages: C, R, Go" and the first
#: entry would otherwise have no delimiter to its left.
_DELIM_CLASS = r"[,;:|/•\t\n·]"


_EVERYDAY_ALT = "|".join(sorted(_EVERYDAY))
_KNOWN_ALT = "|".join(
    re.escape(alias)
    for alias in sorted(
        {a.lower() for name, aliases in SKILL_VOCABULARY.items() for a in (name, *aliases)}
        - _AMBIGUOUS
        - _EVERYDAY,
        key=len,
        reverse=True,
    )
)
_JOIN = r"(?:\s*(?:[,;|/&•·+]\s*(?:(?:and|or)\s+)?|\s(?:and|or)\s+))"

#: The word is joined to a skill that is not in doubt: "python, react and excel".
_AFTER_SKILL_RE = re.compile(
    rf"(?<![A-Za-z0-9+#_-])(?:{_KNOWN_ALT}){_JOIN}(?:(?:{_EVERYDAY_ALT}){_JOIN})*$", re.I
)
_BEFORE_SKILL_RE = re.compile(
    rf"{_JOIN}(?:(?:{_EVERYDAY_ALT}){_JOIN})*(?:{_KNOWN_ALT})(?![A-Za-z0-9+#_-])", re.I
)
#: What may follow the last item of a list. "Python and excel at ..." is a verb.
_ITEM_END_RE = re.compile(r"\s*(?:[,;:|/•·&+)\]\n]|\.(?:\s|$)|$|(?:and|or)\b)", re.I)

_LIST_START_RE = re.compile(rf"(?:^|{_DELIM_CLASS}|[(\[]|^\s*[-*])[ ]*$", re.M)
_LIST_END_RE = re.compile(rf"[ ]*(?:{_DELIM_CLASS}|[)\]]|\.?\s*$)", re.M)
#: ", and" after the word is how prose lists end: "stability, security, and growth".
_PROSE_LIST_RE = re.compile(r"\s*,\s*(?:and|or)\b", re.I)

#: Words that put a tool name next: "advanced excel", "dashboards in react".
_TOOL_BEFORE_RE = re.compile(
    rf"\b(?:microsoft|ms|advanced|intermediate|basic|in|into|using|use|used|with|of|via|from)\s+"
    rf"(?:(?:{_EVERYDAY_ALT}){_JOIN})*$"
    r"|\bexport\w*(?:\s+\w+){0,3}\s+to\s+$",
    re.I,
)
_TOOL_AFTER_RE = re.compile(
    rf"(?:{_JOIN}(?:{_EVERYDAY_ALT}))*"
    r"\s+(?:required|preferred|needed|desired|is\s+an?|skills?|experience|knowledge"
    r"|proficiency|spreadsheets?|sheets?|workbooks?|files?"
    r"|macros?|formulas?|functions?|models?|modell?ing|reports?|dashboards?|developers?"
    r"|engineers?|components?|hooks?|native|router|apps?|applications?|front[- ]?ends?|ui"
    r"|jobs?|streaming|sql|clusters?|pipelines?)\b",
    re.I,
)
#: "You will Excel": a capital, but still the verb.
_MODAL_RE = re.compile(r"\b(?:will|you'll|you\u2019ll|can|who|must|should|may)\s+$", re.I)
_SENTENCE_START_RE = re.compile(r"(?:^|[.!?:•·]|^\s*[-*])\s*$", re.M)
_VERB_TAIL_RE = re.compile(
    r"\s+(?:in|at|to|under|within|when|fast|new|creativity|innovation|ideas|[a-z]+ly)\b"
)

#: "Security" is a noun either way, so its case says nothing and only the words
#: around it tell the discipline from "job security".
_SECURITY_BEFORE_RE = re.compile(
    r"\b(?:information|info|cyber|network|applications?|apps?|cloud|data|database|web|api|it"
    r"|computer|infrastructure|software|hardware|platform|product|endpoint|systems?|container"
    r"|email|mobile|internet|devops|offensive|defensive|aws|azure|gcp|linux|kubernetes)"
    r"(?:\s*(?:,|/|&|and)\s*\w+)?\s+$"
    r"|\b(?:experience|knowledge|background|expertise|understanding|interest|skills?|proficien\w+"
    r"|speciali[sz]\w+)\s+(?:in|with|of|on)\s+$",
    re.I,
)
_SECURITY_AFTER_RE = re.compile(
    r"\s+(?:engineer\w*|analysts?|analysis|architect\w*|testing|tests?|audit\w*|assessments?"
    r"|reviews?|vulnerabilit\w+|controls?|best\s+practices|practices|operations|incidents?"
    r"|polic\w+|protocols?|standards?|tools?|tooling|research\w*|compliance|monitoring|patch\w*"
    r"|fixes|scan\w*|principles|posture|consultants?|specialists?|frameworks?|risks?|threats?"
    r"|concepts|requirements|automation|skills|experience"
    r"|of\s+(?:\w+\s+)?(?:systems?|services?|applications?|apps?|apis?|data|platforms?|networks?"
    r"|infrastructure|software))\b",
    re.I,
)


def _is_skill(text: str, start: int, end: int) -> bool:
    """Whether the everyday word at ``text[start:end]`` names a skill here."""
    # Enough to see the neighbouring words, and it keeps long texts linear.
    before, after = text[max(0, start - 80) : start], text[end : end + 80]
    word = text[start:end]

    if _BEFORE_SKILL_RE.match(after):
        return True
    if _AFTER_SKILL_RE.search(before) and _ITEM_END_RE.match(after):
        return True
    if (
        _LIST_START_RE.search(before)
        and _LIST_END_RE.match(after)
        and not _PROSE_LIST_RE.match(after)
    ):
        return True
    if word.lower() == "security":
        return bool(_SECURITY_BEFORE_RE.search(before) or _SECURITY_AFTER_RE.match(after))
    if _TOOL_BEFORE_RE.search(before) or _TOOL_AFTER_RE.match(after):
        return True
    if word.islower() or _MODAL_RE.search(before):
        return False
    # A name keeps its capital mid-sentence. At the start of one any word has it.
    return not (_SENTENCE_START_RE.search(before) and _VERB_TAIL_RE.match(after))


@lru_cache(maxsize=8)
def _compiled(extra_terms: tuple[str, ...] = ()) -> list[tuple[str, re.Pattern[str]]]:
    """Build one compiled pattern per canonical skill, longest alias first."""
    vocab: dict[str, list[str]] = {k: [k, *v] for k, v in SKILL_VOCABULARY.items()}
    known = {alias.lower() for aliases in vocab.values() for alias in aliases}
    for term in extra_terms:
        # A custom term that is already an alias stays one skill, not two.
        if term.lower() not in known:
            vocab[term] = [term]

    compiled: list[tuple[str, re.Pattern[str]]] = []
    for canonical, aliases in vocab.items():
        alts = sorted({a.lower() for a in aliases}, key=len, reverse=True)
        safe: list[str] = []
        risky: list[str] = []
        for alias in alts:
            (risky if alias in _AMBIGUOUS else safe).append(re.escape(alias))
        parts: list[str] = []
        if safe:
            parts.append(rf"(?<![A-Za-z0-9+#_-])(?:{'|'.join(safe)})(?![A-Za-z0-9+#_-])")
        if risky:
            group = "|".join(risky)
            parts.append(rf"(?:^|(?<={_DELIM_CLASS}))[ ]*(?:{group})[ ]*(?={_DELIM_CLASS}|$)")
        compiled.append((canonical, re.compile("|".join(parts), re.IGNORECASE | re.MULTILINE)))
    return compiled


def load_extra_terms(path: Path | None) -> tuple[str, ...]:
    """Read one extra skill per line from ``path``. Missing file is not fatal."""
    if path is None or not Path(path).is_file():
        return ()
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return ()
    return tuple(line.strip() for line in lines if line.strip() and not line.startswith("#"))


def find_skills(text: str, *, extra_terms: tuple[str, ...] = ()) -> list[tuple[str, int, int]]:
    """Every mention of a known skill, as ``(canonical name, start, end)``."""
    mentions = []
    for canonical, rx in _compiled(extra_terms):
        for match in rx.finditer(text):
            raw = match.group(0)
            if raw.lower() in _EVERYDAY and not _is_skill(text, *match.span()):
                continue
            start = match.start() + len(raw) - len(raw.lstrip())
            mentions.append((canonical, start, start + len(raw.strip())))
    return sorted(mentions, key=lambda m: (m[1], -m[2]))


def extract_skills(text: str, *, extra_terms: tuple[str, ...] = ()) -> list[str]:
    """Return the canonical skills mentioned in ``text``, sorted."""
    if not text:
        return []
    found = {canonical for canonical, _, _ in find_skills(text, extra_terms=extra_terms)}
    return sorted(found, key=str.lower)


def skill_overlap(
    resume_skills: list[str], job_text: str, *, extra_terms: tuple[str, ...] = ()
) -> tuple[list[str], list[str]]:
    """Split the skills a posting mentions into ones the resume has and hasn't.

    Returns ``(matched, missing)``. ``missing`` is the genuinely useful half —
    it tells the candidate what to address in a cover letter.
    """
    job_skills = set(extract_skills(job_text, extra_terms=extra_terms))
    have = {s.lower() for s in resume_skills}
    matched = sorted((s for s in job_skills if s.lower() in have), key=str.lower)
    missing = sorted((s for s in job_skills if s.lower() not in have), key=str.lower)
    return matched, missing
