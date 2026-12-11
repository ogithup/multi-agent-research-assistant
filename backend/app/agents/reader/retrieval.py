"""Verify retrieved chunks against the current source before preferring their passages."""

from dataclasses import replace

from sqlalchemy.exc import SQLAlchemyError

from app.agents.base import RetrieverLike
from app.agents.reader.evidence import EvidenceDocument
from app.rag.retriever import HybridRetriever, RetrievedChunk
from app.tools.base import ToolError


async def prefer_retrieved_passages(
    retriever: RetrieverLike,
    *,
    job_id: str,
    query: str,
    documents: list[EvidenceDocument],
) -> list[EvidenceDocument]:
    by_url = {document.source.url: document for document in documents}
    try:
        if isinstance(retriever, HybridRetriever):
            hits = await retriever.search_sources(query, job_id=job_id, source_urls=list(by_url))
        else:
            hits = await retriever.search(query, job_id=job_id)
    except (SQLAlchemyError, ToolError, ValueError, TimeoutError):
        return documents

    preferred: dict[str, list[tuple[str, str]]] = {}
    for hit in hits:
        if not isinstance(hit, RetrievedChunk) or not hit.text.strip():
            continue
        document = by_url.get(hit.source_url)
        if document is None:
            continue
        for location, text in document.blocks:
            same_location = (
                location == f"page {hit.page}"
                if hit.page is not None
                else not location.startswith("page ")
            )
            if same_location and hit.text in text:
                preferred.setdefault(hit.source_url, []).append((location, hit.text))

    return [
        replace(document, preferred=tuple(preferred[document.source.url]))
        if document.source.url in preferred
        else document
        for document in documents
    ]
