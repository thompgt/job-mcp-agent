"""MongoDB persistence, for when ``CAREERCRAFT_MONGODB_URL`` is set.

One collection per SQLite table, with the same rules. Each document holds the
fields that are queried plus the whole model under ``payload``.

Like the SQLite store, this uses a synchronous driver on worker threads. A
standalone MongoDB server has no transactions, so deletes that span
collections are ordered to be safe to repeat if they stop halfway.
"""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, TypeVar

import anyio
import anyio.to_thread

from careercraft.errors import DependencyMissing, ProviderError, ValidationFailed
from careercraft.logging import get_logger
from careercraft.models import (
    CoverLetter,
    Job,
    ParsedResume,
    ResumeSummary,
    TailoredResume,
    TailoredSummary,
)

if TYPE_CHECKING:
    from pymongo import MongoClient
    from pymongo.collection import Collection

log = get_logger(__name__)

T = TypeVar("T")
Document = dict[str, Any]

_COUNTED = ("jobs", "resumes", "letters", "saved_jobs", "tailored_resumes")
_LOOPBACK = {"localhost", "127.0.0.1", "[::1]"}


def mongodb_hosts(url: str) -> str:
    """The host part of a connection string, without the user name or password."""
    rest = url.split("://", 1)[-1].rsplit("@", 1)[-1]
    return re.split(r"[/?]", rest, maxsplit=1)[0]


