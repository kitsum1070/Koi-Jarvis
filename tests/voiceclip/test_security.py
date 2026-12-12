"""Token, private CA with name constraints, TLS and folder permissions."""

from __future__ import annotations

import json
import ssl
import subprocess
import threading
import urllib.error
import urllib.request

import pytest

from openjarvis.voiceclip import security
from openjarvis.voiceclip.config import DataPaths
from openjarvis.voiceclip.server import make_server, server_context
from tests.voiceclip.helpers import TOKEN


@pytest.fixture
def paths(tmp_path) -> DataPaths:
    return DataPaths(tmp_path / "voiceclip")


def test_token_is_created_once_and_kept(paths):
    first = security.load_token(paths)
    assert len(first) >= 32 and paths.token.read_text(encoding="utf-8").strip() == first
    assert security.load_token(paths) == first


def test_new_token_replaces_the_old_one(paths):
    first = security.load_token(paths)
    second = security.load_token(paths, new=True)
    assert second != first
    assert paths.token.read_text(encoding="utf-8").strip() == second


@pytest.mark.parametrize(
    "given, expected, ok",
    [
        ("abc", "abc", True),
        ("abd", "abc", False),
        ("", "abc", False),
        (None, "abc", False),
        ("", "", False),
        ("tëst", "abc", False),
    ],
)
def test_token_matches(given, expected, ok):
    assert security.token_matches(given, expected) is ok


def test_restrict_folder_calls_icacls_for_this_account(tmp_path, monkeypatch):
    calls = []

    class Done:
        returncode = 0

    monkeypatch.setattr(security.sys, "platform", "win32")
    monkeypatch.setenv("USERNAME", "kim")
    monkeypatch.setenv("USERDOMAIN", "PC")
    monkeypatch.setattr(
        security.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or Done()
    )
    assert security.restrict_folder(tmp_path)
    cmd = calls[0]
    assert cmd[:3] == ["icacls", str(tmp_path), "/inheritance:r"]
    assert "PC\\kim:(OI)(CI)F" in cmd
    assert "*S-1-5-32-544:(OI)(CI)F" in cmd and "*S-1-5-18:(OI)(CI)F" in cmd


def test_data_folder_is_locked_only_when_first_created(paths, monkeypatch):
    locked = []
    monkeypatch.setattr(security, "restrict_folder", lambda p: locked.append(p) or True)
    security.prepare_data_dir(paths)
    security.prepare_data_dir(paths)
    assert locked == [paths.root]


OPENSSL = security.find_openssl()
needs_openssl = pytest.mark.skipif(OPENSSL is None, reason="openssl not found")


def _openssl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([OPENSSL, *args], capture_output=True, text=True)


@pytest.fixture(scope="module")
def certs(tmp_path_factory) -> DataPaths:
    p = DataPaths(tmp_path_factory.mktemp("certs") / "voiceclip")
    security.ensure_cert(p, ["127.0.0.1", "192.168.1.23"])
    return p


@needs_openssl
def test_ca_carries_name_constraints(certs):
    text = _openssl("x509", "-in", str(certs.ca_crt), "-noout", "-text").stdout
    assert "Name Constraints: critical" in text
    assert "DNS:voice-clip" in text and "IP:192.168.0.0/255.255.0.0" in text
    assert "CA:TRUE" in text
    assert security.CA_NAME in text


@needs_openssl
def test_server_certificate_lists_the_addresses(certs):
    text = _openssl("x509", "-in", str(certs.cert), "-noout", "-text").stdout
    assert "IP Address:192.168.1.23" in text and "DNS:voice-clip" in text
    assert "CA:FALSE" in text
    verify = _openssl("verify", "-CAfile", str(certs.ca_crt), str(certs.cert))
    assert verify.returncode == 0, verify.stdout + verify.stderr


@needs_openssl
def test_ca_cannot_sign_for_a_public_website(certs, tmp_path):
    """Even a stolen ca.key cannot forge www.google.com for the phone's browser."""
    key, csr, leaf, ext = (tmp_path / n for n in ("k.pem", "r.csr", "l.pem", "e.ext"))
    ext.write_text("subjectAltName=DNS:www.google.com\n", encoding="utf-8")
    assert _openssl(
        "req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key),
        "-out", str(csr), "-subj", "/CN=www.google.com",
    ).returncode == 0  # fmt: skip
    assert _openssl(
        "x509", "-req", "-in", str(csr), "-CA", str(certs.ca_crt),
        "-CAkey", str(certs.ca_key), "-CAcreateserial", "-out", str(leaf),
        "-days", "1", "-extfile", str(ext),
    ).returncode == 0  # fmt: skip
    verify = _openssl("verify", "-CAfile", str(certs.ca_crt), str(leaf))
    assert verify.returncode != 0
    assert "permitted subtree violation" in (verify.stdout + verify.stderr)


