# Changelog

[Русский](CHANGELOG.md) · **English**

## 0.2
- One-command install from scratch: `install.sh` installs Hysteria 2, creates a self-signed certificate and a working config with a first user, then starts the server and the panel.
- Fixed: the config and key written by the panel were unreadable for the Hysteria service (it runs as the `hysteria` user). Files now get the `hysteria` group.

## 0.1
- First release: a lightweight web panel for a Hysteria 2 server (Python; the only dependency is PyYAML).
- Forms for every server config parameter: listen address, TLS and ACME, Salamander obfuscation, QUIC, bandwidth, auth, DNS resolver, sniff, ACL, outbounds, masquerade, traffic stats.
- userpass users and `hysteria2://` links.
- Service control, traffic and online users, logs, YAML with backups, self-signed certificate.
