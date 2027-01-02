"""The application service, end to end against a temp store and mock jobs."""

from __future__ import annotations

import inspect
from pathlib import Path

import anyio
import pytest

from careercraft.core.matching import DEFAULT_MIN_SCORE
from careercraft.errors import NotFound, ProviderError, ValidationFailed
from careercraft.models import RewriteProposal


async def test_parse_persists_and_assigns_an_id(service, resume_text):
    resume = await service.parse_resume(text=resume_text, source_name="cv.txt")
    assert resume.id
    assert resume.name == "Jane Doe"
    assert (await service.get_resume(resume.id)).id == resume.id


async def test_parse_from_a_file(service, tmp_path: Path, resume_text):
    path = tmp_path / "cv.txt"
    path.write_text(resume_text, encoding="utf-8")
    resume = await service.parse_resume(path=path)
    assert resume.skills
    assert resume.source_name == "cv.txt"


async def test_parse_requires_exactly_one_source(service, resume_text):
    with pytest.raises(ValidationFailed):
        await service.parse_resume()
    with pytest.raises(ValidationFailed):
        await service.parse_resume(path=Path("x"), text=resume_text)


async def test_parse_rejects_an_empty_document(service):
    with pytest.raises(ValidationFailed) as excinfo:
        await service.parse_resume(text="   \n  ")
    assert "ocr" in str(excinfo.value).lower()


async def test_progress_is_reported(service, resume_text):
    seen: list[tuple[str, float]] = []

    async def record(message: str, fraction: float) -> None:
        seen.append((message, fraction))

    await service.parse_resume(text=resume_text, progress=record)
    assert seen
    assert seen[-1][1] == 1.0
    assert all(0.0 <= f <= 1.0 for _, f in seen)


async def test_get_resume_without_an_id_returns_the_latest(service, resume_text):
    await service.parse_resume(text=resume_text)
    second = await service.parse_resume(text=resume_text)
    assert (await service.get_resume(None)).id == second.id


async def test_get_resume_on_an_empty_store_says_what_to_do(service):
    with pytest.raises(NotFound) as excinfo:
        await service.get_resume(None)
    assert "parse_resume" in str(excinfo.value)


async def test_search_caches_by_query(service):
    first = await service.search_jobs(query="data", limit=5)
    assert first.from_cache is False
    second = await service.search_jobs(query="data", limit=5)
    assert second.from_cache is True
    assert [j.id for j in first.jobs] == [j.id for j in second.jobs]


async def test_refresh_bypasses_the_cache(service):
    await service.search_jobs(query="data", limit=5)
    again = await service.search_jobs(query="data", limit=5, refresh=True)
    assert again.from_cache is False


async def test_a_different_query_is_a_different_cache_entry(service):
    await service.search_jobs(query="data", limit=5)
    other = await service.search_jobs(query="engineer", limit=5)
    assert other.from_cache is False


async def test_search_rejects_a_nonsense_limit(service):
    with pytest.raises(ValidationFailed):
        await service.search_jobs(query="data", limit=0)


async def test_get_job_names_the_recovery(service):
    with pytest.raises(NotFound) as excinfo:
        await service.get_job("nope")
    assert "search_jobs" in str(excinfo.value)


async def test_match_fetches_its_own_pool(service, resume_text):
    resume = await service.parse_resume(text=resume_text)
    result = await service.match_jobs(resume_id=resume.id, query="data", min_score=0.0)
    assert result.matches
    assert result.strategy_used == "keyword"
    assert all(m.rationale for m in result.matches)


async def test_match_uses_stored_jobs_when_no_query_is_given(service, resume_text):
    resume = await service.parse_resume(text=resume_text)
    await service.search_jobs(query="data", limit=10)
    result = await service.match_jobs(resume_id=resume.id, min_score=0.0)
    assert result.jobs_considered > 0


async def test_match_with_no_jobs_at_all_explains_itself(service, resume_text):
    resume = await service.parse_resume(text=resume_text)
    with pytest.raises(NotFound) as excinfo:
        await service.match_jobs(resume_id=resume.id)
    assert "search_jobs" in str(excinfo.value)


async def test_match_validates_min_score(service, resume_text):
    resume = await service.parse_resume(text=resume_text)
    with pytest.raises(ValidationFailed):
        await service.match_jobs(resume_id=resume.id, min_score=7.0)


