"""Read HTML and PDF sources and attach verbatim evidence to sub-questions."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from itertools import zip_longest
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

from app.agents.base import AgentContext
from app.agents.reader.evidence import EvidenceDocument, content_blocks, select_evidence
from app.agents.reader.guard import ReaderTools
from app.agents.reader.retrieval import prefer_retrieved_passages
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

_MAX_HTML_CHARS = 250_000
_READ_LIMIT = {Depth.QUICK: 4, Depth.STANDARD: 8, Depth.DEEP: 12}
# Leave time for evidence selection within the graph's 180-second Reader step.
_SOURCE_TIMEOUT_SECONDS = 120.0


def _pdf_blocks(result: PdfResult) -> list[tuple[str, str]]:
    return [(f"page {page.number}", page.text) for page in result.pages]


async def _read_blocks(tools: ReaderTools, url: str) -> list[tuple[str, str]]:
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


@register_agent("reader")
class ReaderAgent:
    name = "reader"

    async def run(self, state: ResearchState, ctx: AgentContext) -> dict[str, object]:
        if ctx.tools is None:
            raise RuntimeError("Reader requires a tool registry")
        tools = ReaderTools(ctx.tools)
        plan = state["plan"]
        questions = {item.id: item for item in plan.sub_questions} if plan else {}
        sources = {source.url: source for source in state["sources"]}
        previous_reads = {(item.source_id, item.sub_question_id) for item in state["evidence"]}
        cited_sources = {source_id for source_id, _ in previous_reads}
        documents: dict[str, list[EvidenceDocument]] = {}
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
        loop = asyncio.get_running_loop()
        source_deadline = loop.time() + _SOURCE_TIMEOUT_SECONDS
        attempts = 0
        timed_out = False
        for url in sorted(urls, key=sources.__contains__):
            candidates = groups[url]
            existing = sources.get(url)
            candidate = next(iter(candidates.values()))
            source_id = existing.id if existing else f"s-{uuid5(NAMESPACE_URL, url)}"
            pending = [key for key in candidates if (source_id, key) not in previous_reads]
            if not pending:
                continue
            if attempts >= _READ_LIMIT[state["params"].depth] or loop.time() >= source_deadline:
                break
            attempts += 1
            source = Source(
                id=source_id,
                url=url,
                title=candidate.title,
                source_type=candidate.source_type,
                doi=candidate.doi,
            )
            read_timeout = asyncio.timeout_at(source_deadline)
            try:
                async with read_timeout:
                    blocks = await _read_blocks(tools, url)
                content = "\n\n".join(text for _, text in blocks)
                if not content.strip():
                    raise ToolError("The source contained no readable text")
                if existing and source_id in cited_sources and existing.content != content:
                    raise ToolError("The source has changed since it was cited")
            except (ToolError, ValueError, TimeoutError) as exc:
                if read_timeout.expired():
                    timed_out = True
                    break
                reason = "The source read timed out" if isinstance(exc, TimeoutError) else str(exc)
                if existing is None or not existing.accessible:
                    sources[url] = source.model_copy(update={"accessible": False, "error": reason})
                errors.append(AgentError(agent=self.name, message=reason, ref=url))
                continue

            sources[url] = source.model_copy(update={"content": content})
            document = EvidenceDocument(sources[url], content_blocks(blocks))
            for sub_question_id in pending:
                documents.setdefault(sub_question_id, []).append(document)
            if existing is None or not existing.accessible:
                event_timeout = asyncio.timeout_at(source_deadline)
                try:
                    async with event_timeout:
                        await ctx.emit(
                            AgentEvent(
                                type="source_found",
                                data={"source_id": source_id, "title": candidate.title, "url": url},
                            )
                        )
                except TimeoutError:
                    if not event_timeout.expired():
                        raise
                    timed_out = True
                    break

        if timed_out or loop.time() >= source_deadline:
            errors.append(AgentError(agent=self.name, message="Source collection timed out"))

        evidence: list[Evidence] = []
        for sub_question_id, question_documents in documents.items():
            sub_question = questions.get(sub_question_id)
            question = sub_question.text if sub_question else state["question"]
            if ctx.retriever is not None and any(
                document.blocks for document in question_documents
            ):
                question_documents = await prefer_retrieved_passages(
                    ctx.retriever,
                    job_id=state["job_id"],
                    query=question,
                    documents=question_documents,
                )
            evidence.extend(
                await select_evidence(
                    ctx.llm,
                    sub_question_id,
                    question,
                    sub_question.queries if sub_question else [],
                    question_documents,
                )
            )
        return {"sources": list(sources.values()), "evidence": evidence, "errors": errors}
