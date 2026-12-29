"""SSRF guard, allow-list, path traversal, and the at-rest secret store."""
from __future__ import annotations

import socket
from pathlib import Path

import pytest

from app.security import SecretStore, is_private_host, is_safe_url, safe_join


def _fake_getaddrinfo(ip: str):
    def _impl(host, *a, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0))]

    return _impl


def test_rejects_non_http_schemes():
    ok, reason = is_safe_url("file:///etc/passwd")
    assert not ok and "scheme" in reason
    ok, _ = is_safe_url("ftp://example.com/x")
    assert not ok


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "192.168.1.5", "172.16.0.9", "169.254.1.1"])
def test_blocks_private_and_loopback_ips(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo(ip))
    assert is_private_host("whatever.internal") is True
    ok, _ = is_safe_url("http://whatever.internal/x")
    assert not ok


def test_allows_public_ip(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo("93.184.215.14"))
    ok, reason = is_safe_url("https://example.com/")
    assert ok, reason


def test_unresolvable_host_is_blocked(monkeypatch):
    def boom(*a, **kw):
        raise socket.gaierror("nope")

    monkeypatch.setattr(socket, "getaddrinfo", boom)
    ok, _ = is_safe_url("https://does-not-exist.invalid/")
    assert not ok


def test_domain_allowlist(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo("93.184.215.14"))
    ok, _ = is_safe_url("https://docs.example.com/x", allowed_domains={"example.com"})
    assert ok
    ok, _ = is_safe_url("https://other.com/x", allowed_domains={"example.com"})
    assert not ok


def test_safe_join_blocks_traversal(tmp_path: Path):
    base = tmp_path / "ws"
    base.mkdir()
    assert safe_join(base, "a.txt").parent == base.resolve()
    with pytest.raises(ValueError):
        safe_join(base, "../escape.txt")
    with pytest.raises(ValueError):
        safe_join(base, "/etc/passwd")


def test_secret_store_roundtrip_and_no_plaintext(tmp_path: Path):
    store = SecretStore(tmp_path / "secrets")
    store.put("github_pat_default", "ghp_super_secret_value")
    raw = (tmp_path / "secrets" / "github_pat_default.json").read_text()
    assert "ghp_super_secret_value" not in raw
    assert store.get("github_pat_default") == "ghp_super_secret_value"
    assert store.exists("github_pat_default")
    store.delete("github_pat_default")
    assert store.get("github_pat_default") is None
