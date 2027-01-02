"""The application service.

One object that owns the store, the job provider and the language model, and
implements every operation the product offers. Both the MCP server and the
HTTP API are thin shells over this — which is the whole point of the
consolidation: v1 had the pipeline implemented twice, once in
``mcp_pipeline_server.py`` and again in ``server/api_frontend.py``, and the two
copies had already drifted.
"""

from __future__ import annotations

import hashlib
import shutil
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from uuid import uuid4

import anyio
import anyio.to_thread

from careercraft.adapters.llm import NullProvider, OllamaProvider
from careercraft.adapters.storage import Store, open_store
from careercraft.core.export import export_filename, export_resume
from careercraft.core.jobs import JobicyProvider, JobProvider, JobQuery, MockProvider
from careercraft.core.jobs.text import heading_section, html_to_text
from careercraft.core.letters import generate_letter
from careercraft.core.matching import DEFAULT_MIN_SCORE, rank_jobs
from careercraft.core.resume import extract_text, parse_resume_text
from careercraft.core.resume.extract import LayoutLine
from careercraft.core.resume.profile import parse_profile
from careercraft.core.resume.skills import load_extra_terms
from careercraft.core.tailoring import (
    add_rewrites,
    apply_decisions,
    check_rewrites,
    decide,
    extract_key_terms,
    plan_skills,
    propose_decisions,
    rewrite_bullets,
    skills_report,
)
from careercraft.core.tailoring.evidence import supported_terms
from careercraft.core.tailoring.rank import coverage, page_estimate
from careercraft.core.tailoring.rewrite import RULES, rewrite_tasks
from careercraft.errors import NotFound, ProviderError, ValidationFailed
from careercraft.llm import LLMProvider
from careercraft.logging import get_logger
from careercraft.models import (
    CoverLetter,
    ExportFormat,
    Job,
    JobFit,
    JobKeyTerms,
    JobSearchResult,
    KeyTerm,
    Length,
    MatchResult,
    ParsedResume,
    ResumeSummary,
    RewriteBrief,
    RewriteProposal,
    SkillsReport,
    Strategy,
    TailoredResume,
    TailoredSummary,
    TailoringUpdate,
    Tone,
)
from careercraft.settings import Settings, get_settings

log = get_logger(__name__)

#: Far longer than any real posting, and short enough to analyse at once.
MAX_POSTING_CHARS = 50_000

#: Embedding and spaCy work is CPU-bound and torch is not reentrant, so all of
#: it funnels through one worker slot. Without this, two concurrent match calls
#: on a full install can wedge the process.
_CPU_LIMITER = anyio.CapacityLimiter(1)

ProgressFn = Callable[[str, float], Awaitable[None]]


async def _noop_progress(message: str, fraction: float) -> None:
    return None


