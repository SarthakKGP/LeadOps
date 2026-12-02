import asyncio
import ssl

import httpcore
import pytest

from backend.app.dns_lookup import DNSResult
from backend.app.safe_http import SafeHTTP, SafeHTTPError

IP = "93.184.216.34"
HTTP_OK = b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello"


class FixtureDNS:
    def __init__(self, answers):
        self.answers = {key: list(values) for key, values in answers.items()}
        self.calls = []

    async def query(self, host, kind):
        self.calls.append((host, kind))
        values = self.answers.get((host, kind))
        return DNSResult("ok", values.pop(0)) if values else DNSResult("missing")


class FixtureStream(httpcore.AsyncMockStream):
    def __init__(self, response, peer):
        super().__init__([response])
        self.peer = peer
        self.host = None
        self.writes = []

    def get_extra_info(self, info):
        if info == "server_addr":
            return self.peer
        return super().get_extra_info(info)

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        assert ssl_context.verify_mode == ssl.CERT_REQUIRED
        assert ssl_context.check_hostname
        self.host = server_hostname
        return self

    async def write(self, buffer, timeout=None):
        self.writes.append(buffer)


def install_mock_socket(monkeypatch, response=HTTP_OK, peer=None):
    calls = []

    async def connect(_self, host, port, *args):
        stream = FixtureStream(response, peer if peer is not None else (host, port))
        calls.append((host, port, stream))
        return stream

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect)
    return calls


def fetch(dns, url, *, follow_redirects=True, max_bytes=64, method="GET"):
    async def run():
        return await SafeHTTP(dns).request(
            method, url, timeout=0.5, max_bytes=max_bytes, follow_redirects=follow_redirects,
        )
    return asyncio.run(run())


@pytest.mark.parametrize("url", [
    "file:///windows/system.ini", "https://localhost/", "http://127.0.0.1/",
    "http://169.254.169.254/", "http://[::ffff:10.0.0.1]/", "https://[::1]/",
    "http://100.64.0.1/", "http://192.0.2.1/", "http://224.0.0.1/",
    "https://example.org:444/", "https://example.org@other.org/", "http://2130706433/",
    "http://0177.0.0.1/", "http://127.0.0.1./", "https://example.org/#fragment",
])
def test_unsafe_url_is_blocked_without_dns_or_socket(monkeypatch, url):
    dns = FixtureDNS({})
    connections = install_mock_socket(monkeypatch)
    with pytest.raises(SafeHTTPError) as caught:
        fetch(dns, url)
    assert caught.value.blocked
    assert not dns.calls
    assert not connections


def test_mixed_public_and_private_dns_answers_fail_closed(monkeypatch):
    dns = FixtureDNS({
        ("example.org", "A"): [(IP,)],
        ("example.org", "AAAA"): [("fd00::10",)],
    })
    connections = install_mock_socket(monkeypatch)
    with pytest.raises(SafeHTTPError, match="UNSAFE_ADDRESS"):
        fetch(dns, "https://example.org/")
    assert not connections


def test_numeric_connection_preserves_tls_name_and_host_and_ignores_proxy(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8888")
    dns = FixtureDNS({("example.org", "A"): [(IP,)]})
    connections = install_mock_socket(monkeypatch)
    response = fetch(dns, "https://example.org/path?q=hello")
    address, port, stream = connections[0]
    assert (address, port, stream.host) == (IP, 443, "example.org")
    assert b"GET /path?q=hello HTTP/1.1" in b"".join(stream.writes)
    assert b"Host: example.org" in b"".join(stream.writes)
    assert response.body == b"hello"


def test_unexpected_peer_does_not_receive_http_data(monkeypatch):
    dns = FixtureDNS({("example.org", "A"): [(IP,)]})
    connections = install_mock_socket(monkeypatch, peer=("127.0.0.1", 443))
    with pytest.raises(SafeHTTPError, match="UNEXPECTED_PEER"):
        fetch(dns, "https://example.org/")
    assert connections[0][2].writes == []


def test_redirect_revalidates_dns_and_blocks_changed_answer(monkeypatch):
    dns = FixtureDNS({("example.org", "A"): [(IP,), ("127.0.0.1",)]})
    connections = install_mock_socket(
        monkeypatch, b"HTTP/1.1 302 Found\r\nLocation: /other\r\nContent-Length: 0\r\n\r\n"
    )
    with pytest.raises(SafeHTTPError, match="UNSAFE_ADDRESS") as caught:
        fetch(dns, "https://example.org/")
    assert caught.value.hops == (("example.org", 302),)
    assert dns.calls.count(("example.org", "A")) == 2
    assert len(connections) == 1


def test_post_does_not_follow_redirects(monkeypatch):
    dns = FixtureDNS({("example.org", "A"): [(IP,)]})
    connections = install_mock_socket(
        monkeypatch, b"HTTP/1.1 302 Found\r\nLocation: https://other.org/\r\nContent-Length: 0\r\n\r\n"
    )
    assert fetch(dns, "https://example.org/", method="POST", follow_redirects=False).status == 302
    assert len(connections) == 1


def test_post_sends_idempotency_header_and_stops_after_response_headers(monkeypatch):
    dns = FixtureDNS({("example.org", "A"): [(IP,)]})
    connections = install_mock_socket(
        monkeypatch, b"HTTP/1.1 200 OK\r\nContent-Length: 50000\r\n\r\n"
    )
    response = asyncio.run(SafeHTTP(dns).request(
        "POST", "https://example.org/webhook?example=1", timeout=0.5, max_bytes=0,
        content=b'{"status":"APPROVED"}', idempotency_key="stable-event-id", read_body=False,
    ))
    wire = b"".join(connections[0][2].writes)
    assert b"POST /webhook?example=1 HTTP/1.1" in wire
    assert b"idempotency-key: stable-event-id" in wire.lower()
    assert b'{"status":"APPROVED"}' in wire
    assert response.status == 200 and response.body == b""


def test_response_body_limit_keeps_actual_status(monkeypatch):
    dns = FixtureDNS({("example.org", "A"): [(IP,)]})
    install_mock_socket(monkeypatch)
    response = fetch(dns, "https://example.org/", max_bytes=4)
    assert (response.status, response.body, response.body_error) == (200, b"", "BODY_TOO_LARGE")


def test_compressed_body_is_not_decoded(monkeypatch):
    dns = FixtureDNS({("example.org", "A"): [(IP,)]})
    install_mock_socket(monkeypatch, b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: 3\r\n\r\nabc")
    response = fetch(dns, "https://example.org/")
    assert (response.status, response.body, response.body_error) == (200, b"", "UNSUPPORTED_ENCODING")


def test_deadline_includes_body_read_and_keeps_http_status(monkeypatch):
    class SlowStream(FixtureStream):
        async def read(self, max_bytes, timeout=None):
            if self._buffer:
                return await super().read(max_bytes, timeout)
            await asyncio.sleep(1)
            pytest.fail("The website deadline did not cancel the stalled response")

    async def connect(_self, host, port, *args):
        return SlowStream(b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\n", (host, port))

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect)
    dns = FixtureDNS({("example.org", "A"): [(IP,)]})
    with pytest.raises(SafeHTTPError, match="TIMEOUT") as caught:
        fetch(dns, "https://example.org/")
    assert caught.value.status == 200
