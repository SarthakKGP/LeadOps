import asyncio
import ipaddress
from contextlib import nullcontext
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpcore
import httpx

from .contact import normalize_host
from .dns_lookup import DNSLookup

PORTS = {"http": 80, "https": 443}
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
TRANSITION_NETWORKS = tuple(ipaddress.ip_network(value) for value in (
    "64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16",
))
LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".test", ".invalid", ".onion")

Hop = tuple[str, int]


class SafeHTTPError(Exception):
    def __init__(self, code: str, *, blocked: bool = False, status: int | None = None,
                 hops: tuple[Hop, ...] = ()) -> None:
        super().__init__(code)
        self.code = code
        self.blocked = blocked
        self.status = status
        self.hops = hops


@dataclass(frozen=True)
class SafeResponse:
    status: int
    content_type: str
    body: bytes
    body_error: str | None = None
    hops: tuple[Hop, ...] = ()


def public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if address.scope_id is not None or any(address in prefix for prefix in TRANSITION_NETWORKS):
            return False
        if address.ipv4_mapped:
            address = address.ipv4_mapped
    return address.is_global and not address.is_multicast and not address.is_reserved


def vetted_url(value: str) -> tuple[httpx.URL, str, int]:
    if len(value) > 2048 or any(char.isspace() or ord(char) < 32 for char in value) or "\\" in value:
        raise SafeHTTPError("UNSAFE_URL", blocked=True)
    try:
        parts = urlsplit(value)
        raw_host = parts.hostname
        host = normalize_host(raw_host) if raw_host else None
        port = parts.port
        default_port = PORTS.get(parts.scheme)
        if (
            not host or host.endswith(LOCAL_SUFFIXES) or default_port is None
            or (port is not None and port != default_port)
            or "@" in parts.netloc or "#" in value
        ):
            raise SafeHTTPError("UNSAFE_URL", blocked=True)
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and (host != raw_host or not public_ip(host)):
            raise SafeHTTPError("UNSAFE_ADDRESS", blocked=True)
        netloc = f"[{host}]" if ":" in host else host
        url = httpx.URL(urlunsplit((parts.scheme, netloc, parts.path, parts.query, "")))
        return url, host, default_port
    except (ValueError, httpx.InvalidURL):
        raise SafeHTTPError("UNSAFE_URL", blocked=True) from None


class PinnedBackend(httpcore.AnyIOBackend):
    """Use only reviewed numeric addresses. HTTPCore keeps the URL host for Host and TLS."""

    def __init__(self, host: str, port: int, addresses: tuple[str, ...]) -> None:
        self.host = host
        self.port = port
        self.addresses = addresses

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        if host != self.host or port != self.port:
            raise SafeHTTPError("UNEXPECTED_TARGET", blocked=True)
        for address in self.addresses:
            try:
                stream = await super().connect_tcp(address, port, timeout, local_address, socket_options)
            except httpcore.ConnectError:
                continue
            peer = stream.get_extra_info("server_addr")
            if not peer or ipaddress.ip_address(peer[0]) != ipaddress.ip_address(address) or peer[1] != port:
                await stream.aclose()
                raise SafeHTTPError("UNEXPECTED_PEER", blocked=True)
            return stream
        raise httpcore.ConnectError("No vetted address was reachable")


