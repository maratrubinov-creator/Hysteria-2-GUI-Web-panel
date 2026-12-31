<div align="center">

# Hy2 Panel

**Lightweight, hardened Fluent 2 Design web panel for [Hysteria 2](https://v2.hysteria.network/) servers**

<p>
  <a href="README.md">Русский</a> · <strong>English</strong>
</p>

<p>
  <a href="https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/releases/latest"><img src="https://img.shields.io/github/v/release/maratrubinov-creator/Hysteria-2-GUI-Web-panel?style=flat-square&label=release&color=0078d4" alt="Release"></a>
  <a href="https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/maratrubinov-creator/Hysteria-2-GUI-Web-panel/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.8%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/deps-PyYAML%20only-2ea44f?style=flat-square" alt="PyYAML only">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#quick-install">Quick Install</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#features">Features</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#updating--maintenance">Updating</a> ·
  <a href="#security">Security</a>
</p>

<br>

<img src="docs/screenshots/overview-dark.png" alt="Hy2 Panel — Overview (Dark Theme)" width="90%">

</div>

---

## Why Hy2 Panel

A single `server.py` (PyYAML only) and a single `index.html` — no bundlers, no Node.js, no database. Manage every Hysteria 2 setting, users, QR codes, encrypted backups, and TLS certificates from a responsive UI with **4 design systems** (**Fluent 2 Design** default, **Fluent M365**, **Carbon**, **Atlassian**), a unified desktop top bar, normal spacing, **Auto / Light / Dark** themes, and built-in **RU / EN** localization.

- **Single trusted TLS out of the box:** Caddy obtains a Let's Encrypt certificate over TCP `443` and shares it with Hysteria 2 (UDP `443`) via `sync_tls.py` and `hy2-domain-tls.timer`. Generated links and configs require no `insecure` or `pinSHA256` flags in **v2rayN**, **v2rayNG**, **sing-box**, or the official **Hysteria 2 CLI**.
- **Stealth access:** reachable only under a random secret path `https://<your-domain>/<key>/`; the root domain and all unmatched URLs serve the masquerade page from `/var/www/masq/index.html`.
- **Production-ready hardening:** automatic restart rollback, systemd sandboxing, strict per-request CSP `nonce`, `SHA256SUMS` update verification, and real Ubuntu 24.04 E2E tests in GitHub Actions.

---

## Screenshots

Archived screenshots from 1.7.3. The current UI uses normal density. Quotas and subscriptions are managed via the API. On narrow screens, actions appear below user fields.

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/overview-dark.png" alt="Overview (Dark Theme)">
      <br><sub><b>Overview (Dark)</b> — unified top bar, 4 KPI cards, server health, SVG traffic chart & domain TLS</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/users-light.png" alt="Users (Light Theme)">
      <br><sub><b>Users (Light)</b> · 1.7.3</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/logs-dark.png" alt="Logs (Dark Theme)">
      <br><sub><b>Logs (Dark)</b> — syntax-colored terminal, multi-service switcher & live filter</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/settings-light.png" alt="Panel Settings (Light Theme)">
      <br><sub><b>Panel Settings (Light)</b> · 1.7.3</sub>
    </td>
  </tr>
</table>

---

## Quick Install

Requirements: a clean **Debian / Ubuntu** server with `systemd`, a domain with an A-record pointing to the server IP (and AAAA if configured), and open ports **TCP 80/443** (Caddy + Let's Encrypt) and **UDP 443** (Hysteria 2).

```bash
apt update && apt install -y git && git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git && cd Hysteria-2-GUI-Web-panel && ./install.sh
```

*(Prepend `sudo` to `apt` and `./install.sh` if not running as `root`.)*

The installer prompts for your domain, sets up Hysteria 2 and Caddy, obtains a certificate, and prints:
- **Panel URL:** `https://<your-domain>/<random-key>/`
- **Admin password** (never logged to `journalctl`)
- **First user:** `user1` (`hysteria2://` link, QR code, and client configs under *Users*)

> The root path (`https://<your-domain>/`) and all unmatched URLs serve the masquerade page (`Please wait` / `RETRYING CONNECTION`). While Caddy is active, Hysteria `masquerade.listenHTTP`/`listenHTTPS` on TCP `80`/`443` is automatically rejected to prevent port conflicts.

---

## Architecture

```mermaid
flowchart LR
    C["Hysteria 2 Clients<br/>v2rayN · v2rayNG · sing-box"] -->|"UDP 443"| H["hysteria-server<br/>config.yaml"]
    A["Admin Browser"] -->|"TCP 443 · HTTPS h1/h2<br/>/secret-key/"| P["Caddy<br/>Let's Encrypt"]
    S["Other Traffic"] -->|"TCP 443 · unmatched paths"| P
    P -->|"proxies /key/*"| W["hy2-panel<br/>127.0.0.1:8787"]
    P -->|"all other URLs"| M["/var/www/masq<br/>masquerade"]
    P -.->|"hourly · sync_tls.py<br/>hy2-domain-tls.timer"| H
    W -->|"loopback API<br/>127.0.0.1:9999"| H
```

---

## Features

| Area | Highlights |
| --- | --- |
| **Interface** | **4 design systems** (**Fluent 2** default, **Fluent M365**, **Carbon**, **Atlassian** horizontal top-nav), unified desktop top bar, normal spacing, **Auto / Light / Dark** themes, full **RU / EN**, mobile drawer, **`Ctrl+K`**, and **`Ctrl+S`** |
| **Overview** | 4 KPI cards, live throughput `↑/↓` (5s), **SVG traffic chart** (`24h / 7d`), TLS expiry & `hy2-domain-tls.timer`, manual **Sync TLS**, traffic counter reset, session **Kick**, and self-test (`POST /api/test`). Traffic and online counts are requested in parallel. If one source fails, the panel displays the available data after waiting up to 4.5 seconds. |
| **Users** | Auto-apply, masked passwords, notes, QR codes and links. Deleting the last active user stops Hysteria. Manage quotas, expiration and subscriptions through the API. |
| **Clients** | `hysteria2://` URIs, **Share Access** dialog, offline **QR codes**, downloadable configs (`Hysteria 2 .yaml`, `v2rayN/v2rayNG .json`, `sing-box .json`), and **subscription URLs** (`/<key>/sub/<token>?format=base64\|uri\|hysteria\|xray\|singbox`) |
| **Port Hopping** | Optional `mport` in *Panel Settings* + **live rule status** for `nftables` / `iptables` (`GET /api/port-hopping/status`) and copyable `tools/port-hopping.sh` commands |
| **Hysteria 2** | Full form coverage without manual YAML: TLS/ACME, Salamander obfs, QUIC, BBR/Brutal, auth, DNS resolver, Sniff, **ACL presets**, Outbounds, masquerade, traffic stats |
| **Logs & YAML** | `journalctl` viewer for **4 services** (`Hysteria 2`, `hy2-domain-tls`, `Caddy`, `hy2-panel`) with live filter & copy; YAML preview, **line-by-line diff & revert**, raw editor, and 30 rolling backups |
| **Security & Alerts** | **2FA (TOTP RFC 6238)** with offline QR, **audit log** (150 events, zero secrets), encrypted **`.hy2bak`** snapshots (`AES-256-CBC + PBKDF2 + HMAC-SHA256`); optional **Telegram alerts** (downtime, TLS, timer, login lockouts, quota auto-disable) |
| **Updates** | One-click web updates or `sudo hy2-panel-update`, with `SHA256SUMS` verification and automatic rollback on failure |

---

## Default Hysteria 2 Settings

| Parameter | Default | Purpose |
| --- | --- | --- |
| `listen` | `:443` (UDP) | Standard HTTP/3 / QUIC port |
| `tls` | `caddy-tls/current/chain.crt` + `server.key` | Shared trusted Let's Encrypt certificate from Caddy |
| `auth.type` | `userpass` (`user1`) | Per-user credentials with a random password |
| `masquerade` | `proxy` (`https://<SNI>`, `rewriteHost: true`) | Masks HTTP/3 requests on UDP `443` as a regular website |
| `trafficStats` | `127.0.0.1:9999` + random `secret` | Loopback-only traffic & online stats API |

### Protocol profiles

In **Main**, **QUIC** or **Bandwidth**, click **Choose profile**. To return to either profile after manual edits, use the same control. Review **Diff**, then click **Save & apply**. **Revert** discards all unsaved edits. Saving also writes other pending form changes.

- **Basic · Hysteria 2** removes transport overrides and uses the installed core's [upstream defaults](https://v2.hysteria.network/docs/advanced/Full-Server-Config/). Clients may request a rate for Brutal.
- **Recommended · Hy2 Panel** adds `ignoreClientBandwidth: true` for variable links where automatic control is preferable to client rate hints. The server defaults to BBR. Throughput gains are not guaranteed.

Both reset `quic`, `congestion`, `bandwidth`, `ignoreClientBandwidth`, `speedTest`, `disableUDP` and `udpIdleTimeout`. This removes rate limits and enables UDP forwarding. Port, TLS, accounts, DNS, ACLs, routes and statistics are preserved. Upgrading alone does not switch profiles.

**Full reset** under *Main* and *YAML* replaces and immediately applies the entire server configuration. Use **Choose profile** for transport changes only.

### Compatibility and upgrades

- When upgrading from `0.6.5` / `0.7.0`, update the panel first, then confirm **Switch to domain certificate** in *Panel Settings* (or run `sudo ./install.sh --domain-tls`) and reimport fresh links on all devices.
- For legacy self-signed setups, links include colon-free hex `pinSHA256` without `insecure=1` for `v2rayNG` / `Xray-core` compatibility.

---

## Updating & Maintenance

Starting in 1.7.8, the panel checks interrupted YAML and user data changes at startup. A conflict with manual edits stops startup. Keep private copies of the panel directory, current YAML and `config-transaction.json`. Do not delete the journal or downgrade until recovery is complete. See [recovery notes](PROJECT_STATE.md).

External Hysteria restarts are detected by changes in systemd InvocationID between samples. Usage since the last sample before shutdown may be lost.

```bash
# CLI updater (or one-click in Panel Settings)
sudo hy2-panel-update
# Roll back 1.8.0 to 1.7.8. Restore user data separately.
sudo hy2-panel-update --tag v1.7.8

# Rotate the secret URL path key (old URL immediately serves the masquerade page)
sudo env HY2_SKIP_SERVER=1 ./install.sh --rotate-path

# Set a custom path key (8–64 chars: letters, digits, _ or -)
sudo env HY2_SKIP_SERVER=1 ./install.sh --path my_custom_key_123

# Change the panel domain (and migrate Hysteria domain TLS to the new domain)
sudo ./install.sh --domain new-panel.example.com

# Reset admin password (invalidates all active sessions)
sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password

# Manage Port Hopping redirect rules (nftables or iptables)
sudo ./tools/port-hopping.sh apply 20000-50000 443
sudo ./tools/port-hopping.sh status
sudo ./tools/port-hopping.sh clear
```

Failed installs or updates automatically restore replaced files and service states (`hy2-panel`, `hysteria-server`, `caddy`). Replace `/var/www/masq/index.html` to customize the masquerade page — updates preserve it.

<details>
<summary><strong>Installer flags & environment variables (<code>install.sh</code>)</strong></summary>

<br>

| Flag | Purpose |
| --- | --- |
| `--domain <domain>` | Panel domain (prompted in TTY if omitted) |
| `--domain-tls` | Migrate existing Hysteria from `server.crt` to the domain certificate |
| `--path <key>` | Custom URL path key (8–64 chars `[A-Za-z0-9_-]`) |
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

</details>

<details>
<summary><strong>Server layout</strong></summary>

<br>

| Path | Service / Purpose | Ports / Permissions |
| --- | --- | --- |
| `/opt/hy2-panel/` | `hy2-panel.service` (`server.py`, `index.html`, `sync_tls.py`) | `127.0.0.1:8787` (`--trust-proxy`) |
| `/usr/local/bin/hy2-panel-update` | CLI updater with `SHA256SUMS` verification | `0755` |
| `/etc/hy2-panel/` | `panel.json`, `backups/` (30 copies), `update-backup/` | `0600` / `0700` |
| `/etc/hysteria/` | `hysteria-server.service` (`config.yaml`, `caddy-tls/current/`) | UDP `443`, `127.0.0.1:9999`; `0640` |
| `/etc/caddy/Caddyfile` | `caddy.service` (HTTPS proxy, `protocols h1 h2`) | TCP `80`, `443`; `0640` |
| `/var/www/masq/index.html` | Masquerade page | `0644` |

</details>

---

## Security

- **Isolation & stealth:** domain HTTPS via Caddy (Let's Encrypt) + random secret path key + masquerade page on unmatched URLs; `/etc/caddy/Caddyfile` is `0640`.
- **Systemd sandboxing (`hy2-panel.service`):** `PrivateTmp=yes`, `ProtectHome=yes`, `ProtectSystem=strict`, `ReadWritePaths`, `ProtectKernelTunables/Modules/Logs`, `ProtectControlGroups`, `RestrictRealtime`, `RestrictSUIDSGID`, `LockPersonality`.
- **Integrity & crypto:** `SHA256SUMS` verification for web and CLI updates; PBKDF2-SHA256 (200,000 iterations) for the admin password; `.hy2bak` snapshots encrypted with `AES-256-CBC` + `PBKDF2` + Encrypt-then-MAC `HMAC-SHA256`.
- **Web hardening:** signed `HttpOnly; SameSite=Strict; Secure; Path=/<key>/` cookie with server-side revocation, rate limiting using the rightmost `X-Forwarded-For` IP, `Content-Type` CSRF check, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and strict per-request CSP `nonce`.
- **SSRF & conflict guards:** loopback-only stats API without redirects or proxies; read-only `config_path`, `service`, and `binary` in the web UI; blocks `masquerade.listenHTTP`/`listenHTTPS` on TCP `80`/`443` while Caddy is active.

---

## Development & Checks

[Architecture](ARCHITECTURE.md) · [Status and recovery](PROJECT_STATE.md) · [Roadmap](ROADMAP.md) (Russian)

```bash
python3 server.py --listen 127.0.0.1:8787 --data ./data --config ./config.yaml \
  [--service hysteria-server.service] [--binary hysteria] [--secure-cookie] [--trust-proxy]
```

```bash
pip install "pyyaml>=6.0,<7"
python3 -m py_compile server.py tools/releases.py
python3 -m unittest discover -s tests -v
bash -n install.sh tools/release.sh tools/port-hopping.sh tests/install-ubuntu.sh
shellcheck -S warning install.sh tools/release.sh tools/port-hopping.sh tests/install-ubuntu.sh
```

---

<div align="center">
  <sub><a href="CHANGELOG.en.md">Changelog</a> · <a href="AGENTS.md">Contributor Notes</a> · <a href="LICENSE">MIT License</a></sub>
</div>
