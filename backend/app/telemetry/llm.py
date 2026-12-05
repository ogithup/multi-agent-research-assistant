"""LLM gateway → Langfuse generation köprüsü (S2-FU-2).

Gateway'in kodu (Oğuz) değişmeden her sağlayıcı çağrısı bir `generation` olur:

    gateway = telemetry.instrument_gateway(LLMGateway(provider, budget_usd=...))

Ne yapar?
  * gateway.provider'ı `TracedProvider` ile sarar: her deneme (retry/fallback dahil) ayrı
    bir generation'dır; başarısız deneme ERROR seviyesiyle görünür.
  * gateway.complete'i sarar: çağrının rolünü (planner/searcher/...) contextvar'a yazar,
    böylece sağlayıcı katmanı rolü bilmeden doğru isimle (`llm.<role>`) kaydeder.
  * Generation, o anda açık olan ajan span'inin (agent_step / traced_node) altına düşer:
    job = trace → ajan = span → LLM çağrısı = generation (NFR-14).

Telemetri hatası asla LLM çağrısını bozmaz. İçerik (prompt/cevap) Langfuse'a kısaltılarak
gider; `TELEMETRY_CAPTURE_CONTENT=false` ile tamamen kapatılır (KVKK / gizli belge).
"""

from __future__ import annotations

import functools
import logging
import os
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from app.telemetry.hooks import LLMCallEvent, on_llm_call

log = logging.getLogger(__name__)

_llm_role: ContextVar[str | None] = ContextVar("llm_role", default=None)

DEFAULT_MAX_CHARS = 8000


@contextmanager
def llm_role(role: str) -> Iterator[None]:
    """Blok boyunca yapılan sağlayıcı çağrılarını `role` ile etiketle.

    instrument_gateway bunu kendisi yapar; gateway'i sarmadan kullanmak isteyen
    (ör. complete içinde tek satır) doğrudan çağırabilir."""
    token = _llm_role.set(role)
    try:
        yield
    finally:
        _llm_role.reset(token)


def current_llm_role() -> str | None:
    return _llm_role.get()


def _capture_enabled() -> bool:
    v = os.getenv("TELEMETRY_CAPTURE_CONTENT")
    return True if v is None else v.strip().lower() in {"1", "true", "yes", "on"}


def _max_chars() -> int:
    try:
        return max(0, int(os.getenv("TELEMETRY_MAX_CHARS", str(DEFAULT_MAX_CHARS))))
    except ValueError:
        return DEFAULT_MAX_CHARS


def _clip(text: str) -> str:
    limit = _max_chars()
    if len(text) <= limit:
        return text
    return f"{text[:limit]}… [+{len(text) - limit} karakter kırpıldı]"


def _messages(system: str, prompt: str) -> Any:
    if not _capture_enabled():
        return None
    return [
        {"role": "system", "content": _clip(system)},
        {"role": "user", "content": _clip(prompt)},
    ]


def _output(text: str) -> Any:
    return _clip(text) if _capture_enabled() else None


def _cost(model: str, input_tokens: int, output_tokens: int, cached: int) -> float:
    try:
        from app.llm.pricing import compute_cost

        return compute_cost(model, input_tokens, output_tokens, cached)
    except Exception:  # fiyatı bilinmeyen model: trace yine yazılır, maliyet 0
        return 0.0


def _emit(evt: LLMCallEvent) -> None:
    try:
        on_llm_call(evt)
    except Exception:  # telemetri asla LLM çağrısını bozmaz
        log.warning("llm telemetry failed", exc_info=True)


class TracedProvider:
    """app.llm.gateway.Provider protokolünü uygulayan sarmalayıcı."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner

    async def generate(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        json_schema: dict[str, Any] | None,
        cache_system: bool,
        timeout_s: float,
    ) -> Any:
        role = _llm_role.get() or "unknown"
        meta: dict[str, Any] = {"structured": json_schema is not None, "cache_system": cache_system}
        start = time.monotonic()
        try:
            resp = await self.inner.generate(
                model=model,
                system=system,
                prompt=prompt,
                json_schema=json_schema,
                cache_system=cache_system,
                timeout_s=timeout_s,
            )
        except BaseException as exc:
            _emit(
                LLMCallEvent(
                    role=role,
                    model=model,
                    latency_ms=(time.monotonic() - start) * 1000,
                    input=_messages(system, prompt),
                    error=f"{type(exc).__name__}: {exc}",
                    metadata=meta,
                )
            )
            raise
        in_tok = int(getattr(resp, "input_tokens", 0) or 0)
        out_tok = int(getattr(resp, "output_tokens", 0) or 0)
        cached = int(getattr(resp, "cached_input_tokens", 0) or 0)
        _emit(
            LLMCallEvent(
                role=role,
                model=model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cached_tokens=cached,
                cost_usd=_cost(model, in_tok, out_tok, cached),
                latency_ms=(time.monotonic() - start) * 1000,
                input=_messages(system, prompt),
                output=_output(str(getattr(resp, "text", ""))),
                metadata=meta,
            )
        )
        return resp


def instrument_gateway[G](gateway: G) -> G:
    """LLMGateway örneğini yerinde enstrümante eder ve geri döner (idempotent).

    FakeLLM gibi `provider` alanı olmayan istemcilerde sadece rol etiketlenir."""
    if getattr(gateway, "_telemetry_instrumented", False):
        return gateway
    provider = getattr(gateway, "provider", None)
    if provider is not None and not isinstance(provider, TracedProvider):
        gateway.provider = TracedProvider(provider)  # type: ignore[attr-defined]

    original: Callable[..., Awaitable[Any]] = gateway.complete  # type: ignore[attr-defined]
    # Sağlayıcısı olmayan istemci (FakeLLM): generation'ı complete seviyesinde yaz,
    # böylece LLM_FAKE=true ile geliştirirken de Langfuse'ta tam ağaç görünür.
    direct = provider is None

    @functools.wraps(original)
    async def complete(*, role: str, **kwargs: Any) -> Any:
        with llm_role(role):
            if not direct:
                return await original(role=role, **kwargs)
            start = time.monotonic()
            system, prompt = str(kwargs.get("system", "")), str(kwargs.get("prompt", ""))
            try:
                result = await original(role=role, **kwargs)
            except BaseException as exc:
                _emit(
                    LLMCallEvent(
                        role=role,
                        model="fake",
                        latency_ms=(time.monotonic() - start) * 1000,
                        input=_messages(system, prompt),
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )
                raise
            text = result.model_dump_json() if hasattr(result, "model_dump_json") else str(result)
            _emit(
                LLMCallEvent(
                    role=role,
                    model="fake",
                    latency_ms=(time.monotonic() - start) * 1000,
                    input=_messages(system, prompt),
                    output=_output(text),
                )
            )
            return result

    gateway.complete = complete  # type: ignore[attr-defined]
    gateway._telemetry_instrumented = True  # type: ignore[attr-defined]
    return gateway