@needs_openssl
def test_certificate_is_reissued_only_when_addresses_change(tmp_path):
    p = DataPaths(tmp_path / "voiceclip")
    assert security.ensure_cert(p, ["127.0.0.1"])
    ca_before = p.ca_crt.read_bytes()
    assert not security.ensure_cert(p, ["127.0.0.1"])
    assert security.ensure_cert(p, ["127.0.0.1", "10.0.0.7"])
    assert p.ca_crt.read_bytes() == ca_before  # same CA, phone keeps trusting it
    assert "IP:10.0.0.7" in p.sans.read_text(encoding="utf-8")
    assert not (p.root / "server.csr").exists() and not (p.root / "server.ext").exists()


@needs_openssl
def test_https_round_trip_with_the_private_ca(certs, app):
    srv = make_server(app, "127.0.0.1", 0, ssl_context=server_context(certs))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        client = ssl.create_default_context(cafile=str(certs.ca_crt))
        url = f"https://127.0.0.1:{srv.server_address[1]}/config"
        req = urllib.request.Request(url, headers={"X-Token": TOKEN})
        with urllib.request.urlopen(req, context=client, timeout=5) as r:
            assert json.loads(r.read())["model"] == "fake"
        # a client that does not trust the CA is refused
        with pytest.raises(urllib.error.URLError):
            urllib.request.urlopen(url, context=ssl.create_default_context(), timeout=5)
    finally:
        srv.shutdown()
        srv.server_close()


@needs_openssl
def test_silent_tls_client_does_not_block_others(certs, app, monkeypatch):
    """The handshake runs in the request thread, so one idle socket cannot stall
    the accept loop."""
    import socket

    srv = make_server(app, "127.0.0.1", 0, ssl_context=server_context(certs))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    idle = socket.create_connection(("127.0.0.1", port))  # never says hello
    try:
        client = ssl.create_default_context(cafile=str(certs.ca_crt))
        req = urllib.request.Request(
            f"https://127.0.0.1:{port}/config", headers={"X-Token": TOKEN}
        )
        with urllib.request.urlopen(req, context=client, timeout=5) as r:
            assert r.status == 200
    finally:
        idle.close()
        srv.shutdown()
        srv.server_close()


def _fake_adapters(monkeypatch, adapters, *, internet, down=()):
    import socket
    from types import SimpleNamespace

    import psutil

    addrs = {
        name: [SimpleNamespace(family=socket.AF_INET, address=ip)]
        for name, ip in adapters.items()
    }
    stats = {name: SimpleNamespace(isup=name not in down) for name in adapters}
    monkeypatch.setattr(psutil, "net_if_addrs", lambda: addrs)
    monkeypatch.setattr(psutil, "net_if_stats", lambda: stats)
    monkeypatch.setattr(security, "lan_ip", lambda: internet)


def test_phone_address_is_the_internet_adapter(monkeypatch):
    _fake_adapters(
        monkeypatch,
        {"WiFi": "10.130.54.5", "Ethernet 2": "192.168.56.1"},
        internet="10.130.54.5",
    )
    assert security.phone_address() == "10.130.54.5"


def test_phone_address_skips_vpn_and_virtual_adapters(monkeypatch):
    _fake_adapters(
        monkeypatch,
        {
            "OpenVPN Data Channel Offload for Surfshark": "10.14.0.2",
            "vEthernet (WSL)": "172.24.80.1",
            "Ethernet 2": "192.168.56.1",
            "WiFi": "192.168.1.20",
        },
        internet="10.14.0.2",
    )
    assert security.phone_address() == "192.168.1.20"


def test_phone_address_none_without_a_private_network(monkeypatch):
    _fake_adapters(
        monkeypatch,
        {"WiFi": "192.168.1.20", "Mobile": "100.72.1.9", "Bluetooth": "169.254.3.4"},
        internet="100.72.1.9",
        down=("WiFi",),
    )
    assert security.phone_address() is None
