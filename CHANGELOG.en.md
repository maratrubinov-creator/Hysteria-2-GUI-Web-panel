# Changelog

[Русский](CHANGELOG.md) · **English**

## 0.3.0
- The installer checks ports, downloads, systemd services and the panel API. Failed updates attempt to restore the previous files and service state.
- Reinstalling preserves the panel address, password and existing Hysteria configuration. To recover access, run `sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password` from the trusted checkout. This invalidates current sessions.
- Save the new password shown in the terminal. Rotate passwords logged by older versions.

Tested on Ubuntu 24.04. Back up your settings before updating. Rollback does not remove packages or upstream Hysteria components.

## 0.2
- One-command install from scratch: `install.sh` installs Hysteria 2, creates a self-signed certificate and a working config with a first user, then starts the server and the panel.
- Fixed: the config and key written by the panel were unreadable for the Hysteria service (it runs as the `hysteria` user). Files now get the `hysteria` group.

## 0.1
- First release: a lightweight web panel for a Hysteria 2 server (Python; the only dependency is PyYAML).
- Forms for every server config parameter: listen address, TLS and ACME, Salamander obfuscation, QUIC, bandwidth, auth, DNS resolver, sniff, ACL, outbounds, masquerade, traffic stats.
- userpass users and `hysteria2://` links.
- Service control, traffic and online users, logs, YAML with backups, self-signed certificate.
