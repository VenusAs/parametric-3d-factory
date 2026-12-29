"""Destination checks shared by the short probe and every personal gateway request."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import httpx

INVALID_URL = "请填写有效的 HTTP(S) 网关 Base URL，不要包含密钥、查询参数、空格或片段。"
BLOCKED_URL = "网关地址不可用。请使用公网域名、本机回环地址或 host.docker.internal。"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
DOCKER_HOST = "host.docker.internal"
LABEL = re.compile(r"[A-Za-z0-9](?:[a-zA-Z0-9-]{0,61}[A-Za-z0-9])?")
PRIVATE_V4 = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


class GatewayError(ValueError):
    """Only constant, display-safe diagnostics may leave the address validator."""


def check_ip(raw: str, *, docker: bool = False) -> None:
    address = ipaddress.ip_address(raw)
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped or address.sixtofour or address.teredo or address.is_site_local:
            raise GatewayError(BLOCKED_URL)
    elif docker and any(address in network for network in PRIVATE_V4):
        return
    if (
        not address.is_global
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
        or str(address) == "168.63.129.16"
    ):
        raise GatewayError(BLOCKED_URL)


def validate_gateway(value: str) -> str:
    # Use a single canonical spelling. Forbid userinfo, escaped delimiters,
    # URL parameters, controls, IPv6 zones and non-standard integer IP forms.
    if (
        len(value) > 512
        or not re.fullmatch(r"[!-~]+", value)
        or any(ch in value for ch in "@%?#\\")
        or re.search(r"(?:^|[./])sk-", value, re.IGNORECASE)
    ):
        raise GatewayError(INVALID_URL)
    try:
        url = urlsplit(value)
        host = url.hostname
        port = url.port
    except ValueError:
        raise GatewayError(INVALID_URL) from None
    if (
        url.scheme not in {"http", "https"}
        or not host
        or len(host) > 253
        or port == 0
        or url.netloc.endswith(":")
        or not re.fullmatch(r"(?:/[a-zA-Z0-9_.~-]+)*/?", url.path)
        or any(item in {".", ".."} for item in url.path.split("/"))
    ):
        raise GatewayError(INVALID_URL)
    authority = f"[{host}]" if ":" in host else host
    if port:
        authority += f":{port}"
    if authority != url.netloc.lower():
        raise GatewayError(INVALID_URL)
    if host not in LOCAL_HOSTS and host != DOCKER_HOST:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            labels = host.split(".")
            if (
                len(labels) < 2
                or not all(LABEL.fullmatch(item) for item in labels)
                or re.fullmatch(r"(?:0x[a-f0-9]+|[0-9]+)", labels[-1])
                or host.endswith((".internal", ".localhost", ".local"))
                or host in {"metadata.google", "metadata.azure.com"}
            ):
                raise GatewayError(BLOCKED_URL) from None
        else:
            check_ip(host)
    return f"{url.scheme}://{authority}{url.path.rstrip('/')}"


async def destination(host: str, port: int) -> str:
    if host in LOCAL_HOSTS:
        return "::1" if host == "::1" else "127.0.0.1"
    try:
        ipaddress.ip_address(host)
    except ValueError:
        entries = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = [entry[4][0] for entry in entries]
        if not addresses:
            raise GatewayError(BLOCKED_URL) from None
        # Fail closed on mixed public/private answers. Never ask DNS a second
        # time between address validation and establishing the connection.
        for address in addresses:
            check_ip(address, docker=host == DOCKER_HOST)
        return next((ip for ip in addresses if ":" not in ip), addresses[0])
    check_ip(host)
    return host


class GatewayTransport(httpx.AsyncHTTPTransport):
    """One client per custom gateway call. Preserve the original Host and TLS server name."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        try:
            # The 512-character bound applies to the user-provided prefix,
            # excluding the fixed API path appended by request_args.
            validate_gateway(str(url).removesuffix("/chat/completions"))
            address = await destination(url.host, url.port or (443 if url.scheme == "https" else 80))
        except (ValueError, OSError) as exc:
            raise httpx.ConnectError("无法访问此网关地址。", request=request) from exc
        request.extensions["sni_hostname"] = url.host
        request.url = url.copy_with(host=address)
        return await super().handle_async_request(request)
