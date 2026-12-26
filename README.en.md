# Hy2 Panel

[Русский](README.md) · **English**

[![Release](https://img.shields.io/github/v/release/maratrubinov-creator/Hysteria-2-GUI-Web-panel?label=release)](https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A modern **Fluent Design** web panel for a [Hysteria 2](https://v2.hysteria.network/) server: every server config parameter is edited through forms without hand-written YAML. Minimal dependencies — one `server.py` (PyYAML only) and one `index.html`.

---

## Quick Install

Requirements: a clean **Debian / Ubuntu** server with `systemd`, a domain with an A-record pointing to the server IP, and open ports **TCP 80/443** (Caddy + Let's Encrypt) and **UDP 443** (Hysteria 2).

```bash
apt update && apt install -y git && git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git && cd Hysteria-2-GUI-Web-panel && ./install.sh
```

*(Prepend `sudo` to `apt` and `./install.sh` if not running as `root`.)*

During setup, the installer asks for your domain, installs Hysteria 2 and Caddy, issues certificates, and prints:
- **Panel URL:** `https://<your-domain>/<random-key>/`
- **Admin password** (never logged to `journalctl`)
- **First Hysteria 2 user:** `user1` (`hysteria2://` link available under Users)

> The root path (`https://<your-domain>/`) and all unmatched URLs serve the masquerade page from `/var/www/masq/index.html` (`Please wait` / `RETRYING CONNECTION`). While Caddy is running, do not enable Hysteria `masquerade.listenHTTP`/`listenHTTPS` on TCP 80/443.

---

## Features

- **Fluent Design UI (RU / EN):** dark & light themes (`prefers-color-scheme`), built-in **RU / EN** language switch (persisted in browser), Mica/Acrylic surfaces, Fluent Toggle Switches, responsive layout, and balanced spacing across all screens (including the login screen).
- **Encrypted backup & server migration:** export and restore `config.yaml`, link settings, and user metadata in an encrypted `.hy2bak` snapshot (`AES-256-CBC + PBKDF2-HMAC-SHA256 + HMAC-SHA256`) without overwriting the admin password or session secret.
- **Optional Telegram alerts:** notifications for `hysteria-server` downtime, expiring TLS certificates, and `hy2-domain-tls.timer` failures (12h cooldown); the bot token is never returned via the API.
- **Stealth domain access:** automatic HTTPS via Caddy (Let's Encrypt) with HTTP/3 disabled (`protocols h1 h2`, keeping UDP 443 free for Hysteria 2), random secret URL path key, and a masquerade page on all other URLs.
- **Full Hysteria 2 control:** listen address, TLS/ACME (http, tls, dns), Salamander obfs, QUIC, bandwidth/BBR/Brutal, auth (`password`, `userpass`, `http`, `command`), DNS resolver, sniff, ACL, outbounds (`direct`, `socks5`, `http`), masquerade, traffic stats.
- **Users, links, QR, config files & subscriptions:** search by username or note, generate passwords, disable/re-enable users while preserving passwords, optional **traffic quotas (GB)** and **expiration dates** with automatic enforcement, copy `hysteria2://` URIs (including `auth.type=password`), view offline **QR codes** (`GET /api/qr`), download client configs (`Hysteria 2 .yaml`, `v2rayN / v2rayNG .json`, `sing-box .json`), and share per-user **subscription URLs** (`/<key>/sub/<token>?format=base64|uri|hysteria|xray|singbox`) without `insecure` or `pinSHA256` on trusted domain certificates.
- **Optional Port Hopping (`mport`):** configured in *Panel Settings* and emitted into URIs and all client config formats (omitted when empty); use `sudo ./tools/port-hopping.sh apply 20000-50000 443` to manage `nftables` / `iptables` redirect rules (`clear`, `status`).
- **Monitoring, logs & session control:** *Overview* shows TLS certificate expiration, `hy2-domain-tls.timer` state, a manual **Sync TLS** action for domain certificates, a **5s auto-refresh** toggle, **Reset counters** for traffic stats, and a **Kick** action for active online users. *Logs* supports switching between `Hysteria 2`, `hy2-domain-tls`, `Caddy`, and `hy2-panel`, live line filtering, and one-click copy.
- **Built-in updater:** check GitHub releases and update directly from *Panel Settings* or run `sudo hy2-panel-update` (tarball validation + automatic rollback on failure).
- **Reliability:** YAML preview & manual editor, automatic cleanup of inactive mode sections, 30 rolling backups, automatic `config.yaml` rollback on failed restart, and `journalctl` log viewer.
- **Certificates:** self-signed EC certificate generator with `subjectAltName` and `pinSHA256` (client links include colon-free hex `pinSHA256` without `insecure=1` for `v2rayNG` / `Xray-core` compatibility).

---

## Default Hysteria 2 Settings

Fresh installs share one domain. Point DNS (including any AAAA record) directly at the VPS. Caddy obtains a Let's Encrypt certificate over TCP. Hysteria uses UDP. Links use the domain as SNI without `insecure` or `pinSHA256`.

From 0.6.5 or 0.7.0, snapshot the VPS, update to 0.7.1 or later and choose «Перейти на сертификат домена» in settings. CLI alternative: `sudo ./install.sh --domain-tls`. Requires the original `server.crt` and `server.key` paths, unchanged domain and default system Caddy storage. This restarts the service, preserves users and port, and backs up the old YAML. Reimport fresh links from Users on every device. Regular panel updates preserve existing TLS.

Installation waits up to 180 seconds. The hourly `hy2-domain-tls.timer` checks the chain, hostname and key before switching. Failed checks leave the last pair active. Check `sudo journalctl -u hy2-domain-tls.service -u caddy -n 40`. Local tests cannot check external UDP.

| Parameter | Default | Purpose |
| --- | --- | --- |
| `listen` | `:443` (UDP) | Standard HTTP/3 / QUIC port |
| `tls` | `caddy-tls/current/chain.crt` + `server.key` | Let's Encrypt |
| `auth.type` | `userpass` (`user1`) | Per-user credentials with a random password |
| `masquerade` | `proxy` (`https://<SNI>`, `rewriteHost: true`) | Masks HTTP/3 requests on UDP 443 as a regular website |
| `trafficStats` | `127.0.0.1:9999` + random `secret` | Loopback-only traffic & online stats API |

You can restore these defaults at any time using the **Reset to defaults** (*«Сбросить к изначальным»*) button in *Main* or *YAML* (`POST /api/config/reset`): existing users and `trafficStats` are preserved, for self-signed certificates `pinSHA256` is automatically synced with the real TLS certificate (with `insecure=false`), the current `config.yaml` is backed up, and the service restarts (with automatic rollback on failure).

You can also run a quick diagnostics check via **Test connection** (*«Проверить подключение»*) in *Overview* or *Main* (`POST /api/test`): it checks `config.yaml`, the domain certificate or self-signed fingerprint, whether the server host is set, the service status, and a real local `hysteria client` handshake (without exposing passwords).

By default, self-signed client links include only `pinSHA256` (64-char lowercase hex without colons) **without** `insecure=1`, which is required by `v2rayNG` / `Xray-core` (where `allowInsecure` was removed). If a client such as the official `hysteria` CLI or `sing-box` requires `insecure=1`, enable the `insecure` toggle in *Panel Settings*.

---

## Updating the Panel

On standard Caddy/systemd deployments, web updates starting from 0.7.1 install the panel, service, Caddy configuration, CLI and TLS synchronization components. Hysteria and Caddy binaries are unchanged. Custom deployments retain panel-only updates.

From 0.6.5 or 0.7.0, first update the panel, then return to settings and confirm domain TLS separately. Upgrading to a new release updates both panel and system components automatically; use `sudo ./install.sh` over SSH if manual repair is ever needed. GitHub connectivity is required. Status persists across restarts. Installation errors trigger rollback of files and services. Incomplete recovery requires SSH or a snapshot.

1. **Web UI:** go to *Panel Settings → Обновление панели* → **Check for updates** → **Update to vX.Y.Z**. The archive is validated, current files are backed up, and the panel restarts with automatic rollback if startup fails.
2. **CLI helper:**
   ```bash
   sudo hy2-panel-update
   # or a specific tag:
   sudo hy2-panel-update --tag v0.6.0
   ```
3. **Git checkout:**
   ```bash
   cd Hysteria-2-GUI-Web-panel && git pull --ff-only && ./install.sh
   ```

---

## Maintenance Commands

```bash
# Rotate the secret path key (old URL immediately serves the masquerade page)
sudo env HY2_SKIP_SERVER=1 ./install.sh --rotate-path

# Set a custom path key (8–64 chars: letters, digits, _ or -)
sudo env HY2_SKIP_SERVER=1 ./install.sh --path my_custom_key_123

# Change the panel domain (and migrate Hysteria domain TLS to the new domain)
sudo ./install.sh --domain new-panel.example.com

# Reset admin password (invalidates all active sessions)
sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password
```

- **Custom masquerade page:** replace `/var/www/masq/index.html` — existing files are preserved across updates.
- **Rollback on failure:** the installer restores replaced files and the state of `hy2-panel`, `hysteria-server`, and `caddy`. Keep an off-server backup as well.

---

## Installer Options (`install.sh`)

| Flag | Purpose |
| --- | --- |
| `--domain <domain>` / `--domain=<domain>` | Panel domain (prompted in TTY if omitted) |
| `--path <key>` / `--path=<key>` | Custom URL path key (8–64 chars `[A-Za-z0-9_-]`) |
| `--rotate-path` | Generate a new random URL path key |
| `--reset-password` | Reset admin password and invalidate sessions |
| `-h`, `--help` | Show help |

| Env variable (`sudo env ...`) | Default | Purpose |
| --- | --- | --- |
| `HY2_PANEL_DOMAIN` | — | Panel domain |
| `HY2_PANEL_PATH` | random (24 hex) | URL path key |
| `HY2_MASQ_DIR` | `/var/www/masq` | Masquerade page directory |
| `HY2_PANEL_EMAIL` | — | Let's Encrypt email |
| `HY2_PANEL_TLS` | `acme` | `acme` (Let's Encrypt) or `internal` (Caddy local CA) |
| `HY2_SKIP_CADDY` | `0` | `1` — skip Caddy (use your own HTTPS proxy) |
| `HY2_SKIP_SERVER` | `0` | `1` — install/update panel only |
| `HY2_PORT` | `443` | Hysteria 2 UDP port |
| `HY2_STATS_PORT` | `9999` | Stats API TCP port on `127.0.0.1` |
| `HY2_SELF_SIGNED` | `0` | `1` for legacy mode on a fresh install |
| `HY2_SNI` | `bing.com` | Self-signed Hysteria cert SNI |
| `HY2_HOST` | domain or auto-detected | Public host for client links |
| `HY2_INSTALLER_SHA256` | — | Optional SHA-256 check for `get.hy2.sh` |

---

## Server Layout

| Path | Service / Purpose | Ports / Permissions |
| --- | --- | --- |
| `/opt/hy2-panel/` | `hy2-panel.service` (`server.py`, `index.html`) | `127.0.0.1:8787` (`--trust-proxy`) |
| `/usr/local/bin/hy2-panel-update` | CLI updater helper | `0755` |
| `/etc/hy2-panel/` | `panel.json`, `backups/` (30 copies), `update-backup/` | `0600` / `0700` |
| `/etc/hysteria/` | `hysteria-server.service` (`config.yaml`, `caddy-tls/current/`) | UDP `443`, `127.0.0.1:9999`; `0640` (service group) |
| `/etc/caddy/Caddyfile` | `caddy.service` (HTTPS proxy, HTTP/3 disabled) | TCP `80`, `443`; `0640` (Caddy group) |
| `/var/www/masq/index.html` | Masquerade page | `0644` |

---

## Security

- Domain HTTPS via Caddy (Let's Encrypt) + secret URL path key + masquerade page on unmatched URLs; `/etc/caddy/Caddyfile` is `0640`.
- Systemd sandboxing on `hy2-panel.service`: `PrivateTmp=yes`, `ProtectHome=yes`, `ProtectSystem=strict`, `ReadWritePaths`, `ProtectKernelTunables=yes`, `ProtectKernelModules=yes`, `ProtectControlGroups=yes`, `RestrictSUIDSGID=yes`, `LockPersonality=yes`.
- `SHA256SUMS` checksum verification during web and CLI (`hy2-panel-update`) updates.
- PBKDF2-SHA256 (200,000 iterations), signed `HttpOnly; SameSite=Strict; Secure; Path=/<key>/` cookie with server-side revocation on logout.
- Rate limiting using the rightmost `X-Forwarded-For` IP from a trusted loopback proxy, `Content-Type` CSRF check, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and strict CSP with per-request `nonce` for `<script>` and `<style>`.
- Conflict guard preventing `masquerade.listenHTTP`/`listenHTTPS` from binding TCP `80`/`443` while Caddy is active.
- Atomic file writes without TOCTOU windows; loopback-only stats API without redirects or proxies; read-only `config_path`, `service`, and `binary` in the web UI.

---

## Manual Run & Development

```bash
python3 server.py --listen 127.0.0.1:8787 --data ./data --config ./config.yaml \
  [--service hysteria-server.service] [--binary hysteria] [--secure-cookie] [--trust-proxy]
```

Checks:

```bash
pip install "pyyaml>=6.0,<7"
python3 -m py_compile server.py tools/releases.py
python3 -m unittest discover -s tests -v
bash -n install.sh tools/release.sh tests/install-ubuntu.sh
shellcheck -S warning install.sh tools/release.sh tests/install-ubuntu.sh
```

Changelog: [CHANGELOG.en.md](CHANGELOG.en.md) · License: [MIT](LICENSE).