def _is_local(hosts: str) -> bool:
    return all(re.sub(r":\d+$", "", host) in _LOOPBACK for host in hosts.split(","))


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MongoStore:
    """Async facade over one MongoDB database."""

    def __init__(self, url: str, database: str = "careercraft", *, timeout: float = 5.0) -> None:
        if importlib.util.find_spec("pymongo") is None:
            raise DependencyMissing("MongoDB storage", "mongodb")
        if not url.startswith(("mongodb://", "mongodb+srv://")):
            # The driver would take the whole value for a host name.
            raise ValidationFailed(
                "CAREERCRAFT_MONGODB_URL is not a MongoDB address.",
                remedy="It must start with mongodb:// or mongodb+srv://.",
            )
        self._url = url
        self._timeout_ms = int(timeout * 1000)
        self._client: MongoClient[Document] | None = None
        self._lock = anyio.Lock()
        self.database = database
        self.hosts = mongodb_hosts(url)

    # ----------------------------------------------------------- plumbing

    def _collection(self, name: str) -> Collection[Document]:
        if self._client is None:
            raise RuntimeError("The store is not connected.")
        return self._client[self.database][name]

    def _connect_sync(self) -> MongoClient[Document]:
        from pymongo import MongoClient
        from pymongo.errors import ConfigurationError, InvalidName, OperationFailure, PyMongoError

        client: MongoClient[Document] | None = None
        try:
            client = MongoClient(
                self._url, serverSelectionTimeoutMS=self._timeout_ms, appname="careercraft"
            )
            db = client[self.database]
            # Doubles as the connection and permission check.
            db.jobs.create_index([("fetched_at", -1)])
            db.resumes.create_index([("parsed_at", -1)])
            db.letters.create_index("resume_id")
            db.tailored_resumes.create_index([("resume_id", 1), ("created_at", -1)])
        except (PyMongoError, ValueError) as exc:
            if client is not None:
                client.close()
            if isinstance(exc, (ConfigurationError, InvalidName, ValueError)):
                # The driver's message can quote part of the connection string,
                # which may be the password, so it is neither shown nor chained.
                raise ValidationFailed(
                    f"The MongoDB settings are not usable ({type(exc).__name__}).",
                    remedy=(
                        "Check CAREERCRAFT_MONGODB_URL and CAREERCRAFT_MONGODB_DATABASE. "
                        "Special characters in the password must be percent-encoded."
                    ),
                ) from None
            if isinstance(exc, OperationFailure):
                raise ProviderError(
                    f"MongoDB at {self.hosts} refused the connection.",
                    remedy="Check the user name, password and the user's write access.",
                ) from exc
            raise ProviderError(
                f"Could not reach MongoDB at {self.hosts}.",
                remedy=(
                    "Check that it is running and accepts connections from this machine, "
                    "or unset CAREERCRAFT_MONGODB_URL to use SQLite."
                ),
            ) from exc
        return client

    async def initialize(self) -> None:
        """Connect and create the indexes. Safe to call repeatedly."""
        async with self._lock:
            if self._client is not None:
                return
            self._client = await anyio.to_thread.run_sync(self._connect_sync)
        if not _is_local(self.hosts):
            log.warning(
                "storage.remote",
                hosts=self.hosts,
                detail="Resumes and letters are stored on this server, not on this machine.",
            )

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await anyio.to_thread.run_sync(client.close)

    async def _run(self, fn: Callable[..., T], *args: Any) -> T:
        from pymongo.errors import PyMongoError

        await self.initialize()
        try:
            return await anyio.to_thread.run_sync(fn, *args)
        except PyMongoError as exc:
            raise ProviderError(
                f"MongoDB at {self.hosts} failed: {type(exc).__name__}.",
                remedy="Check that the server is running, then try again.",
            ) from exc

    def _get_sync(self, name: str, key: str) -> Document | None:
        document = self._collection(name).find_one({"_id": key}, {"payload": 1})
        return document["payload"] if document else None

    def _put_sync(self, name: str, document: Document) -> None:
        self._collection(name).replace_one({"_id": document["_id"]}, document, upsert=True)

    def _find_sync(self, name: str, query: Document, order: str, limit: int = -1) -> list[Document]:
        if limit == 0:
            return []  # MongoDB reads 0 as "no limit"
        cursor = self._collection(name).find(query, {"payload": 1}).sort([(order, -1), ("_id", 1)])
        return [document["payload"] for document in cursor.limit(max(limit, 0))]

    def _delete_sync(self, name: str, key: str) -> bool:
        return self._collection(name).delete_one({"_id": key}).deleted_count > 0

    # --------------------------------------------------------------- jobs

    def _upsert_jobs_sync(self, jobs: list[Job]) -> int:
        from pymongo import ReplaceOne

        now = _now().isoformat()
        self._collection("jobs").bulk_write(
            [
                ReplaceOne(
                    {"_id": job.id},
                    {
                        "_id": job.id,
                        "title": job.title,
                        "company": job.company,
                        "source": job.source,
                        "payload": job.model_dump(mode="json"),
                        "fetched_at": now,
                    },
                    upsert=True,
                )
                for job in jobs
            ]
        )
        return len(jobs)

    async def upsert_jobs(self, jobs: Iterable[Job]) -> int:
        batch = list(jobs)
        return await self._run(self._upsert_jobs_sync, batch) if batch else 0

    async def get_job(self, job_id: str) -> Job | None:
        payload = await self._run(self._get_sync, "jobs", job_id)
        return Job.model_validate(payload) if payload else None

    async def _jobs(self, query: Document, limit: int = -1) -> list[Job]:
        found = await self._run(self._find_sync, "jobs", query, "fetched_at", limit)
        return [Job.model_validate(payload) for payload in found]

    async def recent_jobs(self, limit: int = 50) -> list[Job]:
        return await self._jobs({}, limit)

    async def pasted_jobs(self) -> list[Job]:
        return await self._jobs({"source": "pasted"})

    async def search_jobs(self, needle: str, limit: int = 50) -> list[Job]:
        pattern = {"$regex": re.escape(needle), "$options": "i"}
        return await self._jobs({"$or": [{"title": pattern}, {"company": pattern}]}, limit)

    # ------------------------------------------------------------ resumes

    async def save_resume(self, resume: ParsedResume) -> str:
        document = {
            "_id": resume.id,
            "name": resume.name,
            "source_name": resume.source_name,
            "payload": resume.model_dump(mode="json"),
            "parsed_at": resume.parsed_at.isoformat(),
        }
        await self._run(self._put_sync, "resumes", document)
        return resume.id

    async def get_resume(self, resume_id: str) -> ParsedResume | None:
        payload = await self._run(self._get_sync, "resumes", resume_id)
        return ParsedResume.model_validate(payload) if payload else None

    async def _resumes(self, limit: int) -> list[ParsedResume]:
        found = await self._run(self._find_sync, "resumes", {}, "parsed_at", limit)
        return [ParsedResume.model_validate(payload) for payload in found]

    async def latest_resume(self) -> ParsedResume | None:
        return next(iter(await self._resumes(1)), None)

    async def list_resumes(self, limit: int = 20) -> list[ResumeSummary]:
        return [
            ResumeSummary(
                id=resume.id,
                name=resume.name,
                source_name=resume.source_name,
                skills_count=len(resume.skills),
                experience_count=len(resume.experience),
                parsed_at=resume.parsed_at,
            )
            for resume in await self._resumes(limit)
        ]

    def _delete_resume_sync(self, resume_id: str) -> bool:
        if self._get_sync("resumes", resume_id) is None:
            return False
        # Letters and tailored versions quote the resume, so they go with it,
        # and go first: if this stops halfway the resume is still there to
        # delete again.
        letters = self._collection("letters").delete_many({"resume_id": resume_id}).deleted_count
        if letters:
            log.info("storage.letters_deleted", resume_id=resume_id, count=letters)
        self._collection("tailored_resumes").delete_many({"resume_id": resume_id})
        return self._delete_sync("resumes", resume_id)

    async def delete_resume(self, resume_id: str) -> bool:
        return await self._run(self._delete_resume_sync, resume_id)

    # ------------------------------------------------------------ letters

    async def save_letter(self, letter_id: str, letter: CoverLetter) -> str:
        document = {
            "_id": letter_id,
            "job_id": letter.job_id,
            "resume_id": letter.resume_id,
            "payload": letter.model_dump(mode="json"),
            "created_at": letter.created_at.isoformat(),
        }
        await self._run(self._put_sync, "letters", document)
        return letter_id

    async def get_letter(self, letter_id: str) -> CoverLetter | None:
        payload = await self._run(self._get_sync, "letters", letter_id)
        return CoverLetter.model_validate(payload) if payload else None

    # --------------------------------------------------- tailored resumes

    async def save_tailored(self, tailored: TailoredResume) -> None:
        document = {
            "_id": tailored.id,
            "resume_id": tailored.resume_id,
            "job_id": tailored.job_id,
            "payload": tailored.model_dump(mode="json"),
            "created_at": tailored.created_at.isoformat(),
        }
        await self._run(self._put_sync, "tailored_resumes", document)

    async def get_tailored(self, tailored_id: str) -> TailoredResume | None:
        payload = await self._run(self._get_sync, "tailored_resumes", tailored_id)
        return TailoredResume.model_validate(payload) if payload else None

    async def list_tailored(
        self, resume_id: str | None = None, limit: int = 50
    ) -> list[TailoredSummary]:
        query = {} if resume_id is None else {"resume_id": resume_id}
        found = await self._run(self._find_sync, "tailored_resumes", query, "created_at", limit)
        fields = set(TailoredSummary.model_fields)
        return [
            TailoredSummary.model_validate(
                TailoredResume.model_validate(payload).model_dump(include=fields)
            )
            for payload in found
        ]

    async def delete_tailored(self, tailored_id: str) -> bool:
        return await self._run(self._delete_sync, "tailored_resumes", tailored_id)

    # --------------------------------------------------------- saved jobs

    async def save_job(self, job_id: str, note: str = "") -> None:
        document = {"_id": job_id, "note": note, "saved_at": _now().isoformat()}
        await self._run(self._put_sync, "saved_jobs", document)

    def _jobs_by_id_sync(self, ids: list[str]) -> dict[str, Job]:
        cursor = self._collection("jobs").find({"_id": {"$in": ids}}, {"payload": 1})
        return {document["_id"]: Job.model_validate(document["payload"]) for document in cursor}

    def _list_saved_sync(self) -> list[tuple[Job, str]]:
        saved = list(self._collection("saved_jobs").find().sort("saved_at", -1))
        jobs = self._jobs_by_id_sync([entry["_id"] for entry in saved])
        return [(jobs[entry["_id"]], entry["note"]) for entry in saved if entry["_id"] in jobs]

    async def list_saved_jobs(self) -> list[tuple[Job, str]]:
        return await self._run(self._list_saved_sync)

    async def unsave_job(self, job_id: str) -> bool:
        return await self._run(self._delete_sync, "saved_jobs", job_id)

    # ------------------------------------------------------- search cache

    def _cache_get_sync(self, key: str, ttl_seconds: int) -> list[Job] | None:
        entry = self._collection("search_cache").find_one({"_id": key})
        if entry is None:
            return None
        age = (_now() - datetime.fromisoformat(entry["created_at"])).total_seconds()
        if age > ttl_seconds:
            return None
        jobs = self._jobs_by_id_sync(entry["job_ids"])
        # Preserve the ranking the provider returned.
        return [jobs[i] for i in entry["job_ids"] if i in jobs]

    async def cached_search(self, key: str, ttl_seconds: int) -> list[Job] | None:
        return await self._run(self._cache_get_sync, key, ttl_seconds)

    async def cache_search(self, key: str, jobs: list[Job]) -> None:
        document = {
            "_id": key,
            "job_ids": [job.id for job in jobs],
            "created_at": _now().isoformat(),
        }
        await self._run(self._put_sync, "search_cache", document)

    # -------------------------------------------------------------- admin

    def _prune_sync(self, max_age_days: int) -> dict[str, int]:
        cutoff = (_now() - timedelta(days=max_age_days)).isoformat()
        # The same order and exceptions as SqliteStore: expired searches first,
        # then old postings that nothing points at.
        cache = self._collection("search_cache").delete_many({"created_at": {"$lt": cutoff}})
        keep = {
            *self._collection("saved_jobs").distinct("_id"),
            *self._collection("letters").distinct("job_id"),
            *self._collection("tailored_resumes").distinct("job_id"),
            *self._collection("search_cache").distinct("job_ids"),
        }
        jobs = self._collection("jobs").delete_many(
            {
                "fetched_at": {"$lt": cutoff},
                "source": {"$ne": "pasted"},
                "_id": {"$nin": sorted(keep)},
            }
        )
        resumes = self._collection("resumes").distinct("_id")
        orphans = self._collection("letters").delete_many({"resume_id": {"$nin": [None, *resumes]}})
        result = {
            "jobs": jobs.deleted_count,
            "search_cache": cache.deleted_count,
            "orphaned_letters": orphans.deleted_count,
        }
        if any(result.values()):
            log.info("storage.pruned", **result)
        return result

    async def prune(self, max_age_days: int = 30) -> dict[str, int]:
        """Drop stale postings, expired searches and orphaned letters."""
        return await self._run(self._prune_sync, max_age_days)

    def _stats_sync(self) -> dict[str, int]:
        return {name: self._collection(name).count_documents({}) for name in _COUNTED}

    async def stats(self) -> dict[str, int]:
        return await self._run(self._stats_sync)
