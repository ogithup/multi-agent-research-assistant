"""Kaset mekanizmasının kendisi (Docker gerektirmez)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app import telemetry
from app.llm.gateway import ProviderResponse
from tests.integration import cassette as cas_mod
from tests.integration.cassette import CassetteMissError, CassetteProvider


class Echo:
    def __init__(self) -> None:
        self.n = 0

    async def generate(self, *, prompt: str, **_: Any) -> ProviderResponse:
        self.n += 1
        return ProviderResponse(f"cevap-{self.n}:{prompt}", 10, 2)


def _call(cas: CassetteProvider, prompt: str, role: str = "writer") -> Any:
    async def go() -> ProviderResponse:
        with telemetry.llm_role(role):
            return await cas.generate(
                model="m", system="s", prompt=prompt, json_schema=None,
                cache_system=False, timeout_s=1,
            )  # fmt: skip

    return go()


@pytest.fixture
def tmp_cassettes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(cas_mod, "CASSETTE_DIR", tmp_path)
    monkeypatch.delenv("LLM_CASSETTE_STRICT", raising=False)
    return tmp_path


async def test_record_then_replay_exact(tmp_cassettes: Path) -> None:
    rec = CassetteProvider.load("x", mode="record", inner=Echo())
    assert (await _call(rec, "a")).text == "cevap-1:a"
    assert (await _call(rec, "a")).text == "cevap-2:a"  # aynı istem, farklı cevap
    rec.save()

    rep = CassetteProvider.load("x", mode="replay")
    assert [(await _call(rep, "a")).text for _ in range(3)] == [
        "cevap-1:a",
        "cevap-2:a",
        "cevap-2:a",  # sonuncusu tekrarlanır
    ]
    assert rep.stale == []
    assert (await _call(rep, "a")).input_tokens == 10


async def test_changed_prompt_falls_back_by_role_and_warns(tmp_cassettes: Path) -> None:
    rec = CassetteProvider.load("y", mode="record", inner=Echo())
    await _call(rec, "eski istem")
    rec.save()

    rep = CassetteProvider.load("y", mode="replay")
    assert (await _call(rep, "yeni istem")).text == "cevap-1:eski istem"
    assert len(rep.stale) == 1 and "prompt değişti" in rep.stale[0]
    with pytest.raises(CassetteMissError, match="kayıt yok"):
        await _call(rep, "üçüncü")  # writer için ikinci kayıt yok
    with pytest.raises(CassetteMissError):
        await _call(CassetteProvider.load("y", mode="replay"), "x", role="planner")


async def test_strict_mode_rejects_stale(
    tmp_cassettes: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = CassetteProvider.load("z", mode="record", inner=Echo())
    await _call(rec, "a")
    rec.save()
    monkeypatch.setenv("LLM_CASSETTE_STRICT", "1")
    with pytest.raises(CassetteMissError, match="yeniden kaydedin"):
        await _call(CassetteProvider.load("z", mode="replay"), "b")


def test_missing_cassette_and_bad_mode(tmp_cassettes: Path) -> None:
    with pytest.raises(FileNotFoundError, match="record"):
        CassetteProvider.load("yok", mode="replay")
    with pytest.raises(ValueError, match="replay"):
        CassetteProvider.load("yok", mode="live")
    with pytest.raises(ValueError, match="inner"):
        CassetteProvider.load("yok", mode="record")
