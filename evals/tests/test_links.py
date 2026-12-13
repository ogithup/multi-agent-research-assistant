import httpx

from evals.metrics import check_links, score_links, source_url
from evals.metrics.links import extract_text, make_client

PAGES = {
    "https://ok.example/paper": (
        200,
        "text/html",
        "<html><body><p>EdgeFace LFW 99.83</p></body></html>",
    ),
    "https://ok.example/redirect": (301, "", ""),
    "https://blocked.example/x": (403, "text/html", "no bots"),
    "https://gone.example/x": (404, "text/html", "not found"),
    "https://flaky.example/x": (503, "text/html", "down"),
}


def _handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == "https://ok.example/redirect":
        return httpx.Response(301, headers={"location": "https://ok.example/paper"})
    if url.startswith("https://nxdomain.example"):
        raise httpx.ConnectError("[Errno -2] Name or service not known", request=request)
    if url.startswith("https://slow.example"):
        raise httpx.ReadTimeout("timeout", request=request)
    code, ctype, body = PAGES[url]
    return httpx.Response(code, headers={"content-type": ctype}, text=body)


def _client() -> httpx.AsyncClient:
    return make_client(transport=httpx.MockTransport(_handler))


async def test_check_links_classifies_statuses() -> None:
    urls = [
        "https://ok.example/paper",
        "https://ok.example/redirect",
        "https://blocked.example/x",
        "https://gone.example/x",
        "https://flaky.example/x",
        "https://nxdomain.example/made-up",
        "https://slow.example/x",
        "ftp://files.example/x",
        "http://127.0.0.1:8000/admin",
        "https://ok.example/paper",  # tekrar: bir kez kontrol edilir
    ]
    async with _client() as client:
        res = await check_links(urls, client)
    status = {u: r.status for u, r in res.items()}
    assert len(res) == 9
    assert status["https://ok.example/paper"] == "ok"
    assert status["https://ok.example/redirect"] == "ok"
    assert res["https://ok.example/redirect"].final_url == "https://ok.example/paper"
    assert status["https://blocked.example/x"] == "blocked"
    assert status["https://gone.example/x"] == "broken"
    assert status["https://flaky.example/x"] == "error"
    assert status["https://nxdomain.example/made-up"] == "broken"
    assert status["https://slow.example/x"] == "error"
    assert status["ftp://files.example/x"] == "broken"
    assert res["http://127.0.0.1:8000/admin"].error == "private_host"
    assert "99.83" in res["https://ok.example/paper"].text

    s = score_links(res.values())
    assert (s.checked, s.ok, s.blocked, s.broken, s.error) == (9, 2, 1, 4, 2)
    assert s.link_validity == round(2 / 9, 4)
    assert s.fabricated_rate == round(4 / 9, 4)
    assert "https://gone.example/x" in (s.broken_urls or [])


def test_source_url_falls_back_to_doi() -> None:
    assert source_url({"url": "https://a.example"}) == "https://a.example"
    assert source_url({"url": "", "doi": "10.1/xyz"}) == "https://doi.org/10.1/xyz"
    assert source_url({}) is None


def test_extract_text_html_and_plain() -> None:
    html = b"<html><head><script>var x=1</script></head><body><p>Tek RTT ile kurulum.</p></body></html>"
    assert "Tek RTT" in extract_text(html, "text/html")
    assert "var x" not in extract_text(html, "text/html")
    assert extract_text(b"duz metin", "text/plain") == "duz metin"


def test_score_links_empty() -> None:
    s = score_links([])
    assert s.checked == 0 and s.link_validity is None and s.fabricated_rate is None
