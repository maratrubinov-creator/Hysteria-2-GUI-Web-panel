# Hy2 Panel

[Русский](README.md) · **English**

A lightweight web panel for a [Hysteria 2](https://v2.hysteria.network/) server: every server config parameter is edited through forms, no hand-written YAML. One Python file (`server.py`, the only dependency is PyYAML) and one `index.html`.

**Current version:** [v0.5.1](https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/releases/tag/v0.5.1) (early release).

## Features

- **Stealth domain HTTPS access with masquerade page:** `install.sh` installs Caddy (Let's Encrypt), generates a random URL path key, and serves the panel only at `https://<domain>/<key>/`. The root `/` and all other paths serve the masquerade page from `/var/www/masq/index.html` (`Please wait` / `RETRYING CONNECTION`). HTTP/3 is disabled in Caddy (`protocols h1 h2`) so **UDP 443** remains dedicated to Hysteria 2.
- **Every server parameter:** listen address, own certificate or ACME (http, tls, dns), Salamander obfuscation, QUIC, bandwidth limits, `speedTest`, `disableUDP`, auth (`password`, `userpass`, `http`, `command`), DNS resolver, sniff, ACL, outbounds (`direct`, `socks5`, `http`), masquerade (`proxy`, `file`, `string`), traffic stats.
- **Users:** add, generate passwords, copy a `hysteria2://` link (including for `auth.type=password`).
- **Overview:** service status, start, stop, restart, autostart, online users and traffic per user, refresh button.
- **YAML:** preview, manual edit, cleanup of orphaned sections when switching modes, a backup on every save (last 30 kept), and automatic rollback on failed restart.
- **Logs and certificates:** `journalctl` viewer and self-signed certificate generation with `subjectAltName` and `pinSHA256` for links (without `insecure=1`).

## Quick Install

Use a Debian or Ubuntu server with systemd, Git, and a domain whose DNS A-record points to the server IP. Allow **TCP 80/443** (Caddy and Let's Encrypt) and **UDP 443** (Hysteria 2) in your server and provider firewalls.

```bash
apt update && apt install -y git && git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git && cd Hysteria-2-GUI-Web-panel && ./install.sh
```

The installer will ask for the domain during setup (prepend `sudo` to `apt` and `./install.sh` if not running as `root`). For non-interactive installs, pass `--domain panel.example.com`.

After installation, save the printed values:
- **Panel URL:** `https://panel.example.com/<random-key>/`
- **Admin password** (not logged to `journalctl`)
- **First Hysteria 2 user:** `user1` (client link is available under Users)

> **Note:** the root path (`https://panel.example.com/`) and all other URLs serve `/var/www/masq/index.html`. Requests without a trailing slash (`/<key>`) receive a `308` redirect to `/<key>/`. While Caddy is running, do not enable Hysteria `masquerade.listenHTTP`/`listenHTTPS` on TCP 80/443.

## Operations & Maintenance

```bash
# Update (preserves domain, path key, TLS mode, masquerade page, password and Hysteria config)
git pull --ff-only && sudo ./install.sh

# Rotate the secret path key (old URL immediately serves the masquerade page)
sudo env HY2_SKIP_SERVER=1 ./install.sh --rotate-path

# Set a custom path key (8–64 chars: letters, digits, _ or -)
sudo env HY2_SKIP_SERVER=1 ./install.sh --path my_custom_key_123

# Change the panel domain
sudo env HY2_SKIP_SERVER=1 ./install.sh --domain new-panel.example.com

# Reset the admin password (invalidates existing sessions)
sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password
```

- **Custom masquerade page:** replace `/var/www/masq/index.html` — existing files are preserved on reinstall.
- **Rollback on failure:** if an install/update fails, `install.sh` attempts to restore replaced files and the previous state of `hy2-panel`, `hysteria-server`, and `caddy`. Packages, the upstream binary, service definitions created by the upstream installer, and its system account may remain — keep an independent backup.
- **Existing Hysteria config:** a nonempty `config.yaml` is preserved. If the binary is missing, restore it separately. For a custom Hysteria service or panel-only updates, use `HY2_SKIP_SERVER=1`.

## Installer Options (`install.sh`)

### Flags

| Flag | Purpose |
| --- | --- |
| `--domain <domain>` / `--domain=<domain>` | Domain for the web panel (prompted in TTY if omitted) |
| `--path <key>` / `--path=<key>` | Custom URL path key (8–64 chars `[A-Za-z0-9_-]`) |
| `--rotate-path` | Generate a new random URL path key |
| `--reset-password` | Reset admin password and invalidate sessions |
| `-h`, `--help` | Show usage help |

### Environment Variables (`sudo env ... ./install.sh`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `HY2_PANEL_DOMAIN` | — | Panel domain (alternative to `--domain`) |
| `HY2_PANEL_PATH` | random (24 hex) | URL path key (alternative to `--path`) |
| `HY2_MASQ_DIR` | `/var/www/masq` | Masquerade page directory |
| `HY2_PANEL_EMAIL` | — | Email for Let's Encrypt notifications |
| `HY2_PANEL_TLS` | `acme` | `acme` (Let's Encrypt) or `internal` (Caddy local CA for testing) |
| `HY2_SKIP_CADDY` | `0` | `1` — skip installing/configuring Caddy (own HTTPS proxy) |
| `HY2_SKIP_SERVER` | `0` | `1` — install/update panel only |
| `HY2_PORT` | `443` | Hysteria 2 UDP port |
| `HY2_STATS_PORT` | `9999` | Traffic stats API TCP port on `127.0.0.1` |
| `HY2_SNI` | `bing.com` | SNI for the self-signed Hysteria certificate |
| `HY2_HOST` | auto-detected | External server address for `hysteria2://` links |
| `HY2_INSTALLER_SHA256` | — | Optional SHA-256 verification of `get.hy2.sh` |

## Server Files & Services

| Path | Service / Purpose | Ports / Permissions |
| --- | --- | --- |
| `/opt/hy2-panel/` | `hy2-panel.service` (`server.py`, `index.html`) | `127.0.0.1:8787` (TCP, `--trust-proxy`) |
| `/etc/hy2-panel/` | `panel.json` and `backups/` (last 30 kept) | `0600` / `0700` |
| `/etc/hysteria/` | `hysteria-server.service` (`config.yaml`, `server.crt`, `server.key`) | UDP `443`, stats `127.0.0.1:9999`; key/config `0640` (service group) |
| `/etc/caddy/Caddyfile` | `caddy.service` (HTTPS proxy, HTTP/3 disabled) | TCP `80`, `443`; `0640` (Caddy group) |
| `/var/www/masq/index.html` | Static masquerade page | `0644` |

## Security

- Domain HTTPS via Caddy (automatic Let's Encrypt) + secret URL path key; unmatched URLs serve the masquerade page, and `/etc/caddy/Caddyfile` uses `0640` permissions.
- PBKDF2-SHA256 password hash (200,000 iterations); signed `HttpOnly; SameSite=Strict; Secure; Path=/<key>/` cookie with server-side revocation on logout.
- Per-client login rate limit using the rightmost `X-Forwarded-For` entry from a trusted loopback proxy, `Content-Type` CSRF check, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and CSP.
- Atomic writes for configs, keys, and `panel.json` without TOCTOU windows; `Content-Length` limits and `15s` socket timeout.
- Loopback-only traffic stats API (`127.0.0.1`/`[::1]`) with redirects and system proxies disabled.
- `config_path`, `service`, and `binary` are **read-only** in the web UI — configured via CLI flags or `panel.json`.

## Manual Run & Development

```bash
python3 server.py --listen 127.0.0.1:8787 --data ./data --config ./config.yaml \
  [--service hysteria-server.service] [--binary hysteria] [--secure-cookie] [--trust-proxy]
```

Local checks:

```bash
pip install "pyyaml>=6.0,<7"
python3 -m py_compile server.py tools/releases.py
python3 -m unittest discover -s tests -v
bash -n install.sh tools/release.sh tests/install-ubuntu.sh
shellcheck -S warning install.sh tools/release.sh tests/install-ubuntu.sh
```

Changelog: [CHANGELOG.en.md](CHANGELOG.en.md). License: MIT.
