# Hy2 Panel

[Русский](README.md) · **English**

A lightweight web panel for a [Hysteria 2](https://v2.hysteria.network/) server: every server config parameter is edited through forms, no hand-written YAML. One Python file (`server.py`, the only dependency is PyYAML) and one HTML page.

**Status:** early version 0.5.1.

## Features

- **Stealth domain HTTPS access with masquerade page via Caddy:** `install.sh` installs Caddy (Let's Encrypt), generates a random URL path key, and serves the panel only at `https://<your-domain>/<key>/`. The root `/` and all other paths serve the masquerade page from `/var/www/masq/index.html` (`Please wait` / `RETRYING CONNECTION`). HTTP/3 is disabled in Caddy (`protocols h1 h2`) so UDP 443 remains free for Hysteria 2.
- **Every server parameter:** listen address, own certificate or ACME (http, tls, dns), Salamander obfuscation, QUIC, bandwidth limits, `speedTest`, `disableUDP`, auth (`password`, `userpass`, `http`, `command`), DNS resolver, sniff, ACL, outbounds (`direct`, `socks5`, `http`), masquerade (`proxy`, `file`, `string`), traffic stats.
- **Users:** add, generate passwords, copy a `hysteria2://` link (including for `auth.type=password`).
- **Overview:** service status, start, stop, restart, autostart, online users and traffic per user.
- **YAML:** preview, manual edit, a backup on every save (the last 30 are kept) and automatic rollback when a restart fails.
- **Logs** from journalctl and a **self-signed certificate** with SAN and `pinSHA256` for links (without `insecure=1`).

## Install

Use a Debian or Ubuntu server with systemd, Git, and a domain whose DNS A-record points to the server IP. Allow TCP 80/443 (for Caddy and Let's Encrypt) and UDP 443 (for Hysteria 2) in your server and provider firewalls.

```bash
git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel
cd Hysteria-2-GUI-Web-panel
sudo ./install.sh --domain panel.example.com
```

If you run `sudo ./install.sh` without `--domain` in an interactive terminal, the installer prompts for the domain. Save the printed URL (with its random path key) and admin password:

```text
https://panel.example.com/<random-key>/
```

The root path (`https://panel.example.com/`) and all other URLs serve the masquerade page from `/var/www/masq/index.html` (can be customized; preserved on reinstall). Locally, `hy2-panel` binds only to `127.0.0.1:8787` with `--trust-proxy`.

- Update from the repository with `git pull --ff-only && sudo ./install.sh`. The domain, path key, TLS mode, backend address, password and settings are retained.
- To rotate the secret path key:
  ```bash
  sudo env HY2_SKIP_SERVER=1 ./install.sh --rotate-path
  ```
  (or pass a custom key via `--path <key>` / `HY2_PANEL_PATH`, 8–64 characters `[A-Za-z0-9_-]`).
- Environment variables via `sudo env`:
  - `HY2_PANEL_DOMAIN` — panel domain (alternative to `--domain`).
  - `HY2_PANEL_PATH` — custom URL path key (alternative to `--path`).
  - `HY2_MASQ_DIR` — masquerade page directory (default `/var/www/masq`).
  - `HY2_PANEL_EMAIL` — email for Let's Encrypt notifications (optional).
  - `HY2_PANEL_TLS` — `acme` (default) or `internal` (Caddy local CA for testing).
  - `HY2_SKIP_CADDY=1` — skip installing/configuring Caddy (when using your own HTTPS reverse proxy).
  - `HY2_PORT` (UDP 443), `HY2_STATS_PORT` (TCP 9999 on `127.0.0.1`), `HY2_SNI` (bing.com), `HY2_HOST` (auto-detected if omitted), and `HY2_INSTALLER_SHA256` (optional SHA-256 verification of `get.hy2.sh`).
- An existing nonempty Hysteria config is preserved. If the binary is missing, restore it separately. For a custom Hysteria service or panel-only install, use `sudo env HY2_SKIP_SERVER=1 ./install.sh`.
- To recover access run `sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password` from the trusted checkout. This reinstalls the panel, generates a new password and invalidates existing sessions. Rotate any old password recorded by earlier versions in the journal.
- On failure the installer attempts to restore replaced files and the previous state of `hy2-panel`, `hysteria-server` and `caddy`. Packages, the upstream binary, service definitions created by the upstream installer and its system account may remain. Keep an independent backup.

Manual run: `python3 server.py --listen 127.0.0.1:8787 --data ./data --config ./config.yaml [--service hysteria-server.service] [--binary hysteria] [--secure-cookie] [--trust-proxy]`.

## Security

Domain HTTPS via Caddy (automatic Let's Encrypt) + secret URL path key (masquerade page from `/var/www/masq/index.html` on all other URLs, `0640` permissions on `/etc/caddy/Caddyfile`), PBKDF2 password, signed `HttpOnly; SameSite=Strict; Secure` cookie scoped to `Path=/<key>/` with server-side revocation on logout, per-client login rate limit using the rightmost `X-Forwarded-For` entry from a trusted loopback proxy, Content-Type check against CSRF, atomic config/key writes without TOCTOU windows, and loopback-only stats API requests (no redirects or proxies).

`config_path`, `service` and `binary` are **read-only** in the web UI and configured via CLI flags (`--config`, `--service`, `--binary`) or `panel.json`.

## Development

```bash
pip install "pyyaml>=6.0,<7"
python3 -m unittest discover -s tests -v
```

Changelog: [CHANGELOG.en.md](CHANGELOG.en.md). License: MIT.
