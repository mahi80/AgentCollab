"""Web search without a paid service: SearXNG (open source, self-hosted) for the results, and the pages read here.

SearXNG asks several search engines at once and answers in JSON (its settings must allow `json` among `formats`).
The pages it finds are then read by the hub, which is a server reaching out on someone's behalf, so it refuses
what is not a public web page: an address that is not http(s) on its usual ports, a name that resolves to a
private, loopback, link-local or otherwise non-public address (the platform's own network, a cloud's metadata
service), redirects that lead there, and pages that are too big.
"""
from __future__ import annotations

import html
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit

import httpx

MAX_PAGE = 2 * 1024 * 1024
UA = "Mozilla/5.0 (compatible; AgentCollab-research/1.0)"


class Refused(ValueError):
    pass


def public(url: str, resolve=None) -> str:
    """The url when it is a public web page; Refused otherwise."""
    resolve = resolve or socket.getaddrinfo
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Refused("only http and https pages")
    if parts.port not in (None, 80, 443):
        raise Refused("only the usual web ports")
    if parts.username or parts.password:
        raise Refused("no credentials in the address")
    try:
        found = {a[4][0] for a in resolve(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)}
    except (OSError, UnicodeError) as e:
        raise Refused(f"{parts.hostname} does not resolve") from e
    for a in found:
        ip = ipaddress.ip_address(a.split("%", 1)[0])
        if not ip.is_global or ip.is_multicast:
            raise Refused(f"{parts.hostname} is not a public address")
    return url


def text_of(page: str) -> str:
    """A page's readable text: no scripts, styles or tags, the spaces folded."""
    page = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header|form)\b.*?</\1>", " ", page)
    page = re.sub(r"(?s)<!--.*?-->", " ", page)
    page = re.sub(r"(?i)<(br|p|div|li|h[1-6]|tr)\b[^>]*>", "\n", page)
    page = html.unescape(re.sub(r"<[^>]+>", " ", page))
    return "\n".join(" ".join(line.split()) for line in page.splitlines() if line.strip())


def read(url: str, client: httpx.Client, resolve=None, limit: int = 6000) -> str:
    """A public page's text (the first `limit` characters), following at most three redirects, each checked."""
    for _ in range(4):
        public(url, resolve)
        with client.stream("GET", url, headers={"User-Agent": UA, "Accept": "text/html,text/plain"},
                           follow_redirects=False) as r:
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                continue
            if r.status_code >= 400:
                raise Refused(f"the page answered {r.status_code}")
            kind = r.headers.get("content-type", "")
            if kind and not kind.startswith(("text/html", "text/plain", "application/xhtml")):
                raise Refused("not a web page")
            body = b""
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) > MAX_PAGE:
                    break
            return text_of(body.decode(r.encoding or "utf-8", "replace"))[:limit]
    raise Refused("too many redirects")


def search(base: str, query: str, client: httpx.Client, n: int = 10) -> list[dict]:
    """SearXNG's results for a query: [{url, title, content}], at most n, each url once."""
    r = client.get(base.rstrip("/") + "/search", params={"q": query, "format": "json", "language": "en"},
                   headers={"User-Agent": UA})
    r.raise_for_status()
    out, seen = [], set()
    for x in r.json().get("results") or []:
        url = str(x.get("url") or "")
        if url.startswith(("https://", "http://")) and url not in seen:
            seen.add(url)
            out.append({"url": url, "title": " ".join(str(x.get("title") or url).split())[:200],
                        "content": " ".join(str(x.get("content") or "").split())[:600]})
        if len(out) >= n:
            break
    return out
