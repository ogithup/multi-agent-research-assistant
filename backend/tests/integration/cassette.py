"""Kayıtlı LLM yanıtları (cassette) — entegrasyon testleri ağa ve API anahtarına muhtaç olmasın.

`CassetteProvider`, LLM gateway'in `Provider` protokolünü uygular; gateway'in kendisi
(retry, fallback, yapılandırılmış çıktı, maliyet defteri, bütçe) testte GERÇEKTEN çalışır.

Modlar (`LLM_CASSETTE` env):
  replay (varsayılan)  Sadece kasetten cevap verir; ağ yok. CI bu modda çalışır.
  record               Gerçek sağlayıcıyı (LiteLLM) çağırır, cevabı kasete yazar.
                       `make record-cassettes` (ANTHROPIC_API_KEY gerekir, maliyeti birkaç sent).
                       `LLM_CASSETTE_SEED=1` ile gerçek LLM yerine sentetik `SeedProvider`
                       (`make seed-cassettes`, anahtarsız; istemler yine gerçek akıştan gelir).

Eşleştirme:
  1) Tam eşleşme: sha256(model, system, prompt, json_schema). Aynı istem birden çok
     kez sorulursa cevaplar sırayla verilir.
  2) Tam eşleşme yoksa: aynı rol + model için n'inci kayıt (prompt değişti ama akış aynı).
     Cevap yine verilir, `stale` listesine yazılır ve test sonunda uyarı basılır:
     "prompt değişti, kaseti yeniden kaydedin". `LLM_CASSETTE_STRICT=1` bunu hataya çevirir.
  Hiçbiri yoksa `CassetteMissError` — gateway bunu yeniden denemez, test net hata verir.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.llm.gateway import Provider, ProviderResponse

CASSETTE_DIR = Path(__file__).parent / "cassettes"
FORMAT_VERSION = 1


class CassetteMissError(Exception):
    """Kasette karşılığı olmayan LLM çağrısı (replay modunda)."""


def _role() -> str | None:
    try:
        from app.telemetry import current_llm_role
    except ImportError:  # pragma: no cover
        return None
    return current_llm_role()


def request_key(*, model: str, system: str, prompt: str, json_schema: dict[str, Any] | None) -> str:
    payload = json.dumps(
        {"model": model, "system": system, "prompt": prompt, "schema": json_schema},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


@dataclass
class Interaction:
    key: str
    role: str | None
    model: str
    prompt_preview: str
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0

    def response(self) -> ProviderResponse:
        return ProviderResponse(
            text=self.text,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cached_input_tokens=self.cached_input_tokens,
        )


@dataclass
class CassetteProvider:
    path: Path
    mode: str = "replay"
    inner: Provider | None = None
    strict: bool = False
    note: str = ""
    interactions: list[Interaction] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)
    recorded: list[Interaction] = field(default_factory=list)
    _by_key_cursor: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    _by_slot_cursor: dict[tuple[str | None, str], int] = field(
        default_factory=lambda: defaultdict(int)
    )

    @classmethod
    def load(
        cls, name: str, *, mode: str | None = None, inner: Provider | None = None
    ) -> CassetteProvider:
        mode = (mode or os.getenv("LLM_CASSETTE", "replay")).strip().lower()
        if mode not in {"replay", "record"}:
            raise ValueError(f"LLM_CASSETTE={mode!r}: 'replay' veya 'record' olmalı")
        path = CASSETTE_DIR / f"{name}.json"
        strict = os.getenv("LLM_CASSETTE_STRICT", "").strip().lower() in {"1", "true", "yes"}
        cas = cls(path=path, mode=mode, inner=inner, strict=strict)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("version") != FORMAT_VERSION:
                raise ValueError(f"{path.name}: desteklenmeyen kaset sürümü {data.get('version')}")
            cas.note = str(data.get("note", ""))
            cas.interactions = [Interaction(**i) for i in data.get("interactions", [])]
        elif mode == "replay":
            raise FileNotFoundError(
                f"{path} yok. Kaydetmek için: LLM_CASSETTE=record make test-integration"
            )
        if mode == "record" and inner is None:
            raise ValueError("record modu gerçek bir sağlayıcı (inner) ister")
        return cas

    # ---- Provider protokolü ----
    async def generate(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        json_schema: dict[str, Any] | None,
        cache_system: bool,
        timeout_s: float,
    ) -> ProviderResponse:
        key = request_key(model=model, system=system, prompt=prompt, json_schema=json_schema)
        role = _role()
        if self.mode == "record":
            assert self.inner is not None
            resp = await self.inner.generate(
                model=model,
                system=system,
                prompt=prompt,
                json_schema=json_schema,
                cache_system=cache_system,
                timeout_s=timeout_s,
            )
            self.recorded.append(
                Interaction(
                    key=key,
                    role=role,
                    model=model,
                    prompt_preview=prompt[:200],
                    text=resp.text,
                    input_tokens=resp.input_tokens,
                    output_tokens=resp.output_tokens,
                    cached_input_tokens=resp.cached_input_tokens,
                )
            )
            return resp
        return self._replay(key, role, model, prompt)

    def _replay(self, key: str, role: str | None, model: str, prompt: str) -> ProviderResponse:
        exact = [i for i in self.interactions if i.key == key]
        if exact:
            idx = self._by_key_cursor[key]
            self._by_key_cursor[key] += 1
            return exact[min(idx, len(exact) - 1)].response()

        slot = (role, model)
        same_slot = [i for i in self.interactions if (i.role, i.model) == slot]
        idx = self._by_slot_cursor[slot]
        self._by_slot_cursor[slot] += 1
        if idx < len(same_slot):
            msg = f"{role or '?'}/{model} #{idx + 1}: prompt değişti (key {key})"
            if self.strict:
                raise CassetteMissError(f"{self.path.name}: {msg}. Kaseti yeniden kaydedin.")
            self.stale.append(msg)
            return same_slot[idx].response()
        raise CassetteMissError(
            f"{self.path.name}: {role or '?'}/{model} için kayıt yok "
            f"(istem başı: {prompt[:80]!r}). Kaydetmek için: make record-cassettes"
        )

    # ---- kayıt ----
    def save(self) -> None:
        if self.mode != "record":
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "version": FORMAT_VERSION,
            "note": getattr(
                self.inner,
                "cassette_note",
                "make record-cassettes ile kaydedildi; elle düzenlemeyin.",
            ),
            "interactions": [i.__dict__ for i in self.recorded],
        }
        self.path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