async def test_the_min_score_remedy_names_the_real_default(service, resume_text):
    """The remedy said 0.25 long after the default became 0.15.

    A remedy that names the wrong number is worse than none: it tells the user
    to set a threshold that silently changes their results.
    """
    resume = await service.parse_resume(text=resume_text)
    with pytest.raises(ValidationFailed) as excinfo:
        await service.match_jobs(resume_id=resume.id, min_score=7.0)

    assert str(DEFAULT_MIN_SCORE) in str(excinfo.value)
    assert inspect.signature(service.match_jobs).parameters["min_score"].default == (
        DEFAULT_MIN_SCORE
    )


async def test_cover_letter_falls_back_to_a_brief_without_ollama(service, resume_text):
    resume = await service.parse_resume(text=resume_text)
    search = await service.search_jobs(query="data", limit=5)
    job = search.jobs[0]

    letter_id, letter = await service.generate_cover_letter(job_id=job.id, resume_id=resume.id)
    assert letter.generated_by == "brief"
    assert letter.brief is not None
    assert letter.resume_id == resume.id
    assert (await service.get_letter(letter_id)).job_id == job.id


async def test_cover_letter_for_an_unknown_job(service, resume_text):
    await service.parse_resume(text=resume_text)
    with pytest.raises(NotFound):
        await service.generate_cover_letter(job_id="nope")


async def test_saving_and_unsaving_a_job(service):
    search = await service.search_jobs(query="data", limit=5)
    job = search.jobs[0]
    await service.save_job(job.id, "looks good")
    assert [(j.id, note) for j, note in await service.list_saved_jobs()] == [(job.id, "looks good")]
    assert await service.unsave_job(job.id) is True


async def test_stats_reflect_the_work_done(service, resume_text):
    await service.parse_resume(text=resume_text)
    await service.search_jobs(query="data", limit=5)
    stats = await service.stats()
    assert stats["resumes"] == 1
    assert stats["jobs"] > 0


async def test_shutdown_is_safe_to_call_twice(service):
    await service.shutdown()
    await service.shutdown()


# --------------------------------------------------------- pasted postings

POSTING = "<h2>Data Engineer</h2><h3>Requirements</h3><ul><li>Python</li><li>Zig</li></ul>"


async def test_a_pasted_posting_becomes_a_job(service):
    job = await service.add_job(description=POSTING, company="Acme")
    assert (job.title, job.source) == ("Data Engineer", "pasted")
    assert (await service.get_job(job.id)).description == job.description

    again = await service.add_job(description=POSTING, company="Acme")
    other = await service.add_job(description=POSTING + "<p>Go</p>", company="Acme")
    assert again.id == job.id != other.id


async def test_key_terms_agree_for_a_stored_and_a_pasted_posting(service):
    job = await service.add_job(description=POSTING)
    stored = await service.job_key_terms(job_id=job.id)
    pasted = await service.job_key_terms(text=POSTING, title="Data Engineer")
    assert stored.terms == pasted.terms
    assert {t.term: t.requirement for t in stored.terms}["Python"] == "required"


async def test_key_terms_need_exactly_one_source(service):
    for kwargs in ({}, {"job_id": "x", "text": "y"}):
        with pytest.raises(ValidationFailed):
            await service.job_key_terms(**kwargs)


@pytest.mark.parametrize(
    "text", ["", "  \n ", "<p></p>", "x" * 50_001], ids=["empty", "blank", "tags", "long"]
)
async def test_an_unusable_posting_is_refused(service, text):
    with pytest.raises(ValidationFailed):
        await service.add_job(description=text)


async def test_tailoring_a_stored_resume(service, resume_text):
    resume = await service.parse_resume(text=resume_text)
    job = await service.add_job(description="Requirements\n- Docker\n- Airflow", title="Engineer")
    saved = await service.tailor_resume(job_id=job.id)
    assert saved.key_terms and saved.fits
    assert await service.get_tailored(saved.id) == saved
    assert [t.id for t in await service.list_tailored()] == [saved.id]
    assert await service.get_resume(resume.id) == resume

    with pytest.raises(ValidationFailed):
        await service.tailor_resume(job_id=job.id, pages=0)


DOCKER_RESUME = (
    "Jane Doe\n\nEXPERIENCE\nAcme Corp\nEngineer   Jan 2022 - Present\n"
    "- Shipped Docker images\n\nSKILLS\nPython\n"
)


