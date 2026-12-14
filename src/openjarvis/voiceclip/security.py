"""Access token, private CA, server certificate and folder permissions.

Anyone on the same network could otherwise type into the PC, so every request
except the page, its icons and the CA certificate needs the token. The phone
talks HTTPS to a server certificate signed by a private CA that is installed
once on the phone. The CA carries X.509 name constraints, so even a leaked
``ca.key`` can only sign certificates for ``voice-clip``, ``localhost`` and
private addresses, never for a public website.
"""

from __future__ import annotations

import hmac
import ipaddress
import os
import secrets
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from openjarvis.voiceclip.config import DataPaths

CA_NAME = "Voice Clip CA (Jarvis)"
NAME_CONSTRAINTS = (
    "nameConstraints=critical,permitted;DNS:voice-clip,permitted;DNS:localhost,"
    "permitted;IP:10.0.0.0/255.0.0.0,permitted;IP:172.16.0.0/255.240.0.0,"
    "permitted;IP:192.168.0.0/255.255.0.0,permitted;IP:127.0.0.0/255.0.0.0"
)


# ---- access token ----


def load_token(paths: DataPaths, *, new: bool = False) -> str:
    """Read token.txt, creating a fresh 192-bit token when missing or ``new``."""
    token = ""
    if not new:
        try:
            token = paths.token.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
    if not token:
        token = secrets.token_urlsafe(24)
        paths.root.mkdir(parents=True, exist_ok=True)
        paths.token.write_text(token + "\n", encoding="utf-8")
        print(f"Created a new access token in {paths.token}")
    return token


def token_matches(given: str | None, expected: str) -> bool:
    """Constant-time comparison; an empty token never matches."""
    if not given or not expected:
        return False
    try:
        return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))
    except UnicodeEncodeError:
        return False


# ---- folder permissions ----


def restrict_folder(folder: Path) -> bool:
    """Limit ``folder`` to the current user, Administrators and SYSTEM.

    Windows inherits "Authenticated Users: Modify" on many folders, which lets
    every other account on the laptop read the token, the CA key and the
    recordings. Returns True when icacls succeeded. Administrators can still
    read everything; that cannot be prevented by permissions.
    """
    if sys.platform != "win32":
        try:
            os.chmod(folder, 0o700)
            return True
        except OSError:
            return False
    user = os.environ.get("USERNAME", "")
    domain = os.environ.get("USERDOMAIN", "")
    if not user:
        return False
    account = f"{domain}\\{user}" if domain else user
    cmd = [
        "icacls",
        str(folder),
        "/inheritance:r",
        "/grant:r",
        f"{account}:(OI)(CI)F",
        "*S-1-5-32-544:(OI)(CI)F",  # BUILTIN\Administrators
        "*S-1-5-18:(OI)(CI)F",  # NT AUTHORITY\SYSTEM
        "/T",
        "/Q",
    ]
    try:
        return subprocess.run(cmd, capture_output=True).returncode == 0
    except OSError:
        return False


def prepare_data_dir(paths: DataPaths) -> None:
    """Create the data folder; lock it down the first time it is created."""
    fresh = not paths.root.exists()
    paths.root.mkdir(parents=True, exist_ok=True)
    if fresh:
        if restrict_folder(paths.root):
            print(f"Limited access to {paths.root} to this account and administrators")
        else:
            print(f"Could not limit access to {paths.root}; see the Voice Clip guide")


# ---- addresses ----


