"""Hata takibi: Sentry (S4-FU-3 · sahibi: Furkan).

``SENTRY_DSN`` yoksa hiçbir şey yapmaz (lokal, CI, testler). Varsa API ve worker'daki
yakalanmamış hatalar, ERROR seviyesindeki loglar ve arq işlerindeki hatalar Sentry'ye gider.

Paket import edilirken bir kez çağrılır (``app.telemetry.__init__``): ``app.main`` FastAPI
uygulamasını modül seviyesinde kurduğu için Sentry'nin Starlette entegrasyonu uygulamadan
önce yüklenmiş olur. ``init_telemetry()`` da çağırır; ikinci çağrı no-op.

Ortam değişkenleri:
    SENTRY_DSN                  proje DSN'i (fly secrets)
    SENTRY_ENVIRONMENT          varsayılan APP_ENV (staging / prod)
    SENTRY_TRACES_SAMPLE_RATE   performans izleme oranı, varsayılan 0 (sadece hatalar)
    APP_RELEASE                 deploy'un commit'i (deploy iş akışı verir), yoksa APP_VERSION

Kişisel veri gönderilmez (``_privacy_options``): kullanıcı bilgisi, istek gövdesi ve yerel
değişkenler toplanmaz; Authorization / Cookie başlıkları olaydan silinir (araştırma soruları
kullanıcı verisidir).
"""

from __future__ import annotations

import logging
import os
from typing import Any

log = logging.getLogger(__name__)

_SENSITIVE_HEADERS = frozenset({"authorization", "cookie", "set-cookie", "x-api-key"})
_initialized = False


def _scrub(event: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any] | None:
    request = event.get("request")
    if isinstance(request, dict):
        headers = request.get("headers")
        if isinstance(headers, dict):
            for key in list(headers):
                if key.lower() in _SENSITIVE_HEADERS:
                    headers[key] = "[Filtered]"
        request.pop("data", None)
        request.pop("cookies", None)
    return event


def _sample_rate() -> float:
    try:
        return min(max(float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0")), 0.0), 1.0)
    except ValueError:
        return 0.0


def _privacy_options(sdk_version: str) -> dict[str, Any]:
    """Kişisel veri kapalı. SDK 3 ``data_collection`` kullanır, SDK 2 ``send_default_pii``."""
    if sdk_version.split(".", 1)[0] in {"0", "1", "2"}:
        return {"send_default_pii": False, "include_local_variables": False}
    return {
        "data_collection": {
            "user_info": False,
            "http_bodies": [],
            # Yerel değişkenlerde kullanıcı sorusu / API anahtarı olabilir.
            "stack_frame_variables": False,
            # LLM istem/cevapları (soru + okunan web içeriği) Langfuse'ta kalır, Sentry'ye gitmez.
            "gen_ai": {"inputs": False, "outputs": False},
        }
    }


def init_error_tracking(*, dsn: str | None = None, release: str | None = None) -> bool:
    """Sentry'yi başlatır. Başlatıldıysa True; DSN yoksa ya da hata olursa False (asla fırlatmaz)."""
    global _initialized
    if _initialized:
        return True
    dsn = dsn or os.getenv("SENTRY_DSN")
    if not dsn:
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.logging import LoggingIntegration

        integrations: list[Any] = [
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
        ]
        try:  # arq entegrasyonu: worker işlerindeki hatalar iş adıyla gelir
            from sentry_sdk.integrations.arq import ArqIntegration

            integrations.append(ArqIntegration())
        except Exception:  # arq kurulu değilse ya da SDK sürümü desteklemiyorsa
            log.debug("Sentry arq entegrasyonu yüklenemedi", exc_info=True)

        options: dict[str, Any] = {
            "dsn": dsn,
            "environment": os.getenv("SENTRY_ENVIRONMENT") or os.getenv("APP_ENV", "dev"),
            "release": release or os.getenv("APP_RELEASE") or os.getenv("APP_VERSION"),
            "traces_sample_rate": _sample_rate(),
            "max_request_body_size": "never",
            "before_send": _scrub,
            "integrations": integrations,
        }
        options.update(_privacy_options(sentry_sdk.VERSION))
        sentry_sdk.init(**options)
    except Exception:
        log.warning("Sentry başlatılamadı, hata takibi kapalı", exc_info=True)
        return False
    _initialized = True
    return True


def error_tracking_enabled() -> bool:
    return _initialized