class CareerCraftService:
    """Everything the product does, with no transport in sight."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        store: Store | None = None,
        job_provider: JobProvider | None = None,
        llm: LLMProvider | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.store: Store = store or open_store(self.settings)
        self.jobs: JobProvider = job_provider or JobicyProvider(
            base_url=self.settings.jobicy_base_url,
            timeout=self.settings.job_fetch_timeout,
        )
        self.mock_jobs = MockProvider()
        self.llm: LLMProvider = llm or OllamaProvider(
            base_url=self.settings.ollama_base_url,
            model=self.settings.ollama_model,
            timeout=self.settings.ollama_timeout,
        )
        self._extra_skills = load_extra_terms(self.settings.skill_vocab_path)

    async def startup(self) -> None:
        self.settings.ensure_dirs()
        await self.store.initialize()

        # Housekeeping at startup rather than on a timer: this process is
        # usually a short-lived MCP server spawned by a host, so there is no
        # long-running loop to hang a scheduler off, and startup is the one
        # moment nothing is waiting on a tool call. A failure here must never
        # stop the server from serving — the store working is what matters,
        # not the store being tidy.
        if self.settings.retention_days > 0:
            try:
                await self.store.prune(self.settings.retention_days)
            except Exception:
                log.warning("startup.prune_failed", exc_info=True)

    async def shutdown(self) -> None:
        """Release the connection pools of the providers and the store.

        Both HTTP providers keep one client alive for their lifetime rather
        than building a fresh one per call — constructing an ``AsyncClient``
        loads a TLS trust store, which is close to a second on Windows. That
        makes closing them our job.
        """
        # Shielded: an MCP server is usually stopped by cancelling it, and the
        # first await here would otherwise end the clean-up.
        with anyio.move_on_after(5, shield=True):
            for provider in (self.jobs, self.llm, self.store):
                closer = getattr(provider, "aclose", None)
                if closer is not None:
                    try:
                        await closer()
                    except Exception:
                        log.debug("shutdown.close_failed", provider=getattr(provider, "name", "?"))

    # ---------------------------------------------------------------- jobs

    @staticmethod
    def _cache_key(query: JobQuery, source: str) -> str:
        raw = f"{source}|{query.query}|{query.location}|{query.limit}|{query.remote_only}"
        return hashlib.sha256(raw.encode()).hexdigest()[:24]

    async def search_jobs(
        self,
        *,
        query: str = "",
        location: str = "",
        limit: int = 25,
        remote_only: bool = True,
        refresh: bool = False,
        source: str = "jobicy",
        progress: ProgressFn = _noop_progress,
    ) -> JobSearchResult:
        """Fetch postings, caching by query so repeat calls are instant."""
        if limit < 1:
            raise ValidationFailed("limit must be at least 1.", remedy="Try limit=25.")

        job_query = JobQuery(
            query=query.strip(), location=location.strip(), limit=limit, remote_only=remote_only
        )
        provider = self.mock_jobs if source == "mock" else self.jobs
        key = self._cache_key(job_query, provider.name)

        if not refresh:
            cached = await self.store.cached_search(key, self.settings.job_cache_ttl_seconds)
            if cached:
                await progress("Using cached results", 1.0)
                return JobSearchResult(
                    jobs=cached[:limit],
                    total=len(cached[:limit]),
                    query=query,
                    location=location,
                    from_cache=True,
                    source=provider.name,
                )

        await progress(f"Searching {provider.name}", 0.2)
        jobs = await provider.search(job_query)

        await progress(f"Storing {len(jobs)} postings", 0.8)
        await self.store.upsert_jobs(jobs)
        await self.store.cache_search(key, jobs)
        await progress("Done", 1.0)

        return JobSearchResult(
            jobs=jobs[:limit],
            total=len(jobs[:limit]),
            query=query,
            location=location,
            from_cache=False,
            source=provider.name,
        )

    async def get_job(self, job_id: str) -> Job:
        job = await self.store.get_job(job_id)
        if job is None:
            raise NotFound(
                "job",
                job_id,
                remedy="Run search_jobs first, or check the id against careercraft://jobs/recent.",
            )
        return job

    async def add_job(
        self, *, description: str, title: str = "", company: str = "", url: str = ""
    ) -> Job:
        """Store a pasted job description, so every feature can use it as a job."""
        text = self._clean_posting(description)
        first_line = text.splitlines()[0].strip(" #*-")
        # "Requirements" on the first line is a heading, not the job's title.
        usable = len(first_line.split()) <= 10 and heading_section(first_line) is None
        title = title.strip() or (first_line if usable else "Untitled role")
        identity = url.strip() or hashlib.sha256(text.encode()).hexdigest()
        job = Job(
            id=Job.make_id(title, company, identity),
            title=title,
            company=company.strip(),
            location="",
            description=text,
            url=url.strip(),
            source="pasted",
        )
        await self.store.upsert_jobs([job])
        return job

    async def job_key_terms(
        self, *, job_id: str | None = None, text: str | None = None, title: str = ""
    ) -> JobKeyTerms:
        """What a stored job, or pasted text, asks for. Pasted text is not stored."""
        if (job_id is None) == (text is None):
            raise ValidationFailed(
                "Provide exactly one of job_id or text.",
                remedy="Pass job_id= for a job from search_jobs, or text= for a pasted one.",
            )
        if job_id is not None:
            job = await self.get_job(job_id)
            title, company, body = job.title, job.company, job.description[:MAX_POSTING_CHARS]
        else:
            company, body = "", self._clean_posting(text or "")
        terms = await anyio.to_thread.run_sync(
            lambda: extract_key_terms(
                body, title=title, company=company, extra_terms=self._extra_skills
            )
        )
        return JobKeyTerms(job_id=job_id, title=title, terms=terms)

    async def analyze_job_fit(self, *, job_id: str, resume_id: str | None = None) -> JobFit:
        """Compare a resume with a job, changing and saving nothing."""
        job = await self.get_job(job_id)
        resume = await self.get_resume(resume_id)
        terms = (await self.job_key_terms(job_id=job_id)).terms
        extra = self._extra_skills
        return await anyio.to_thread.run_sync(
            lambda: JobFit(
                job_id=job.id,
                title=job.title,
                company=job.company,
                coverage=coverage(resume, terms, extra_terms=extra),
                key_terms=terms,
                shown_terms=self._shown(resume, terms),
                skills=plan_skills(resume, terms, extra_terms=extra),
                rewrite_brief=RewriteBrief(
                    rules=RULES, tasks=rewrite_tasks(resume, terms, extra_terms=extra)
                ),
            )
        )

    async def tailor_resume(
        self, *, job_id: str, resume_id: str | None = None, pages: int | None = 1
    ) -> TailoredResume:
        """Save a version of a resume fitted to a job, for the user to review.

        Moves and trims start accepted. Anything that adds words waits for
        :meth:`update_tailored`.
        """
        if pages is not None and pages < 1:
            raise ValidationFailed(
                "pages must be at least 1.", remedy="Leave pages empty to keep every bullet."
            )
        job = await self.get_job(job_id)
        resume = await self.get_resume(resume_id)
        terms = (await self.job_key_terms(job_id=job_id)).terms

        def build() -> TailoredResume:
            decisions = propose_decisions(
                resume,
                terms,
                description=job.description,
                pages=pages,
                extra_terms=self._extra_skills,
            )
            plan = plan_skills(resume, terms, extra_terms=self._extra_skills)
            return self._rebuild(
                resume,
                TailoredResume(
                    id=uuid4().hex[:12],
                    resume_id=resume.id,
                    job_id=job.id,
                    job_title=job.title,
                    company=job.company,
                    pages=pages,
                    resume=resume,
                    decisions=decisions,
                    key_terms=terms,
                    gaps=plan.gaps,
                ),
            )

        tailored = await anyio.to_thread.run_sync(build)
        await self.store.save_tailored(tailored)
        return tailored

    async def update_tailored(
        self,
        tailored_id: str,
        *,
        accept: Sequence[str] = (),
        reject: Sequence[str] = (),
        rewrites: Sequence[RewriteProposal] = (),
    ) -> TailoringUpdate:
        """Record the user's answers, and offer rewrites that pass the checks."""
        if both := set(accept) & set(reject):
            raise ValidationFailed(f"Both accepted and rejected: {', '.join(sorted(both))}.")
        saved = await self.get_tailored(tailored_id)
        original = await self.get_resume(saved.resume_id)

        def build() -> TailoringUpdate:
            checks = check_rewrites(
                original, list(rewrites), saved.key_terms, extra_terms=self._extra_skills
            )
            decisions = decide(saved.decisions, accept=accept, reject=reject)
            decisions = add_rewrites(original, decisions, checks)
            tailored = saved.model_copy(update={"decisions": decisions})
            return TailoringUpdate(
                tailored=self._rebuild(original, tailored), rewrite_checks=checks
            )

        update = await anyio.to_thread.run_sync(build)
        await self.store.save_tailored(update.tailored)
        return update

    async def suggest_rewrites(self, tailored_id: str) -> TailoringUpdate:
        """Have the local model reword bullets. The result still needs accepting."""
        saved = await self.get_tailored(tailored_id)
        original = await self.get_resume(saved.resume_id)
        result = await rewrite_bullets(
            original,
            saved.key_terms,
            provider=self.llm,
            model=self.settings.ollama_model,
            extra_terms=self._extra_skills,
        )
        if result.brief is not None and result.brief.tasks:
            raise ProviderError(
                "No local model could reword the bullets.", remedy=(await self.llm_status())[1]
            )
        return await self.update_tailored(
            tailored_id,
            rewrites=[
                RewriteProposal(original=c.original, proposed=c.proposed) for c in result.checks
            ],
        )

    async def get_tailored(self, tailored_id: str) -> TailoredResume:
        tailored = await self.store.get_tailored(tailored_id)
        if tailored is None:
            raise NotFound("tailored resume", tailored_id, remedy="Call tailor_resume first.")
        return tailored

    async def list_tailored(self, resume_id: str | None = None) -> list[TailoredSummary]:
        return await self.store.list_tailored(resume_id)

    async def delete_tailored(self, tailored_id: str) -> bool:
        deleted = await self.store.delete_tailored(tailored_id)
        self._remove_exports([tailored_id])
        return deleted

    async def export_tailored(self, tailored_id: str, fmt: ExportFormat) -> tuple[str, bytes]:
        """``(filename, content)`` of a tailored version."""
        tailored = await self.get_tailored(tailored_id)
        content = await anyio.to_thread.run_sync(lambda: export_resume(tailored.resume, fmt))
        return export_filename(tailored, fmt), content

    async def save_export(self, tailored_id: str, fmt: ExportFormat) -> Path:
        """Write an export to the data directory. Deleted along with the resume."""
        filename, content = await self.export_tailored(tailored_id, fmt)
        folder = self.settings.export_dir / tailored_id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / filename
        await anyio.to_thread.run_sync(path.write_bytes, content)
        return path

    def _remove_exports(self, tailored_ids: Sequence[str]) -> None:
        for tailored_id in tailored_ids:
            folder = self.settings.export_dir / tailored_id
            if tailored_id.isalnum() and folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)

    def _rebuild(self, original: ParsedResume, tailored: TailoredResume) -> TailoredResume:
        """Recompute everything that follows from the decisions."""
        resume = apply_decisions(original, tailored.decisions)
        terms, extra = tailored.key_terms, self._extra_skills
        pages, fits = page_estimate(original, resume, tailored.pages)
        return tailored.model_copy(
            update={
                "resume": resume,
                "shown_terms": self._shown(resume, terms),
                "coverage_before": coverage(original, terms, extra_terms=extra),
                "coverage_after": coverage(resume, terms, extra_terms=extra),
                "estimated_pages": pages,
                "fits": fits,
            }
        )

    def _shown(self, resume: ParsedResume, terms: list[KeyTerm]) -> list[str]:
        found = supported_terms(resume.to_full_text(), terms, extra_terms=self._extra_skills)
        return [t.term for t in found]

    @staticmethod
    def _clean_posting(raw: str) -> str:
        if len(raw) > MAX_POSTING_CHARS:
            raise ValidationFailed(
                f"The job description is longer than {MAX_POSTING_CHARS:,} characters.",
                remedy="Paste only the posting itself, without the rest of the page.",
            )
        text = html_to_text(raw)
        if not text:
            raise ValidationFailed(
                "The job description is empty.", remedy="Paste the text of the posting."
            )
        return text

    async def recent_jobs(self, limit: int = 50) -> list[Job]:
        return await self.store.recent_jobs(limit)

    async def save_job(self, job_id: str, note: str = "") -> Job:
        job = await self.get_job(job_id)
        await self.store.save_job(job_id, note)
        return job

    async def list_saved_jobs(self) -> list[tuple[Job, str]]:
        return await self.store.list_saved_jobs()

    async def unsave_job(self, job_id: str) -> bool:
        return await self.store.unsave_job(job_id)

    # ------------------------------------------------------------- resumes

    def _parse_sync(
        self,
        text: str,
        *,
        layout_lines: list[LayoutLine] | None,
        source_name: str | None,
        used_ocr: bool,
    ) -> ParsedResume:
        return parse_resume_text(
            text,
            layout_lines=layout_lines,
            spacy_model=self.settings.spacy_model,
            extra_skill_terms=self._extra_skills,
            source_name=source_name,
            used_ocr=used_ocr,
        )

    async def parse_resume(
        self,
        *,
        path: Path | None = None,
        text: str | None = None,
        source_name: str | None = None,
        persist: bool = True,
        progress: ProgressFn = _noop_progress,
    ) -> ParsedResume:
        """Parse a resume from a file or from raw text.

        Extraction and parsing both run in a worker thread: PDF reading and
        spaCy are blocking, and holding the event loop through them stalls
        every other in-flight tool call.
        """
        if (path is None) == (text is None):
            raise ValidationFailed(
                "Provide exactly one of path or text.",
                remedy="Pass path= for a file on disk, or text= for pasted resume text.",
            )

        if path is not None:
            await progress(f"Reading {path.name}", 0.2)
            document = await anyio.to_thread.run_sync(
                lambda: extract_text(path, enable_ocr=self.settings.enable_ocr)
            )
            page_count = document.page_count
            body, layout, name, used_ocr = (
                document.text,
                document.layout_lines,
                document.source_name,
                document.used_ocr,
            )
        else:
            page_count = None
            body, layout, name, used_ocr = text or "", None, source_name, False

        if not body.strip():
            raise ValidationFailed(
                "The resume contains no readable text.",
                remedy=(
                    "If this is a scanned PDF, install the OCR extra: "
                    "pip install 'careercraft-mcp[ocr]'"
                ),
            )

        await progress("Parsing", 0.6)
        resume = await anyio.to_thread.run_sync(
            lambda: self._parse_sync(
                body, layout_lines=layout, source_name=name, used_ocr=used_ocr
            ),
            limiter=_CPU_LIMITER,
        )
        resume.id = uuid4().hex[:12]
        resume.page_count = page_count

        if persist:
            await self.store.save_resume(resume)
        await progress("Done", 1.0)
        log.info(
            "resume.parsed",
            resume_id=resume.id,
            skills=len(resume.skills),
            backend=resume.backend,
        )
        return resume

    async def import_profile(
        self, content: str, *, source_name: str | None = None, copy_contacts: bool = True
    ) -> tuple[ParsedResume, ParsedResume | None]:
        """Store a resume kept as JSON.

        A public data file should not hold contact details, so the name and
        contacts come from the latest stored resume, which is also returned.
        """
        resume = await anyio.to_thread.run_sync(
            lambda: parse_profile(
                content, source_name=source_name, extra_skill_terms=self._extra_skills
            )
        )
        latest = await self.store.latest_resume() if copy_contacts else None
        if latest is not None:
            resume.name, resume.contacts = latest.name, latest.contacts
        resume.id = uuid4().hex[:12]
        await self.store.save_resume(resume)
        return resume, latest

    async def skills_report(self, resume_id: str | None = None) -> SkillsReport:
        """What the saved and pasted jobs ask for that the resume does not list."""
        resume = await self.get_resume(resume_id)
        chosen = [job for job, _ in await self.store.list_saved_jobs()]
        chosen += await self.store.pasted_jobs()
        jobs = {job.id: job for job in chosen}
        if not jobs:
            raise NotFound(
                "job",
                "(saved or pasted)",
                remedy="Save some jobs, or paste postings, so there is something to compare.",
            )
        terms = [(await self.job_key_terms(job_id=job_id)).terms for job_id in jobs]
        return await anyio.to_thread.run_sync(
            lambda: skills_report(resume, terms, extra_terms=self._extra_skills)
        )

    async def get_resume(self, resume_id: str | None) -> ParsedResume:
        """Fetch a resume by id, or the most recent one when id is omitted."""
        resume = (
            await self.store.get_resume(resume_id)
            if resume_id
            else await self.store.latest_resume()
        )
        if resume is None:
            raise NotFound(
                "resume",
                resume_id or "(most recent)",
                remedy="Call parse_resume first, or list_resumes to see stored ones.",
            )
        return resume

    async def list_resumes(self, limit: int = 20) -> list[ResumeSummary]:
        return await self.store.list_resumes(limit)

    async def delete_resume(self, resume_id: str) -> bool:
        tailored = await self.store.list_tailored(resume_id, limit=-1)
        deleted = await self.store.delete_resume(resume_id)
        self._remove_exports([t.id for t in tailored])
        return deleted

    # ------------------------------------------------------------ matching

    async def match_jobs(
        self,
        *,
        resume_id: str | None = None,
        resume: ParsedResume | None = None,
        query: str = "",
        location: str = "",
        top_k: int = 10,
        min_score: float = DEFAULT_MIN_SCORE,
        strategy: Strategy = "auto",
        filter_seniority: bool = True,
        pool_size: int = 50,
        source: str = "jobicy",
        progress: ProgressFn = _noop_progress,
    ) -> MatchResult:
        """Rank postings against a resume, fetching a pool if needed."""
        if not 0.0 <= min_score <= 1.0:
            raise ValidationFailed(
                "min_score must be between 0 and 1.",
                remedy=f"The default is {DEFAULT_MIN_SCORE}.",
            )

        target = resume or await self.get_resume(resume_id)

        await progress("Gathering postings", 0.2)
        if query:
            search = await self.search_jobs(
                query=query, location=location, limit=pool_size, source=source
            )
            pool = search.jobs
        else:
            pool = await self.store.recent_jobs(pool_size)

        if not pool:
            raise NotFound(
                "job pool",
                query or "recent",
                remedy="Run search_jobs first, or pass query= to fetch postings now.",
            )

        await progress(f"Scoring {len(pool)} postings", 0.6)
        result = await anyio.to_thread.run_sync(
            lambda: rank_jobs(
                target,
                pool,
                top_k=top_k,
                min_score=min_score,
                strategy=strategy,
                filter_seniority=filter_seniority,
                embedding_model=self.settings.embedding_model,
                extra_skill_terms=self._extra_skills,
            ),
            limiter=_CPU_LIMITER,
        )
        await progress("Done", 1.0)
        log.info(
            "jobs.matched",
            strategy=result.strategy_used,
            considered=result.jobs_considered,
            returned=len(result.matches),
        )
        return result

    # ------------------------------------------------------------- letters

    async def generate_cover_letter(
        self,
        *,
        job_id: str,
        resume_id: str | None = None,
        tailored_id: str | None = None,
        tone: Tone = "professional",
        length: Length = "medium",
        model: str | None = None,
        allow_brief: bool = True,
        persist: bool = True,
        progress: ProgressFn = _noop_progress,
    ) -> tuple[str, CoverLetter]:
        """Draft a letter. Returns ``(letter_id, letter)``."""
        job = await self.get_job(job_id)
        if tailored_id:
            tailored = await self.get_tailored(tailored_id)
            if tailored.job_id != job_id:
                raise ValidationFailed(
                    "That resume was tailored to a different job.",
                    remedy="Pass its own job_id, or leave tailored_id out.",
                )
            resume = tailored.resume
        else:
            resume = await self.get_resume(resume_id)

        await progress("Drafting", 0.3)
        letter = await generate_letter(
            resume,
            job,
            provider=self.llm,
            tone=tone,
            length=length,
            model=model or self.settings.ollama_model,
            allow_brief=allow_brief,
            extra_skill_terms=self._extra_skills,
        )
        letter.resume_id = resume.id or None

        letter_id = uuid4().hex[:12]
        if persist:
            await self.store.save_letter(letter_id, letter)
        await progress("Done", 1.0)
        log.info("letter.generated", letter_id=letter_id, via=letter.generated_by)
        return letter_id, letter

    async def get_letter(self, letter_id: str) -> CoverLetter:
        letter = await self.store.get_letter(letter_id)
        if letter is None:
            raise NotFound("cover letter", letter_id)
        return letter

    # -------------------------------------------------------------- admin

    async def llm_available(self) -> bool:
        return await self.llm.is_available()

    async def llm_status(self) -> tuple[bool, str | None]:
        """``(ready, hint)`` — and when not ready, *why* not.

        "Install Ollama" and "pull the model you configured" are different
        problems with different fixes, and a capability report that cannot
        tell them apart sends people to reinstall software they already have.
        """
        if await self.llm.is_available():
            return True, None

        reachable = getattr(self.llm, "daemon_reachable", None)
        if reachable is not None and await reachable():
            model = getattr(self.llm, "model", self.settings.ollama_model)
            return False, f"Ollama is running but has no model {model!r}. Run `ollama pull {model}`"
        return False, "Install Ollama from https://ollama.com, then `ollama serve`"

    async def stats(self) -> dict[str, int]:
        return await self.store.stats()


def build_service(settings: Settings | None = None) -> CareerCraftService:
    """Construct the service, wiring in a null LLM when generation is off."""
    resolved = settings or get_settings()
    llm: LLMProvider
    if resolved.ollama_base_url.lower() in ("", "none", "disabled"):
        llm = NullProvider()
    else:
        llm = OllamaProvider(
            base_url=resolved.ollama_base_url,
            model=resolved.ollama_model,
            timeout=resolved.ollama_timeout,
        )
    return CareerCraftService(resolved, llm=llm)
