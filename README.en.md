# Hy2 Panel

[Русский](README.md) · **English**

A lightweight web panel for a [Hysteria 2](https://v2.hysteria.network/) server: every server config parameter is edited through forms, no hand-written YAML. One Python file (`server.py`, the only dependency is PyYAML) and one HTML page.

**Status:** early version 0.2.

## Features

- **Every server parameter:** listen address, own certificate or ACME (http, tls, dns), Salamander obfuscation, QUIC, bandwidth limits, `speedTest`, `disableUDP`, auth (`password`, `userpass`, `http`, `command`), DNS resolver, sniff, ACL, outbounds (`direct`, `socks5`, `http`), masquerade (`proxy`, `file`, `string`), traffic stats.
- **Users:** add, generate passwords, copy a `hysteria2://` link.
- **Overview:** service status, start, stop, restart, autostart, online users and traffic per user.
- **YAML:** preview, manual edit, a backup on every save (the last 30 are kept).
- **Logs** from journalctl and a **self-signed certificate** with a pin for links.

## Install

One command on a clean server (Debian, Ubuntu and alike, as root, over SSH). The installer installs Hysteria 2 with the official script, creates a self-signed certificate and a working config, starts the server, then installs the panel. If Hysteria is already installed, its config is left alone.

```bash
git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel
cd Hysteria-2-GUI-Web-panel
sudo ./install.sh                 # panel on 127.0.0.1:8787
sudo ./install.sh 0.0.0.0:8787    # expose it (better behind an HTTPS proxy)
```

Optional variables: `HY2_PORT` (Hysteria UDP port, default 443), `HY2_SNI` (default bing.com), `HY2_HOST` (server address for links; detected automatically otherwise), `HY2_SKIP_SERVER=1` (install the panel only).

The installer prints the admin password at the end (later: `journalctl -u hy2-panel | grep Пароль`). Open the panel through an SSH tunnel: `ssh -L 8787:127.0.0.1:8787 root@server`, then http://127.0.0.1:8787. A first user `user1` is already created; see its password and client link in the panel ("Users").

Open the Hysteria UDP port on the server firewall (the installer does it only for an active `ufw`).

Update: `git pull && sudo ./install.sh`. Settings and the password stay in `/etc/hy2-panel`.

Manual run: `python3 server.py --listen 127.0.0.1:8787 --data ./data --config ./config.yaml`.

## Security

PBKDF2 password, signed HttpOnly/SameSite=Strict cookie, login rate limit, Content-Type check against CSRF. The panel runs as root (needed for `systemctl` and writing the config), so do not expose it to the internet without HTTPS.

## Development

```bash
pip install pyyaml
python3 -m unittest discover -s tests -v
```

Changelog: [CHANGELOG.en.md](CHANGELOG.en.md). License: MIT.
