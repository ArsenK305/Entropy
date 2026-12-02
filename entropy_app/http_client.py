"""Small standard-library HTTP transport helpers."""

from __future__ import annotations

import ipaddress
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class _RejectRedirects(HTTPRedirectHandler):
    """Prevent credentials and request bodies from crossing redirect targets."""

    def redirect_request(
        self, req: Request, fp, code: int, msg: str, headers, newurl: str
    ) -> None:
        raise HTTPError(
            req.full_url,
            code,
            "Automatic HTTP redirects are disabled for service requests.",
            headers,
            fp,
        )


def open_without_redirects(request: Request, *, timeout: float) -> Any:
    """Open an API request without following redirects to any location."""
    opener = build_opener(_RejectRedirects())
    return opener.open(request, timeout=timeout)


def open_loopback_without_redirects(request: Request, *, timeout: float) -> Any:
    """Open a local HTTP request directly, bypassing environment proxies."""
    try:
        parsed = urlsplit(request.full_url)
        hostname = parsed.hostname
        port = parsed.port
    except (AttributeError, ValueError):
        raise ValueError("A loopback HTTP URL is required.") from None

    is_loopback = hostname is not None and hostname.casefold() == "localhost"
    if not is_loopback and hostname is not None:
        try:
            is_loopback = ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            is_loopback = False
    if (
        parsed.scheme.casefold() != "http"
        or not is_loopback
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or port == 0
    ):
        raise ValueError("A loopback HTTP URL is required.")

    opener = build_opener(ProxyHandler({}), _RejectRedirects())
    return opener.open(request, timeout=timeout)


def is_allowed_service_url(value: str) -> bool:
    """Require HTTPS remotely while allowing plain HTTP on the local machine."""
    if not isinstance(value, str) or not value.strip():
        return False
    candidate = value.strip()
    if any(ord(character) < 32 or character.isspace() for character in candidate):
        return False
    try:
        parsed = urlsplit(candidate)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return False
    if (
        not hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or port == 0
    ):
        return False
    if parsed.scheme.lower() == "https":
        return True
    if parsed.scheme.lower() != "http":
        return False
    if hostname.casefold() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False
