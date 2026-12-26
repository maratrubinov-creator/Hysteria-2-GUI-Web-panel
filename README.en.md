# Hy2 Panel

[Русский](README.md) · **English**

A lightweight web panel for a [Hysteria 2](https://v2.hysteria.network/) server: every server config parameter is edited through forms, no hand-written YAML. One Python file (`server.py`, the only dependency is PyYAML) and one HTML page.

**Status:** early version 0.3.0.

## Features

- **Every server parameter:** listen address, own certificate or ACME (http, tls, dns), Salamander obfuscation, QUIC, bandwidth limits, `speedTest`, `disableUDP`, auth (`password`, `userpass`, `http`, `command`), DNS resolver, sniff, ACL, outbounds (`direct`, `socks5`, `http`), masquerade (`proxy`, `file`, `string`), traffic stats.
- **Users:** add, generate passwords, copy a `hysteria2://` link (including for `auth.type=password`).
- **Overview:** service status, start, stop, restart, autostart, online users and traffic per user.
- **YAML:** preview, manual edit, a backup on every save (the last 30 are kept) and automatic rollback when a restart fails.
- **Logs** from journalctl and a **self-signed certificate** with SAN and `pinSHA256` for links (without `insecure=1`).

## Install

Use a Debian or Ubuntu server with systemd and Git. The default installation uses the official Hysteria 2 installer when needed, creates a certificate and a first user for a new configuration, and checks both services and the panel API.

```bash
git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel
cd Hysteria-2-GUI-Web-panel
sudo ./install.sh
```

Save the admin password printed after the first successful installation. Connect from your computer with `ssh -L 8787:127.0.0.1:8787 root@server`, then open http://127.0.0.1:8787. Find client credentials under Users. Keep the listener private, or use an HTTPS reverse proxy.

- Update from the repository with `git pull --ff-only && sudo ./install.sh`. The current panel address, password and settings are retained. Pass an explicit IPv4:port to change the listener.
- For a new configuration, set `HY2_PORT` (UDP 443), `HY2_STATS_PORT` (TCP 9999 on `127.0.0.1`), `HY2_SNI` (bing.com), `HY2_HOST` (auto-detected if omitted), and optionally `HY2_INSTALLER_SHA256` (SHA-256 verification of `get.hy2.sh`) with `sudo env`. Check the server and provider firewalls. Only an active UFW gets an automatic rule on first setup.
- An existing nonempty config is preserved. If the binary is missing, restore it separately. For a custom Hysteria service or panel-only install, use `sudo env HY2_SKIP_SERVER=1 ./install.sh`. Verify the config path and service name in the panel.
- To recover access run `sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password` from the trusted checkout. This reinstalls the panel, generates a new password and invalidates existing sessions. Rotate any old password recorded by earlier versions in the journal.
- On failure the installer attempts to restore replaced files and the previous service state. Packages, the upstream binary, service definitions created by the upstream installer and its system account may remain. Keep an independent backup. Local checks do not confirm external connectivity.

Manual run: `python3 server.py --listen 127.0.0.1:8787 --data ./data --config ./config.yaml [--service hysteria-server.service] [--binary hysteria] [--secure-cookie] [--trust-proxy]`.

## Security

PBKDF2 password, signed HttpOnly/SameSite=Strict cookie with server-side revocation on logout, optional `Secure` flag (`--secure-cookie` or `--trust-proxy` with HTTPS headers from a loopback proxy), login rate limit, Content-Type check against CSRF, atomic config/key writes without TOCTOU windows, and loopback-only stats API requests (no redirects or proxies).

`config_path`, `service` and `binary` are **read-only** in the web UI and configured via CLI flags (`--config`, `--service`, `--binary`) or `panel.json`. The panel runs as root (needed for `systemctl` and writing the config), so do not expose it to the internet without HTTPS.

## Development

```bash
pip install "pyyaml>=6.0,<7"
python3 -m unittest discover -s tests -v
```

Changelog: [CHANGELOG.en.md](CHANGELOG.en.md). License: MIT.
