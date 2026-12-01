from dataclasses import dataclass
from typing import Literal

import dns.asyncresolver
import dns.exception
import dns.resolver

DNSState = Literal["ok", "missing", "nxdomain", "timeout", "error"]


@dataclass(frozen=True)
class DNSResult:
    state: DNSState
    records: tuple[str, ...] = ()


class DNSLookup:
    def __init__(self, timeout: float) -> None:
        self.timeout = timeout
        try:
            self.resolver = dns.asyncresolver.Resolver()
        except (OSError, dns.exception.DNSException):
            self.resolver = None

    async def query(self, host: str, record_type: str) -> DNSResult:
        if self.resolver is None:
            return DNSResult("error")
        try:
            answer = await self.resolver.resolve(host, record_type, lifetime=self.timeout, search=False)
        except dns.resolver.NXDOMAIN:
            return DNSResult("nxdomain")
        except dns.resolver.NoAnswer:
            return DNSResult("missing")
        except (TimeoutError, dns.exception.Timeout):
            return DNSResult("timeout")
        except (OSError, dns.exception.DNSException):
            return DNSResult("error")
        return DNSResult("ok", tuple(record.to_text() for record in answer))
