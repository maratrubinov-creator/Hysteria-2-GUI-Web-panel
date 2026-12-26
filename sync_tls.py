"""Copy only a verified Caddy leaf chain and matching key for Hysteria."""
import argparse
import os
from pathlib import Path
import re
import yaml
import ssl
import subprocess
import tempfile
import time


def verify(cert, key, domain):
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(
        str(cert), str(key), password=b"")
    subprocess.run(["openssl", "verify", "-purpose", "sslserver",
                    "-verify_hostname", domain, "-untrusted", str(cert), str(cert)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def read_as_caddy(path):
    # Never follow a Caddy-controlled symlink as root.
    return subprocess.check_output(["runuser", "-u", "caddy", "--", "cat", "--", str(path)],
                                   stderr=subprocess.DEVNULL, timeout=10)


def publish(root, gid, domain, chain, secret):
    root.mkdir(mode=0o750, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.geteuid():
        raise ValueError("Unsafe TLS directory")
    os.chown(root, 0, gid)
    root.chmod(0o750)
    current = root / "current"
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp)
        cert, key = stage / "chain.crt", stage / "server.key"
        cert.write_bytes(chain)
        key.write_bytes(secret)
        verify(cert, key, domain)
        if current.is_symlink() and (current / cert.name).is_file() and (current / key.name).is_file():
            if (current / cert.name).read_bytes() == chain and (current / key.name).read_bytes() == secret:
                return
        for path in (stage, cert, key):
            os.chown(path, 0, gid)
            path.chmod(0o750 if path == stage else 0o640)
        slot = root / ("b" if current.is_symlink() and os.readlink(current) == "a" else "a")
        if slot.exists():
            if slot.is_symlink() or set(p.name for p in slot.iterdir()) != {"chain.crt", "server.key"}:
                raise ValueError("Unexpected TLS slot")
            for name in ("chain.crt", "server.key"):
                (slot / name).unlink()
            slot.rmdir()
        stage.rename(slot)
        link = root / ".next"
        link.unlink(missing_ok=True)
        link.symlink_to(slot.name)
        link.replace(current)


def sync(base, domain):
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]+", domain):
        raise ValueError("Invalid domain")
    # Standard Linux systemd package, public Let's Encrypt issuer only.
    src = Path("/var/lib/caddy/.local/share/caddy/certificates/acme-v02.api.letsencrypt.org-directory")
    stem = src / domain / domain
    chain = read_as_caddy(str(stem) + ".crt")
    secret = read_as_caddy(str(stem) + ".key")
    publish(base / "caddy-tls", (base / "config.yaml").stat().st_gid, domain, chain, secret)


def migrate(data, base, domain):
    from server import Panel, read_hy_config, write_hy_config, validate
    panel = Panel(data)
    if Path(panel.data["config_path"]) != base / "config.yaml" or panel.data["service"] != "hysteria-server.service":
        raise ValueError("Nonstandard configuration or service")
    cfg, _, exists = read_hy_config(panel)
    tls = cfg.get("tls") or {}
    if not exists or cfg.get("acme") or (tls.get("cert"), tls.get("key")) != (
            str(base / "server.crt"), str(base / "server.key")):
        raise ValueError("Migration requires the original panel TLS paths")
    folder = base / "caddy-tls/current"
    tls.update(cert=str(folder / "chain.crt"), key=str(folder / "server.key"))
    raw = yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True)
    if not validate(raw)[0]:
        raise ValueError("Invalid server configuration")
    write_hy_config(panel, raw)
    panel.data.update(sni=domain, public_host=domain, pin_sha256="", insecure=False)
    panel.save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base", type=Path)
    parser.add_argument("domain")
    parser.add_argument("--wait", type=int, default=0)
    parser.add_argument("--migrate", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    deadline = time.monotonic() + args.wait
    while True:
        try:
            sync(args.base, args.domain)
            break
        except (OSError, subprocess.SubprocessError):
            if time.monotonic() >= deadline:
                raise SystemExit("Нет проверенной пары Let's Encrypt. Проверьте DNS, TCP 80/443 и журнал Caddy.")
            time.sleep(3)
    if args.migrate:
        migrate(args.migrate, args.base, args.domain)
