"""The address request budgets are keyed on.

``REMOTE_ADDR`` is the only thing a client cannot choose. ``X-Forwarded-For``
is read only when the direct peer is a proxy the operator listed in
``GAMAS_TRUSTED_PROXIES``; the ``Forwarded`` header is never read.
"""

from __future__ import annotations

import ipaddress
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

TrustedProxies = tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]


def parse_trusted_proxies(raw: str) -> TrustedProxies:
    """Parse comma-separated addresses/CIDRs, skipping unsafe or bad entries."""
    networks = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            network = ipaddress.ip_network(part)
        except ValueError:
            logger.warning("ignoring invalid GAMAS_TRUSTED_PROXIES entry %r", part)
            continue
        if network.prefixlen == 0:
            logger.warning("refusing to trust every address (%r)", part)
            continue
        networks.append(network)
    return tuple(networks)


def trusted_proxies_from_env() -> TrustedProxies:
    return parse_trusted_proxies(os.environ.get("GAMAS_TRUSTED_PROXIES", ""))


def _address(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        address = ipaddress.ip_address(raw.strip())
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address):
        if address.scope_id is not None:
            return None
        if address.ipv4_mapped is not None:
            return address.ipv4_mapped
    return address


def is_trusted_proxy_peer(environ: dict[str, Any], trusted: TrustedProxies) -> bool:
    """Return ``True`` only when ``REMOTE_ADDR`` is in ``trusted``."""
    if not trusted:
        return False
    peer_address = _address(str(environ.get("REMOTE_ADDR") or ""))
    return peer_address is not None and any(peer_address in net for net in trusted)


def resolve_client_ip(environ: dict[str, Any], trusted: TrustedProxies) -> str:
    """The rightmost ``X-Forwarded-For`` address that is not a trusted proxy.

    Anything left of it was supplied by the client and is ignored. A missing or
    malformed chain resolves to the peer itself (a shared budget, not a free one).
    """
    peer = str(environ.get("REMOTE_ADDR") or "")
    if not trusted:
        return peer
    peer_address = _address(peer)
    if peer_address is None or not any(peer_address in net for net in trusted):
        return peer
    for hop in reversed(str(environ.get("HTTP_X_FORWARDED_FOR") or "").split(",")):
        address = _address(hop)
        if address is None:
            break
        if not any(address in net for net in trusted):
            return str(address)
    return peer
