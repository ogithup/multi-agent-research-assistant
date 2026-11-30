"""Read HTML and PDF sources and attach verbatim evidence to sub-questions."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from itertools import zip_longest
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

from app.agents.base import AgentContext, ToolRegistryLike
from app.orchestrator.contracts import (
    AgentError,
    AgentEvent,
    Depth,
    Evidence,
    Source,
    SourceCandidate,
)
from app.orchestrator.registry import register_agent
from app.orchestrator.state import ResearchState
from app.tools.base import ToolError
from app.tools.fetch import BinaryContentError
from app.tools.pdf import PdfResult

_MAX_QUOTE_CHARS = 400
_MAX_EVIDENCE = 3
_MAX_HTML_CHARS = 250_000
_READ_LIMIT = {Depth.QUICK: 4, Depth.STANDARD: 8, Depth.DEEP: 12}
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n\s*\n")
_WORDS = re.compile(r"[^\W_]{3,}")
_STOP_WORDS = frozenset(
    "and are can does for from how that the this was were what when which with "  # noqa: SIM905
    "bir bunu hangi kadar nasıl nedir olarak olan veya için ile göre".split()
)


def _pdf_blocks(result: PdfResult) -> list[tuple[str, str]]:
    return [(f"page {page.number}", page.text) for page in result.pages]


async def _read_blocks(tools: ToolRegistryLike, url: str) -> list[tuple[str, str]]:
    parts = urlsplit(url)
    is_arxiv = (
        parts.hostname in {"arxiv.org", "www.arxiv.org"}
        and parts.username is None
        and parts.scheme in {"http", "https"}
        and parts.port in {None, (443 if parts.scheme == "https" else 80)}
    )
    if is_arxiv and parts.path.startswith("/abs/"):
        try:
            pdf_url = f"https://arxiv.org/pdf/{parts.path.removeprefix('/abs/')}"
            return _pdf_blocks(await tools.get("pdf").run(url=pdf_url))
        except ToolError:
            # The abstract is useful when the full text cannot be opened.
            pass
    if parts.path.lower().endswith(".pdf") or (is_arxiv and parts.path.startswith("/pdf/")):
        return _pdf_blocks(await tools.get("pdf").run(url=url))

    try:
        result = await tools.get("fetch").run(url=url)
    except BinaryContentError:
        return _pdf_blocks(await tools.get("pdf").run(url=url))

    if isinstance(result, Mapping):
        text, location = result.get("text"), result.get("location")
    else:
        text, location = getattr(result, "text", None), None
    if not isinstance(text, str) or not text.strip():
        raise ToolError("The source contained no readable text")
    paragraphs = [line.strip() for line in text[:_MAX_HTML_CHARS].splitlines() if line.strip()]
    if isinstance(location, str) and location.strip():
        return [(location, "\n".join(paragraphs))]
    return [(f"paragraph {index}", text) for index, text in enumerate(paragraphs, 1)]


def _passages(text: str) -> Iterator[str]:
    for sentence in _SENTENCE_BREAK.split(text):
        remaining = sentence.strip()
        while len(remaining) > _MAX_QUOTE_CHARS:
            end = remaining.rfind(" ", 0, _MAX_QUOTE_CHARS) + 1 or _MAX_QUOTE_CHARS
            yield remaining[:end].rstrip()
            remaining = remaining[end:].lstrip()
        if remaining:
            yield remaining


def _evidence(
    source: Source, sub_question_id: str, question: str, blocks: list[tuple[str, str]]
) -> list[Evidence]:
    question_terms = set(_WORDS.findall(question.casefold())) - _STOP_WORDS
    if not question_terms:
        return []
    matches: dict[tuple[str, str], float] = {}
    for location, text in blocks:
        for quote in _passages(text):
            hits = question_terms.intersection(_WORDS.findall(quote.casefold()))
            if hits:
                matches[(location, quote)] = len(hits) / len(question_terms)
    ranked = sorted(matches, key=matches.__getitem__, reverse=True)[:_MAX_EVIDENCE]
    return [
        Evidence(
            id=f"e-{uuid5(NAMESPACE_URL, repr((source.id, sub_question_id, location, quote)))}",
            source_id=source.id,
            sub_question_id=sub_question_id,
            quote=quote,
            location=location,
            claim=quote,
            score=matches[(location, quote)],
        )
        for location, quote in ranked
    ]


@register_agent("reader")
class ReaderAgent:
    name = "reader"

    async def run(self, state: ResearchState, ctx: AgentContext) -> dict[str, object]:
        tools = ctx.tools
        if tools is None:
            raise RuntimeError("Reader requires a tool registry")
        plan = state["plan"]
        questions = {item.id: item.text for item in plan.sub_questions} if plan else {}
        sources = {source.url: source for source in state["sources"]}
        previous_reads = {(item.source_id, item.sub_question_id) for item in state["evidence"]}
        cited_sources = {source_id for source_id, _ in previous_reads}
        evidence: list[Evidence] = []
        errors: list[AgentError] = []
        groups: dict[str, dict[str, SourceCandidate]] = {}
        by_question: dict[str, list[str]] = {}
        for candidate in state["candidates"]:
            candidates = groups.setdefault(candidate.url, {})
            if candidate.sub_question_id not in candidates:
                candidates[candidate.sub_question_id] = candidate
                by_question.setdefault(candidate.sub_question_id, []).append(candidate.url)

        # Take the best remaining candidate from each sub-question before its next result.
        urls = dict.fromkeys(
            url for batch in zip_longest(*by_question.values()) for url in batch if url is not None
        )
        attempts = 0
        for url in sorted(urls, key=sources.__contains__):
            candidates = groups[url]
            existing = sources.get(url)
            candidate = next(iter(candidates.values()))
            source_id = existing.id if existing else f"s-{uuid5(NAMESPACE_URL, url)}"
            pending = [key for key in candidates if (source_id, key) not in previous_reads]
            if not pending:
                continue
            if attempts >= _READ_LIMIT[state["params"].depth]:
                break
            attempts += 1
            source = Source(
                id=source_id,
                url=url,
                title=candidate.title,
                source_type=candidate.source_type,
                doi=candidate.doi,
            )
            try:
                blocks = await _read_blocks(tools, url)
                content = "\n\n".join(text for _, text in blocks)
                if not content.strip():
                    raise ToolError("The source contained no readable text")
                if existing and source_id in cited_sources and existing.content != content:
                    raise ToolError("The source has changed since it was cited")
            except (ToolError, ValueError) as exc:
                reason = str(exc)
                if existing is None or not existing.accessible:
                    sources[url] = source.model_copy(update={"accessible": False, "error": reason})
                errors.append(AgentError(agent=self.name, message=reason, ref=url))
                continue

            sources[url] = source.model_copy(update={"content": content})
            for sub_question_id in pending:
                question = questions.get(sub_question_id, state["question"])
                evidence.extend(_evidence(sources[url], sub_question_id, question, blocks))
            if existing is None or not existing.accessible:
                await ctx.emit(
                    AgentEvent(
                        type="source_found",
                        data={"source_id": source_id, "title": candidate.title, "url": url},
                    )
                )

        return {"sources": list(sources.values()), "evidence": evidence, "errors": errors}
