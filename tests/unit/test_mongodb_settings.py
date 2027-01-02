"""Choosing MongoDB, and what happens when it cannot be used. No server needed."""

from __future__ import annotations

import importlib.util
import json

import pytest

from careercraft.adapters.storage import MongoStore, SqliteStore, open_store
from careercraft.adapters.storage.mongodb import _is_local, mongodb_hosts
from careercraft.cli import main
from careercraft.errors import DependencyMissing, ProviderError, ValidationFailed
from careercraft.settings import Settings, get_settings

needs_pymongo = pytest.mark.skipif(
    importlib.util.find_spec("pymongo") is None, reason="needs the [mongodb] extra"
)
CLOSED_PORT = "mongodb://someone:hunter2@127.0.0.1:1"


@pytest.mark.parametrize("url", [None, "", "  "])
def test_sqlite_is_the_default(tmp_path, url):
    assert isinstance(open_store(Settings(data_dir=tmp_path, mongodb_url=url)), SqliteStore)


@needs_pymongo
def test_a_url_selects_mongodb(tmp_path):
    settings = Settings(data_dir=tmp_path, mongodb_url=CLOSED_PORT, mongodb_database="mine")
    store = open_store(settings)
    assert isinstance(store, MongoStore)
    assert (store.hosts, store.database) == ("127.0.0.1:1", "mine")


def test_a_missing_driver_names_the_extra(monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)
    with pytest.raises(DependencyMissing, match=r"careercraft-mcp\[mongodb\]"):
        MongoStore(CLOSED_PORT)


@pytest.mark.parametrize(
    ("url", "hosts", "local"),
    [
        ("mongodb://localhost:27017", "localhost:27017", True),
        ("mongodb://[::1]:27017/?x=1", "[::1]:27017", True),
        ("mongodb://u:p@127.0.0.1:1,127.0.0.1:2/db", "127.0.0.1:1,127.0.0.1:2", True),
        ("mongodb+srv://u:p@c.example.net/?w=1", "c.example.net", False),
        ("mongodb://u:p@ss@localhost,far.example", "localhost,far.example", False),
    ],
)
def test_hosts_leave_out_the_password(url, hosts, local):
    assert mongodb_hosts(url) == hosts
    assert _is_local(hosts) is local


@needs_pymongo
async def test_an_unreachable_server_is_reported_without_the_password():
    with pytest.raises(ProviderError, match="Could not reach MongoDB") as caught:
        await MongoStore(CLOSED_PORT, timeout=0.2).stats()
    assert "hunter2" not in f"{caught.value} {caught.value.__cause__}"
    assert "127.0.0.1:1" in str(caught.value)


@needs_pymongo
@pytest.mark.parametrize(
    ("url", "database"),
    [
        ("mongodb://u:hunter2@b@c:d@localhost", "x"),
        ("mongodb://u:hunter2/3@localhost", "x"),
        ("hunter2", "x"),
        ("mongodb://u:hunter2@localhost", "bad name"),
    ],
)
async def test_unusable_settings_are_reported_without_the_password(url, database):
    with pytest.raises(ValidationFailed) as caught:
        await MongoStore(url, database, timeout=0.2).initialize()
    assert "hunter2" not in str(caught.value)
    assert caught.value.__cause__ is None


@needs_pymongo
def test_info_and_doctor_hide_the_password(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("CAREERCRAFT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CAREERCRAFT_OLLAMA_BASE_URL", "disabled")
    monkeypatch.setenv("CAREERCRAFT_MONGODB_URL", "mongodb://u:hunter2@127.0.0.1:bad")
    get_settings.cache_clear()
    try:
        assert main(["info"]) == 0
        info = capsys.readouterr().out
        assert main(["doctor"]) == 0
        doctor = capsys.readouterr().out
    finally:
        get_settings.cache_clear()
    assert set(json.loads(info)["mongodb_url"]) == {"*"}
    assert "hunter2" not in info + doctor
    assert "storage: MongoDB" in doctor and "[MISS]" in doctor
