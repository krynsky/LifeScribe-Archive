"""Strict outbound endpoint validation and privacy boundary enforcement (loopback, allow-listed LAN, opt-in cloud)."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class ValidatedEndpoint:
    base_url: str
    hostname: str
    scheme: str
    locality: str  # "loopback" | "lan" | "cloud"


def _classify_host(hostname: str) -> str:
    host = hostname.lower().strip("[]")
    if host in ("localhost", "127.0.0.1", "::1"):
        return "loopback"
    if host.endswith(".local") or host.endswith(".lan") or host.endswith(".home"):
        return "lan"
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback:
            return "loopback"
        if ip.is_private or ip.is_link_local:
            return "lan"
        return "cloud"
    except ValueError:
        # Bare single-label hostname (e.g. "ubuntu-gpu") is a local LAN host; dotted public domains are cloud
        if "." not in host:
            return "lan"
        return "cloud"


def validate_endpoint(
    raw_url: str,
    *,
    allow_lan: bool = True,
    allow_cloud: bool = False,
) -> ValidatedEndpoint:
    """Validate an HTTP(S) model/embedding base URL and enforce local/LAN/cloud privacy boundaries."""
    url = (raw_url or "").strip().rstrip("/")
    if not url:
        raise ValueError("Model endpoint base URL is required.")
    parsed = urlparse(url)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Use a valid HTTP(S) base URL without embedded credentials, query strings, or fragments.")

    locality = _classify_host(parsed.hostname)
    if locality == "lan" and not allow_lan:
        raise ValueError(
            "LAN model access is disabled. Enable LAN access in Settings to connect to a local network GPU server."
        )
    if locality == "cloud":
        if not allow_cloud:
            raise ValueError(
                "Cloud / remote AI access is disabled by default. Enable 'Allow Cloud API' explicitly in Settings "
                "before sending archive excerpts to a remote provider."
            )
        if parsed.scheme != "https":
            raise ValueError("Remote cloud providers must use HTTPS to protect your archive excerpts and API key.")

    return ValidatedEndpoint(
        base_url=url,
        hostname=parsed.hostname,
        scheme=parsed.scheme,
        locality=locality,
    )
