"""Where the hub may send a request that a person gave the address of (a web-address agent, an A2A Agent Card).

The hub calls those addresses itself, so an address inside the hub's own network would let whoever set it make the
hub call services nobody outside can reach (a database's admin page, a cloud's metadata service), or read one back
as an Agent Card. Such addresses are refused: loopback, private (RFC 1918, fc00::/7), link-local (169.254.0.0/16,
where cloud metadata lives), and the other reserved ranges, whether written as a number or as a name that resolves
to one. The check runs when the address is saved and again before each call, as a name can be pointed elsewhere.

    AGENTCOLLAB_HOOKS_ALLOW_PRIVATE=1   a hub of your own may call this machine and your own network (n8n on
                                        localhost); never on the hosted platform
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

LOCAL_NAMES = ("localhost", ".localhost", ".local", ".internal", ".lan", ".home.arpa")


def _private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return True                 # not an address we can judge: treat it as inside
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return not a.is_global or a.is_multicast


def refused(url: str, allow_private: bool = False) -> str | None:
    """Why the hub will not call this address, or None when it may."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "it is not a web address"
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme not in ("https", "http") or not host:
        return "it is not a web address"
    if allow_private:
        return None if parts.scheme == "https" or _is_local(host) else "it starts with https://"
    if parts.scheme != "https":
        return "it starts with https://"
    if host == "localhost" or host.endswith(LOCAL_NAMES):
        return "it is on this machine or its own network"
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        try:
            addresses = sorted({i[4][0] for i in socket.getaddrinfo(host, parts.port or 443,
                                                                    type=socket.SOCK_STREAM)})
        except (OSError, UnicodeError):
            return None             # not found now: the call itself will fail, and is checked again then
    if any(_private(a) for a in addresses):
        return "it is on this machine or its own network"
    return None


def _is_local(host: str) -> bool:
    return host in ("localhost", "127.0.0.1", "::1")
