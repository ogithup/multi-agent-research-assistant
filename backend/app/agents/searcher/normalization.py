"""Normalize citation identities while preserving the original fetch URL."""

import re
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

_DOI_PREFIX = re.compile(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", re.IGNORECASE)
_DOI = re.compile(r"10\.\d{4,9}/\S+")
_ARXIV_HOSTS = {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}
_ARXIV_KEY_PREFIX = "arxiv.org/abs/"
_ARXIV_ID = re.compile(r"([0-9]{4}\.[0-9]{4,5}|[a-z-]+(?:\.[a-z-]+)?/[0-9]{7})(?:v[0-9]+)?")
_ARXIV_PATH = re.compile(r"/(?:abs|pdf)/(.+?)(?:\.pdf)?")
_TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid"}


def normalize_doi(value: str) -> str | None:
    doi = unquote(_DOI_PREFIX.sub("", value.strip(), count=1)).strip().lower()
    return doi if _DOI.fullmatch(doi) else None


def arxiv_identity_from_id(value: str) -> str | None:
    match = _ARXIV_ID.fullmatch(value.strip())
    return f"{_ARXIV_KEY_PREFIX}{match[1]}" if match else None


def canonical_url(value: str) -> str | None:
    """Build a deduplication key for a usable HTTP(S) URL."""
    value = value.strip()
    if any(ord(character) <= 32 or ord(character) == 127 for character in value):
        return None
    try:
        parts = urlsplit(value)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not host or parts.username is not None:
        return None

    host = host.rstrip(".")
    if not host:
        return None
    path = parts.path.rstrip("/") or "/"
    default_port = 443 if parts.scheme == "https" else 80
    if host in _ARXIV_HOSTS and port in {None, default_port}:
        match = _ARXIV_PATH.fullmatch(path)
        if match and (identity := arxiv_identity_from_id(match[1])):
            return identity

    authority = f"[{host}]" if ":" in host else host
    if port is not None and port != default_port:
        authority = f"{authority}:{port}"
    query = urlencode(
        sorted(
            (
                (key, item)
                for key, item in parse_qsl(parts.query, keep_blank_values=True)
                if not key.lower().startswith("utm_") and key.lower() not in _TRACKING_PARAMS
            ),
            key=lambda parameter: parameter[0],
        )
    )
    return f"{authority}{path}?{query}" if query else f"{authority}{path}"


def arxiv_identity_from_url(url: str) -> str | None:
    identity = canonical_url(url)
    if identity and identity.startswith(_ARXIV_KEY_PREFIX):
        return arxiv_identity_from_id(identity.removeprefix(_ARXIV_KEY_PREFIX))
    return None


def doi_from_url(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.hostname in {"doi.org", "dx.doi.org"}:
        return normalize_doi(parts.path.lstrip("/"))
    return None
