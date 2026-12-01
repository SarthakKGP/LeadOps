import ipaddress
import re

import idna
from email_validator import EmailNotValidError, validate_email

FREE_EMAIL_DOMAINS = frozenset({
    "aol.com", "gmail.com", "googlemail.com", "hotmail.com", "icloud.com", "live.com",
    "mail.com", "me.com", "outlook.com", "pm.me", "proton.me", "protonmail.com",
    "yahoo.com", "yandex.com",
})


def normalize_email(value: str) -> str | None:
    try:
        email = validate_email(value, check_deliverability=False)
    except EmailNotValidError:
        return None
    return f"{email.local_part}@{email.ascii_domain}"


def normalize_host(value: str) -> str | None:
    value = value.removesuffix(".")
    if "%" in value:
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        pass
    try:
        host = idna.encode(value, uts46=True, std3_rules=True).decode("ascii")
    except idna.IDNAError:
        return None
    if "." not in host or not re.search(r"[a-z]", host.rsplit(".", 1)[1]):
        return None
    if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", host):
        return None
    return host