def lan_ip() -> str:
    """The address Windows would use for the internet. No packet is sent."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def local_ips() -> list[str]:
    ips = {lan_ip(), "127.0.0.1"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ips)


# The ranges the CA may sign for (see NAME_CONSTRAINTS).
_PRIVATE_NETWORKS = tuple(
    ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)
# VirtualBox's host-only network: a virtual adapter no phone is ever on.
_VIRTUAL_NETWORKS = (ipaddress.ip_network("192.168.56.0/24"),)
# Adapter names that are never the network the phone is on: VPN tunnels,
# virtual machine and WSL switches, Bluetooth and the loopback.
_VIRTUAL_ADAPTER_HINTS = (
    "bluetooth",
    "docker",
    "hyper-v",
    "loopback",
    "nordlynx",
    "openvpn",
    "surfshark",
    "tailscale",
    "vethernet",
    "virtualbox",
    "vmware",
    "vpn",
    "wireguard",
    "wsl",
    "zerotier",
)


def _phone_reachable(ip: str) -> bool:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(address in n for n in _PRIVATE_NETWORKS) and not any(
        address in n for n in _VIRTUAL_NETWORKS
    )


def phone_candidates() -> list[str]:
    """Private IPv4 addresses of the adapters that are up, minus VPN and virtual."""
    try:
        import psutil
    except ImportError:
        return [ip for ip in local_ips() if _phone_reachable(ip)]
    stats = psutil.net_if_stats()
    found: list[str] = []
    for name, addrs in psutil.net_if_addrs().items():
        stat = stats.get(name)
        if stat is not None and not stat.isup:
            continue
        lowered = name.lower()
        if any(hint in lowered for hint in _VIRTUAL_ADAPTER_HINTS):
            continue
        for addr in addrs:
            if addr.family == socket.AF_INET and _phone_reachable(addr.address):
                found.append(addr.address)
    return found


def phone_address() -> str | None:
    """The PC's address on the network it shares with the phone, or None.

    That is the address Windows uses for the internet (Wi-Fi, the phone's
    hotspot or USB tethering), unless it belongs to a VPN or another virtual
    adapter; then the first private address on a real adapter.
    """
    candidates = phone_candidates()
    internet = lan_ip()
    if internet in candidates:
        return internet
    return candidates[0] if candidates else None


# ---- certificates ----


def find_openssl() -> str | None:
    candidates = [
        shutil.which("openssl") or "openssl",
        os.path.join(sys.prefix, "Library", "bin", "openssl.exe"),  # conda
        os.path.join(sys.base_prefix, "Library", "bin", "openssl.exe"),
        r"C:\Program Files\Git\usr\bin\openssl.exe",
        r"C:\Program Files\Git\mingw64\bin\openssl.exe",
    ]
    for exe in candidates:
        try:
            if subprocess.run([exe, "version"], capture_output=True).returncode == 0:
                return exe
        except OSError:
            continue
    return None


class CertificateError(RuntimeError):
    pass


def ensure_cert(paths: DataPaths, ips: list[str] | None = None) -> bool:
    """Make sure the CA and a server certificate for the current addresses exist.

    The server certificate is re-issued whenever the PC's addresses change
    (home Wi-Fi, hotspot, USB tether), always signed by the same CA, so the
    phone installs the CA only once. Returns True when anything was created.
    """
    sans = "DNS:voice-clip,DNS:localhost," + ",".join(
        "IP:" + ip for ip in (ips if ips is not None else local_ips())
    )
    have_sans = (
        paths.sans.read_text(encoding="utf-8").strip() if paths.sans.exists() else ""
    )
    files = (paths.ca_key, paths.ca_crt, paths.cert, paths.key)
    if all(f.exists() for f in files) and have_sans == sans:
        return False
    exe = find_openssl()
    if not exe:
        raise CertificateError(
            "openssl not found (needed to create the HTTPS certificate). "
            "Install Git for Windows, which includes it."
        )

    def run(*args: str) -> None:
        r = subprocess.run([exe, *args], capture_output=True, text=True)
        if r.returncode != 0:
            raise CertificateError(f"openssl failed: {' '.join(args)}\n{r.stderr}")

    paths.root.mkdir(parents=True, exist_ok=True)
    if not (paths.ca_key.exists() and paths.ca_crt.exists()):
        run(
            "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(paths.ca_key), "-out", str(paths.ca_crt),
            "-days", "3650", "-subj", f"/CN={CA_NAME}",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-addext", "subjectKeyIdentifier=hash",
            # A leaked ca.key must not be able to forge certificates for public
            # websites on the phone.
            "-addext", NAME_CONSTRAINTS,
        )  # fmt: skip
        print(f"Created a private CA: {paths.ca_crt}  (install it once on the phone)")
    csr = paths.root / "server.csr"
    ext = paths.root / "server.ext"
    # Python 3.13 clients reject a certificate without key identifiers, and only
    # newer OpenSSL builds add them unasked.
    ext.write_text(
        "basicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\n"
        "authorityKeyIdentifier=keyid,issuer\nsubjectAltName=" + sans + "\n",
        encoding="utf-8",
    )
    try:
        run(
            "req", "-new", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(paths.key), "-out", str(csr), "-subj", "/CN=voice-clip",
        )  # fmt: skip
        run(
            "x509", "-req", "-in", str(csr), "-CA", str(paths.ca_crt),
            "-CAkey", str(paths.ca_key), "-CAcreateserial",
            "-out", str(paths.cert), "-days", "825", "-extfile", str(ext),
        )  # fmt: skip
    finally:
        for f in (csr, ext):
            try:
                f.unlink()
            except OSError:
                pass
    paths.sans.write_text(sans + "\n", encoding="utf-8")
    print(f"Issued a server certificate for {sans}")
    return True
