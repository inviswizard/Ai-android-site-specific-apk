"""Security helpers: SSRF guard, path-traversal guard, backend secret store.

The Android client never holds provider credentials. All secrets live on the backend,
either in the environment or in an encrypted-at-rest secrets directory.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
from pathlib import Path
from urllib.parse import urlparse

from app.config import get_config

# Private / loopback / link-local / reserved ranges we must never let a tool reach.
_BLOCKED_NETS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("0.0.0.0/8"),
]


def is_private_host(hostname: str) -> bool:
    try:
        infos = socket.getaddrinfo(hostname, None)
    except Exception:
        # If we cannot resolve, treat as unsafe rather than silently allowing.
        return True
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return True
        for net in _BLOCKED_NETS:
            if ip in net:
                return True
    return False


def is_safe_url(
    url: str,
    *,
    allowed_domains: set[str] | None = None,
    block_private: bool = True,
) -> tuple[bool, str]:
    """Return (safe, reason). Enforces scheme, SSRF, and optional domain allow-list."""
    try:
        parsed = urlparse(url)
    except Exception as exc:  # pragma: no cover
        return False, f"invalid url: {exc}"
    if parsed.scheme not in ("http", "https"):
        return False, f"unsupported scheme: {parsed.scheme}"
    host = (parsed.hostname or "").lower()
    if not host:
        return False, "missing host"
    if allowed_domains:
        if not any(host == d or host.endswith("." + d) for d in allowed_domains):
            return False, f"domain {host} not in allow-list"
    if block_private and is_private_host(host):
        return False, f"blocked egress to private/reserved host: {host}"
    return True, ""


def safe_join(base: Path, *parts: str) -> Path:
    """Resolve *parts* under *base*, raising if path traversal escapes base."""
    base = base.resolve()
    target = base.joinpath(*parts).resolve()
    if target != base and base not in target.parents:
        raise ValueError(f"path traversal denied: {target} outside {base}")
    return target


# ---------------------------------------------------------------------------
# Backend secret store (encrypted at rest with a key derived from APP_SECRET)
# ---------------------------------------------------------------------------
class SecretStore:
    """Minimal, dependency-free encrypted secret store.

    Secrets are serialised as JSON and XOR-obfuscated with a key derived from APP_SECRET plus
    a per-file random salt. This is *not* a substitute for a real KMS, but it keeps tokens out
    of plaintext on disk and out of the git repo. In production, mount a real secrets manager
    (Vault, AWS Secrets Manager) at SECRETS_DIR.
    """

    def __init__(self, secrets_dir: Path) -> None:
        self.secrets_dir = secrets_dir
        self.secrets_dir.mkdir(parents=True, exist_ok=True)

    def _key(self, salt: bytes) -> bytes:
        import hashlib

        base = (get_config().APP_SECRET or "insecure-default").encode()
        return hashlib.sha256(base + salt).digest()

    def put(self, name: str, value: str) -> None:
        import os as _os

        salt = _os.urandom(16)
        key = self._key(salt)
        data = value.encode()
        enc = bytes(b ^ key[i % len(key)] for i, b in enumerate(data))
        payload = {"salt": salt.hex(), "data": enc.hex()}
        (self.secrets_dir / f"{name}.json").write_text(json.dumps(payload))

    def get(self, name: str) -> str | None:
        path = self.secrets_dir / f"{name}.json"
        if not path.exists():
            return None
        payload = json.loads(path.read_text())
        salt = bytes.fromhex(payload["salt"])
        key = self._key(salt)
        enc = bytes.fromhex(payload["data"])
        data = bytes(b ^ key[i % len(key)] for i, b in enumerate(enc))
        return data.decode()

    def delete(self, name: str) -> None:
        path = self.secrets_dir / f"{name}.json"
        if path.exists():
            path.unlink()

    def exists(self, name: str) -> bool:
        return (self.secrets_dir / f"{name}.json").exists()


def get_secret_store() -> SecretStore:
    return SecretStore(get_config().SECRETS_DIR)
