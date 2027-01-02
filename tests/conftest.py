"""Shared fixtures.

Every test gets its own data directory and its own SQLite file, and no test
touches the network: the job provider is the in-process mock and the language
model is the null provider. The two integration points that do speak HTTP —
Jobicy and Ollama — are tested against ``respx`` mocks in ``tests/unit``.

Every test that uses a store also exists in a MongoDB version, marked
``requires_mongodb`` and deselected by default. See CONTRIBUTING.md to run them.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from uuid import uuid4

import pytest

from careercraft.adapters.llm import NullProvider
from careercraft.adapters.storage import Store, open_store
from careercraft.adapters.storage.mongodb import _is_local, mongodb_hosts
from careercraft.core.jobs import MockProvider
from careercraft.service import CareerCraftService
from careercraft.settings import Settings

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def no_retry_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the retry backoff out of the test clock.

    ``careercraft.retry`` sleeps between attempts on purpose; making the suite
    wait for it would add seconds per transient-failure test and buy nothing.
    The number of attempts is what the tests assert on, so only the sleep is
    stubbed out.
    """

    async def instant(_seconds: float) -> None:
        return None

    monkeypatch.setattr("careercraft.retry.sleep", instant)


@pytest.fixture
def resume_text() -> str:
    return (FIXTURES / "synthetic_resume.txt").read_text(encoding="utf-8")


@pytest.fixture
def senior_resume_text() -> str:
    return (FIXTURES / "synthetic_senior_resume.txt").read_text(encoding="utf-8")


def _test_mongodb_url() -> str:
    """The server for the ``requires_mongodb`` tests, which must be a local one.

    The tests create and drop databases, so a hosted or live server is refused.
    """
    url = os.environ.get("CAREERCRAFT_TEST_MONGODB_URL", "")
    if not url:
        pytest.skip("set CAREERCRAFT_TEST_MONGODB_URL to a throwaway local server")
    if not _is_local(mongodb_hosts(url)):
        pytest.fail("CAREERCRAFT_TEST_MONGODB_URL must be a loopback address")
    return url


@pytest.fixture(
    params=["sqlite", pytest.param("mongodb", marks=pytest.mark.requires_mongodb)],
)
def settings(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Settings]:
    """Settings pointed entirely at a temp directory.

    ``ollama_base_url="disabled"`` is what :func:`build_service` reads to wire
    in the null provider, but tests construct the service directly anyway.
    """
    url = _test_mongodb_url() if request.param == "mongodb" else None
    database = f"careercraft_test_{uuid4().hex}"
    yield Settings(
        data_dir=tmp_path / "data",
        allowed_paths=[tmp_path],
        ollama_base_url="disabled",
        transport="stdio",
        mongodb_url=url,
        mongodb_database=database,
    )
    if url:
        from pymongo import MongoClient

        with MongoClient(url) as client:
            client.drop_database(database)


@pytest.fixture
async def store(settings: Settings) -> AsyncIterator[Store]:
    settings.ensure_dirs()
    s = open_store(settings)
    await s.initialize()
    yield s
    await s.aclose()


@pytest.fixture
async def service(settings: Settings, store: Store) -> CareerCraftService:
    svc = CareerCraftService(
        settings,
        store=store,
        job_provider=MockProvider(),
        llm=NullProvider(),
    )
    await svc.startup()
    return svc