async def test_a_proposed_skill_waits_for_the_user(service):
    await service.parse_resume(text=DOCKER_RESUME)
    job = await service.add_job(description="Requirements\n- Docker\n- Terraform", title="Dev")
    fit = await service.analyze_job_fit(job_id=job.id)
    assert [p.skill for p in fit.skills.proposals] == ["Docker"]
    assert fit.shown_terms == ["Docker"]

    first = await service.tailor_resume(job_id=job.id)
    assert first.gaps == ["Terraform"]
    assert first.resume.skill_groups[0].items == ["Python"]
    (add,) = [d for d in first.decisions if d.kind == "add_skill"]

    second = (await service.update_tailored(first.id, accept=[add.id])).tailored
    assert second.resume.skill_groups[0].items == ["Docker", "Python"]
    third = (await service.update_tailored(first.id, reject=[add.id])).tailored
    assert third.resume == first.resume

    with pytest.raises(NotFound):
        await service.update_tailored(first.id, accept=["c99"])
    with pytest.raises(ValidationFailed):
        await service.update_tailored(first.id, accept=[add.id], reject=[add.id])


async def test_rewriting_through_a_calling_model(service, resume_text):
    await service.parse_resume(text=resume_text)
    job = await service.add_job(description="Requirements\n- Postgres\n- Python", title="Dev")
    fit = await service.analyze_job_fit(job_id=job.id)
    original = next(t.original for t in fit.rewrite_brief.tasks if "2M rows" in t.original)
    good = RewriteProposal(original=original, proposed=original.replace("PostgreSQL", "Postgres"))
    bad = RewriteProposal(original=original, proposed=original.replace("2M", "9M"))

    def bullets(tailored):
        return [h for e in tailored.resume.experience for h in e.highlights]

    saved = await service.tailor_resume(job_id=job.id)
    update = await service.update_tailored(saved.id, rewrites=[good, bad])
    assert [c.usable for c in update.rewrite_checks] == [True, False]
    assert good.proposed not in bullets(update.tailored), "it waits for the user"

    (reword,) = [d for d in update.tailored.decisions if d.kind == "reword"]
    done = (await service.update_tailored(saved.id, accept=[reword.id])).tailored
    assert good.proposed in bullets(done)


async def test_suggesting_rewrites_without_a_model_says_so(service, resume_text):
    await service.parse_resume(text=resume_text)
    job = await service.add_job(description="Requirements\n- Python", title="Dev")
    saved = await service.tailor_resume(job_id=job.id)
    with pytest.raises(ProviderError):
        await service.suggest_rewrites(saved.id)


async def test_deleting_a_resume_deletes_its_tailored_versions_and_files(service):
    resume = await service.parse_resume(text=DOCKER_RESUME)
    job = await service.add_job(description="Requirements\n- Docker", title="Dev")
    saved = await service.tailor_resume(job_id=job.id)
    path = await service.save_export(saved.id, "markdown")
    assert "Shipped Docker images" in path.read_text(encoding="utf-8")

    await service.delete_resume(resume.id)
    assert not path.exists()
    with pytest.raises(NotFound):
        await service.get_tailored(saved.id)


async def test_a_letter_can_use_the_tailored_version(service):
    await service.parse_resume(
        text=DOCKER_RESUME.replace("- Shipped", "- Answered the office phone\n- Shipped")
    )
    job = await service.add_job(description="Requirements\n- Docker", title="Dev")
    saved = await service.tailor_resume(job_id=job.id)
    _, letter = await service.generate_cover_letter(job_id=job.id, tailored_id=saved.id)
    assert letter.brief is not None
    assert "Shipped Docker images" in letter.brief.evidence[0]

    other = await service.add_job(description="Requirements\n- Cooking", title="Chef")
    with pytest.raises(ValidationFailed):
        await service.generate_cover_letter(job_id=other.id, tailored_id=saved.id)


async def test_a_heading_is_not_taken_for_the_job_title(service):
    assert (await service.add_job(description="Requirements\n- Python")).title == "Untitled role"
    assert (await service.add_job(description="Data Analyst\n- Python")).title == "Data Analyst"


async def test_shutdown_closes_the_store_even_when_cancelled(service, monkeypatch):
    """Stopping an MCP server cancels it, which used to leave connections open."""
    closed = []

    async def aclose():
        await anyio.sleep(0)
        closed.append(True)

    monkeypatch.setattr(service.store, "aclose", aclose)
    with anyio.CancelScope() as scope:
        scope.cancel()
        await service.shutdown()
    assert closed == [True]
