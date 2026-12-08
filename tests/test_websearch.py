"""Open web search for research: SearXNG's results, the pages read, and nothing private reached."""
import json
import socket

import httpx
import pytest

from agentcollab import research, websearch


def resolve_to(addr):
    return lambda host, port, proto=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addr, port))]


@pytest.mark.parametrize("url,addr", [("http://intranet/x", "10.0.0.5"), ("http://x.example/", "127.0.0.1"),
                                      ("http://meta.example/", "169.254.169.254"), ("ftp://x.example/", "8.8.8.8"),
                                      ("http://x.example:8080/", "8.8.8.8"), ("http://u:p@x.example/", "8.8.8.8")])
def test_private_or_odd_addresses_are_refused(url, addr):
    with pytest.raises(websearch.Refused):
        websearch.public(url, resolve_to(addr))


def test_a_redirect_into_the_private_network_is_refused():
    def pages(r: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://inside.example/secret"})
    names = {"pub.example": "93.184.216.34", "inside.example": "10.1.2.3"}

    def resolve(host, port, proto=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (names[host], port))]
    with httpx.Client(transport=httpx.MockTransport(pages)) as c, pytest.raises(websearch.Refused):
        websearch.read("https://pub.example/a", c, resolve)


def test_a_page_is_read_as_text():
    page = "<html><script>x=1</script><h1>GLP-1</h1><p>Sales grew 30%&nbsp;in 2026.</p></html>"
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(
            200, text=page, headers={"content-type": "text/html"}))) as c:
        got = websearch.read("https://pub.example/", c, resolve_to("93.184.216.34"))
    assert got == "GLP-1\nSales grew 30% in 2026."


def test_the_hub_researches_with_searxng_and_its_own_model(monkeypatch):
    monkeypatch.setattr(websearch.socket, "getaddrinfo", resolve_to("93.184.216.34"))
    asked = []

    def net(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/search":
            assert r.url.params["format"] == "json" and r.headers["authorization"].startswith("Basic ")
            q = r.url.params["q"]
            return httpx.Response(200, json={"results": [
                {"url": f"https://pub.example/{abs(hash(q)) % 1000}", "title": "Report", "content": "snippet"}]})
        if r.url.host == "pub.example":
            return httpx.Response(200, text="<p>The market grows 30% a year.</p>",
                                  headers={"content-type": "text/html"})
        asked.append(json.loads(r.content))
        assert "plugins" not in asked[-1]
        return httpx.Response(200, json={"choices": [{"message": {"content":
            "# GLP-1\n\n## It grows 30% a year\n- 30% a year [1]\nNotes: lead with it.\n"}}]})
    cfg = research.hub_config({"url": "https://models.example.com/v1", "model": "small", "key": "k"},
                              {"AGENTCOLLAB_SEARXNG_URL": "https://search:pw@models.example.com",
                               "AGENTCOLLAB_RESEARCH_MODEL": "nemotron-3-super"})
    assert cfg["model"] == "nemotron-3-super"
    text = research.on_hub(cfg, "GLP-1 market in India", {"audience": "A client", "sources": 10, "slides": 5,
                                                          "out": "Both"}, httpx.MockTransport(net))
    assert "## Sources\n1. Report. https://pub.example/" in text and research.check(text) == []
    assert "The market grows 30% a year." in asked[-1]["messages"][1]["content"]


def test_no_search_no_research_on_the_hub():
    assert research.hub_config({"url": "https://models.example.com/v1", "model": "m"}, {}) is None
    assert research.hub_config({"url": "https://openrouter.ai/api/v1", "model": "m"}, {})["searxng"] == ""