class SafeHTTP:
    def __init__(self, lookup: DNSLookup, gate: asyncio.Semaphore | None = None) -> None:
        self.lookup = lookup
        self.tls = httpcore.default_ssl_context()
        self.gate = gate

    async def _addresses(self, host: str) -> tuple[str, ...]:
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None:
            return (str(address),)
        a, aaaa = await asyncio.gather(self.lookup.query(host, "A"), self.lookup.query(host, "AAAA"))
        addresses = tuple(dict.fromkeys((*a.records, *aaaa.records)))
        if any(not public_ip(value) for value in addresses):
            raise SafeHTTPError("UNSAFE_ADDRESS", blocked=True)
        if "timeout" in {a.state, aaaa.state}:
            raise SafeHTTPError("DNS_TIMEOUT")
        if "error" in {a.state, aaaa.state}:
            raise SafeHTTPError("DNS_ERROR")
        if not addresses or "nxdomain" in {a.state, aaaa.state}:
            raise SafeHTTPError("DNS_NO_ADDRESS")
        return addresses

    async def request(self, method: str, url: str, *, timeout: float, max_bytes: int,
                      follow_redirects: bool = False, content: bytes | None = None,
                      idempotency_key: str | None = None, read_body: bool = True) -> SafeResponse:
        if method not in {"GET", "POST"} or (follow_redirects and method != "GET"):
            raise ValueError("Unsupported outbound request method or redirect policy")
        headers = [(b"accept-encoding", b"identity"), (b"user-agent", b"LeadOps/0.1")]
        if content is not None:
            headers.append((b"content-type", b"application/json"))
        if idempotency_key is not None:
            headers.append((b"idempotency-key", idempotency_key.encode("ascii")))
        status: int | None = None
        hops: list[Hop] = []
        try:
            async with asyncio.timeout(timeout):
                for redirect_count in range(3):
                    vetted, host, port = vetted_url(url)
                    addresses = await self._addresses(host)
                    target = httpcore.URL(
                        scheme=vetted.raw_scheme, host=vetted.raw_host, target=vetted.raw_path,
                    )
                    async with (self.gate if self.gate is not None else nullcontext()), httpcore.AsyncConnectionPool(
                        ssl_context=self.tls, network_backend=PinnedBackend(host, port, addresses),
                        max_connections=1, max_keepalive_connections=0,
                    ) as pool:
                        async with pool.stream(method, target, headers=headers, content=content) as response:
                            response_headers = {name.lower(): value for name, value in response.headers}
                            hops.append((host, response.status))
                            location = response_headers.get(b"location")
                            if follow_redirects and response.status in REDIRECT_STATUSES and location:
                                if redirect_count == 2:
                                    raise SafeHTTPError("REDIRECT_LIMIT", blocked=True)
                                redirect = location.decode("latin-1")
                                if not redirect or any(char.isspace() or ord(char) < 32 for char in redirect):
                                    raise SafeHTTPError("UNSAFE_REDIRECT", blocked=True)
                                try:
                                    url = urljoin(str(vetted), redirect)
                                except ValueError:
                                    raise SafeHTTPError("UNSAFE_REDIRECT", blocked=True) from None
                                continue
                            status = response.status
                            if not read_body:
                                return SafeResponse(status, "", b"", hops=tuple(hops))
                            encoding = response_headers.get(b"content-encoding", b"identity").lower()
                            content_type = response_headers.get(b"content-type", b"").decode("latin-1")
                            if encoding not in (b"", b"identity"):
                                return SafeResponse(status, content_type, b"", "UNSUPPORTED_ENCODING", tuple(hops))
                            body = bytearray()
                            async for chunk in response.aiter_stream():
                                if len(body) + len(chunk) > max_bytes:
                                    return SafeResponse(status, content_type, b"", "BODY_TOO_LARGE", tuple(hops))
                                body.extend(chunk)
                            return SafeResponse(status, content_type, bytes(body), hops=tuple(hops))
        except SafeHTTPError as error:
            raise SafeHTTPError(error.code, blocked=error.blocked, status=status, hops=tuple(hops)) from None
        except (TimeoutError, httpcore.TimeoutException):
            raise SafeHTTPError("TIMEOUT", status=status, hops=tuple(hops)) from None
        except httpcore.ConnectError:
            raise SafeHTTPError("CONNECT_FAILED", status=status, hops=tuple(hops)) from None
        except (OSError, httpcore.NetworkError, httpcore.ProtocolError):
            raise SafeHTTPError("CONNECTION_ERROR", status=status, hops=tuple(hops)) from None
        raise SafeHTTPError("REDIRECT_LIMIT", blocked=True, hops=tuple(hops))

    async def validate_destination(self, raw_url: str, timeout: float) -> httpx.URL:
        url, host, _ = vetted_url(raw_url)
        try:
            async with asyncio.timeout(timeout):
                await self._addresses(host)
        except TimeoutError:
            raise SafeHTTPError("DNS_TIMEOUT") from None
        return url
