"""Sentetik LLM sağlayıcısı: kasetleri API anahtarı olmadan üretmek için (`make seed-cassettes`).

İstemler gerçek akıştan gelir (gerçek graph, ajanlar, gateway ve fixture araçları); sadece
cevaplar burada üretilir. Kaset bu yüzden istem değişikliklerini birebir yakalar.
Cevaplar fixture verisine dayanır, ama gerçek bir modelin çıktısı değildir: kalite
ölçümü için değil, akışı ve sözleşmeleri test etmek içindir. Gerçek kayıt:
`make record-cassettes`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.llm.gateway import ProviderResponse

_PLAN = {
    "sub_questions": [
        {
            "text": "EdgeFace ve GhostFaceNets LFW doğrulama doğruluğu nedir?",
            "queries": [
                "EdgeFace LFW accuracy",
                "GhostFaceNets LFW accuracy",
                "lightweight face recognition LFW benchmark",
            ],
            "source_types": ["web"],
        },
        {
            "text": "İki model IJB-C'de TAR@FAR=1e-4 ölçütünde nasıl sonuç veriyor?",
            "queries": [
                "EdgeFace IJB-C TAR FAR 1e-4",
                "GhostFaceNets IJB-C results",
                "IJB-C verification lightweight models",
            ],
            "source_types": ["web"],
        },
        {
            "text": "Parametre sayısı ve FLOPs açısından nasıl karşılaştırılıyorlar?",
            "queries": [
                "EdgeFace parameters MFLOPs",
                "GhostFaceNets FLOPs parameters",
                "EFaR 2023 efficient face recognition competition",
            ],
            "source_types": ["web"],
        },
        {
            "text": "Aynı cihazda ölçülmüş mobil gecikme karşılaştırması var mı?",
            "queries": [
                "EdgeFace mobile latency",
                "GhostFaceNets inference latency mobile",
                "face recognition latency same device benchmark",
            ],
            "source_types": ["web"],
        },
    ],
    "rationale": "Doğruluk, IJB-C, verimlilik ve gecikme ayrı alt sorularda ele alınır.",
}

_EVIDENCE = re.compile(
    r'<evidence id="(?P<id>[^"]*)" source="(?P<source>[^"]*)"[^>]*>\n(?P<quote>.*?)\n</evidence>',
    re.DOTALL,
)

_DOCUMENT = re.compile(
    r'<document id="(?P<id>[^"]*)" n="(?P<n>\d+)" source="(?P<url>[^"]*)">\n(?P<body>.*?)\n</document>',
    re.DOTALL,
)


def _clip(text: str, limit: int = 220) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _writer(prompt: str) -> str:
    docs = [(int(m["n"]), m["body"].split("\n", 1)) for m in _DOCUMENT.finditer(prompt)]
    if not docs:
        return "## Özet\nOkunabilen kaynak yok.\n"
    lines = []
    for n, parts in docs:
        title = parts[0].strip()
        quote = next(
            (
                q[2:]
                for q in (parts[1] if len(parts) > 1 else "").splitlines()
                if q.startswith("- ")
            ),
            parts[1] if len(parts) > 1 else "",
        )
        lines.append(f"- **{_clip(title, 80)}:** {_clip(quote)} [{n}]")
    cited = " ".join(f"[{n}]" for n, _ in docs[:3])
    return (
        "## Özet\n"
        "Kaynaklar EdgeFace ve GhostFaceNets için LFW ve IJB-C (TAR@FAR=1e-4) sonuçlarını, "
        f"parametre ve FLOPs değerlerini raporluyor {cited}.\n\n"
        "## Bulgular\n" + "\n".join(lines) + "\n\n"
        "## Sınırlılıklar\n"
        "İki modeli aynı cihaz ve koşullarda ölçen bir gecikme kaydı kaynaklarda yer almıyor.\n"
    )


def _writer_summary(prompt: str) -> str:
    return (
        "Kaynaklar EdgeFace ve GhostFaceNets için LFW ve IJB-C sonuçlarını, parametre ve "
        "FLOPs değerlerini raporluyor; aynı cihazda gecikme karşılaştırması kaynaklarda yok."
    )


def _writer_limitations(prompt: str) -> str:
    return (
        "- Bazı metrikler yalnızca tek bir kaynakta geçiyor.\n"
        "- İki modeli aynı cihazda ölçen bir gecikme kaydı bulunamadı.\n"
        "- Sonuçlar farklı veri seti protokollerine dayanıyor olabilir."
    )


def _analyst(prompt: str) -> dict[str, Any]:
    """Kanıt id'leri prompt'tan alınır; Analyst'in doğrulaması geçerli id'leri korur."""
    items = [(m["id"], m["quote"], m["source"]) for m in _EVIDENCE.finditer(prompt)]
    # One finding per distinct source (up to 4), so the report cites several sources.
    seen: set[str] = set()
    picked: list[tuple[str, str]] = []
    for eid, quote, source in items:
        if source not in seen and len(picked) < 4:
            seen.add(source)
            picked.append((eid, quote))
    findings = [
        {"statement": _clip(quote, 160), "evidence_ids": [eid], "confidence": "medium"}
        for eid, quote in picked
    ]
    lfw = [(eid, q) for eid, q, _ in items if "LFW" in q][:2]
    rows = (
        [
            {
                "metric": "LFW doğruluk",
                "cells": [
                    {"subject": f"kaynak {i}", "value": _clip(q, 40), "evidence_ids": [eid]}
                    for i, (eid, q) in enumerate(lfw, 1)
                ],
            }
        ]
        if lfw
        else []
    )
    return {
        "findings": findings,
        "table_rows": rows,
        "contradictions": [],
        "unknowns": ["İki modeli aynı cihazda ölçen bir gecikme kaydı yok."],
    }


class SeedProvider:
    """app.llm.gateway.Provider; rolü istemin biçiminden tanır."""

    cassette_note = (
        "SENTETİK kaset (make seed-cassettes): istemler gerçek akıştan, cevaplar "
        "tests/integration/seed.py'den; token sayıları tahmini. Gerçek kayıt: make record-cassettes."
    )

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
        props = set((json_schema or {}).get("properties", {}))
        if "sub_questions" in props:
            text = json.dumps(_PLAN, ensure_ascii=False)
        elif "queries" in props:
            sub = json.loads(prompt).get("sub_question", "")
            text = json.dumps({"queries": [f"{sub} benchmark"]}, ensure_ascii=False)
        elif "findings" in props:
            text = json.dumps(_analyst(prompt), ensure_ascii=False)
        elif "terms" in props:
            text = json.dumps(
                {"terms": ["EdgeFace", "GhostFaceNets", "LFW", "IJB-C", "FLOPs", "parameters"]}
            )
        elif json_schema is None and "<findings>" in prompt:
            text = _writer_summary(prompt)
        elif json_schema is None and "<facts>" in prompt:
            text = _writer_limitations(prompt)
        elif json_schema is None and "<document" in prompt:
            text = _writer(prompt)
        else:
            raise NotImplementedError(
                f"SeedProvider bu çağrıyı tanımıyor (şema alanları: {sorted(props)}). "
                "tests/integration/seed.py'ye bir dal ekleyin."
            )
        return ProviderResponse(
            text=text,
            input_tokens=max(1, (len(system) + len(prompt)) // 4),
            output_tokens=max(1, len(text) // 4),
        )
