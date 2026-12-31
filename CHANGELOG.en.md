# Changelog

[Русский](CHANGELOG.md) · **English**

## 1.8.0
**31 December 2026**

- Restore upstream Hysteria 2 transport defaults or use the panel profile that ignores client rate hints in Main, QUIC or Bandwidth. Manual overrides are shown as Custom.
- Profiles edit the form. Choose Save & apply to activate. Both remove rate limits and enable UDP. Accounts, port, TLS and routes are preserved. Full server reset remains separate.

Restore previous settings from a YAML backup. Running `sudo hy2-panel-update --tag v1.7.8` rolls back the panel only.

## 1.7.8
**30 December 2026**

- On startup the panel recovers interrupted configuration changes. It refuses to overwrite a manually modified YAML file.
- The panel uses systemd InvocationID to detect external Hysteria restarts. Traffic between the last poll and process exit cannot be recovered.
- Reduced metadata serialization and configuration processing overhead during background polling.

Export an encrypted backup before upgrading. Resolve any pending recovery before rolling back with `sudo hy2-panel-update --tag v1.7.7`. Restore user data separately.

## 1.7.7
**30 December 2026**

- Failed applies after multiple saves restore the configuration from before the first save. A failed user metadata write triggers rollback.
- Reset preserves empty user lists. User edits no longer apply unsaved changes from other sections.
- Restarts through the panel start fresh traffic counters while preserving accrued usage. The panel checks the updater service if its status file is damaged.

## 1.7.6
**29 December 2026**

- Traffic and online counts are fetched in parallel. Concurrent readers share pending requests. The panel waits up to 4.5 seconds and shows available data if one source fails.
- Background polling releases the configuration lock while waiting for statistics. Stale samples are discarded after configuration changes and counter resets.
- Access expiration checks continue when statistics are unavailable. Users disabled together are disconnected in one request. New traffic cannot be counted while statistics are unavailable.

Before updating, save an encrypted backup. To revert the panel software, run `sudo hy2-panel-update --tag v1.7.5`. This does not restore user data.

## 1.7.5
**29 December 2026**

- User fields and actions now fit narrow screens. The TLS sync button wraps below the description when needed.
- Clearing live counters preserves traffic accrued since the last poll in user totals and traffic history.
- Manual start, restart and stop commands now check the resulting service state. The panel rejects stale user metadata edits when the configuration has changed.
- Installation errors identify the transport protocol and IP family of an occupied port.
- The release checks now include Chrome at widths of 320, 390, 1024 and 1366 pixels using a simulated API.

Save an encrypted backup before updating. To revert the panel software, run `sudo hy2-panel-update --tag v1.7.4`. This does not restore user data.

## 1.7.4
**28 December 2026**

- The panel checks Hysteria’s actual service state after applying a configuration and attempts recovery on failure. Stale browser edits are rejected.
- Deleting a user removes their metadata and subscription token. Renaming through the user list preserves them. Fixed traffic resets and reduced repeated YAML parsing.
- Request paths are omitted from panel logs. Updates require SHA256SUMS. Port Hopping status now checks the configured ports and target.
- Simplified the overview, users and settings. Normal spacing is now fixed. Settings shows an update indicator and release notes. Existing quotas and subscriptions remain active and are managed through the API.
- Before updating, save an encrypted backup. To revert the panel, run `sudo hy2-panel-update --tag v1.7.3`. Reverting the software does not restore deleted users.

## 1.7.3
- **Unified desktop top bar across all design systems:** added the global `.shell-bar` header on desktop (`> 780px`) to **Fluent 2 Design** with translucent light/dark `backdrop-filter: blur(16px)` styling. **Quick jump… `Ctrl+K`**, branding, domain status, theme/language toggles, and sign-out now live in the same position across all 4 styles. Mobile (`≤ 780px`) continues to keep everything inside the slide-in drawer with no double header.

## 1.7.2
- **Compact density is now the default:** the current dense Fluent 2 Design layout is now selected by default (`data-density="compact"`).
- **Normal density is now wider and roomier:** larger sidebar (`260px`), form label column (`264px`), card/modal/KPI padding, table row height, inputs, buttons, and a wider `1380px` container in Atlassian layout.

## 1.7.1
- **Allow deleting and disabling the last user:** removed the restriction preventing deletion or disabling of the sole active `userpass` user.
- **Clean empty-userpass handling for Hysteria 2:** since Hysteria 2 itself refuses to start with an empty `auth.userpass` map, the panel now persists `userpass: {}`, stops `hysteria-server` (`systemctl stop`) when 0 active users remain, and automatically starts it again once a user is added or re-enabled. Manual start/restart while empty returns a clear `422` message.

## 1.7.0
- **Distinct layout-level design systems:** added a desktop-only global `.shell-bar` (`> 780px`, hidden on mobile to prevent double headers) while keeping the default **Fluent 2 Design** visually unchanged:
  - **Carbon Design System:** jet-black `#161616` global header, strict `0px` corners, flat KPI tiles with `2px` gaps, light `#ffffff` / `#f4f4f4` surfaces (`#161616` / `#262626` dark), light-weight display heading, and shaded table headers.
  - **Fluent Design (M365):** Microsoft Blue `#0078d4` (`#0b4a7d` dark) top bar, accent-tinted sidebar icons, crisp `2px` flat cards, and a unified hairline-divided KPI strip.
  - **Atlassian Design System:** **horizontal top navigation** without a left sidebar (underlined active tab), centered `1240px` workspace, uppercase `3px` lozenge badges, and `#1868db` accent.
  - **Fluent 2 Design** *(default)* — unchanged.
- **Interface density toggle (Normal / Compact):** added in *Panel Settings* (persisted in `localStorage` `hy2_density`) and in the **`Ctrl+K`** command palette. Defaults to **Normal**.

## 1.6.1
- **Auto-save and apply for users:** adding, renaming, editing or regenerating passwords (`🎲`), deleting, and bulk-importing users under *Users* now automatically save `config.yaml` and restart `hysteria-server` (`PUT /api/config` with `restart: true`). Includes concurrency guarding (`S.busy`), protection against deleting the last active user, and UI state rollback on save failure.

## 1.6.0
- **4 switchable design systems:** added a 2×2 style picker in *Panel Settings* (*Appearance & Language*) persisted in `localStorage` (`hy2_ds`), each fully supporting Light, Dark, and Auto modes:
  - **Fluent 2 Design** *(default)* — clean neutral layers, `shadow4`, bottom focus hairline.
  - **Fluent Design** — translucent Acrylic/Mica surfaces, ambient glow, and deeper elevation.
  - **Carbon Design System** — strict IBM geometry (`0px` corners, flat surfaces, crisp contrast).
  - **Atlassian Design System** — compact Jira/Confluence density (`3–4px` radii, lozenge status badges).
- All 4 styles are also switchable from the **`Ctrl+K`** command palette.
- Added a `matchMedia` listener so Auto mode dynamically updates `data-mode` when the OS theme changes.
- Updated docs.

## 1.5.0
- **Mobile burger / slide-in drawer navigation:** on viewports ≤ `780px`, replaced the wrapped sidebar links with a slide-in off-canvas drawer toggled via `☰`, complete with a dimmed backdrop, domain/TLS footer strip, and close on navigation, backdrop click, or `Esc`.
- **Complete English localization (EN):** translated all remaining technical sections (`Main`, `Obfuscation`, `QUIC`, `Bandwidth`, `Authentication`, `DNS Resolver`, `Sniff`, `ACL`, `Outbounds`, `Masquerade`, `Statistics`), field labels, hints, buttons, YAML backups, confirmation prompts, and toast messages.
- **Keyboard shortcuts & Command Palette (`Ctrl+K` / `Ctrl+S`):** added a **Quick Jump** palette (`Ctrl+K` / `Cmd+K` or sidebar button) to search across all 16 sections, key actions (test, reset, diff, theme, language), and active users with arrow-key + `Enter` navigation; added `Ctrl+S` / `Cmd+S` save shortcut.
- Updated docs.

## 1.4.0
- **Two-Factor Authentication (2FA / TOTP RFC 6238):** added a 2FA setup card in *Panel Settings* with an offline SVG QR code, copyable Base32 secret, and 6-digit verification. The login screen reveals the TOTP input only after a valid password when 2FA is enabled (`401 totp_required` without incrementing the lockout counter). `totp_secret` is never exposed in `public_panel()`, `/api/2fa`, audit logs, or `.hy2bak` backups.
- **Audit Log (`GET /api/audit`):** security and change events (`login_ok`, `login_fail`, `login_locked`, `logout`, `config_save`, `config_reset`, `password_change`, `user_disable`/`enable`/`kick`, `quota_disable`, `backup_export`/`import`, `panel_update`, `system_update`, `2fa_enable`/`disable`) are written to `<data>/audit.json` (max 150, newest-first, mode `0600`) with zero raw secrets or tokens. *Panel Settings* shows the latest 15 entries plus a *Show all* modal.
- **YAML diff preview & revert:** when unsaved changes exist, the top bar now shows **Diff** (line-by-line comparison of saved `config.yaml` vs `POST /api/preview` with `+/−` highlighting) and **Revert** buttons.
- **Extra Telegram alerts:** added `notify_login_lock` (5 failed login attempts lockout) and `notify_quota` (auto-disable on quota/expiry) toggles with non-blocking async delivery.
- Added `test_20_totp_2fa_and_audit_log` (including the official RFC 6238 test vector) and updated docs.

## 1.3.0
- **ACL presets in UI:** added 4 one-click templates in *ACL* (Anti-SSRF `localhost`/metadata, direct RFC1918 LAN, direct `RU` via `geosite`/`geoip`, ad-blocking via `geosite:ads`) merging safely without duplicates and auto-enabling `sniff.enable` for `geosite`.
- **Share Access dialog:** added a **Share** button inside user *Settings* and *QR* modals generating a ready-to-send setup message (server, quota/expiry, connection URI, subscription URL, recommended clients) with one-click copy.
- **Bulk user import / export:** added an **Import / export** modal in *Users* supporting `username` or `username:password` line import (auto-generating missing passwords and skipping duplicates) and `.txt`/clipboard export with an optional password toggle.
- **Port Hopping status helper (`GET /api/port-hopping/status`):** *Panel Settings* now displays live `nftables` / `iptables` rule status with copyable `apply` and `clear` commands.
- **Desktop 4-up KPI grid fix:** switched `.kpi-grid` to `repeat(4, minmax(0, 1fr))` above `960px` (2×2 on tablet, 1 column on mobile).
- Added `test_19_port_hopping_status_api`, refreshed `overview-dark.png`, and updated docs.

## 1.2.0
- **Basic & Recommended default presets (`POST /api/config/reset`):** replaced the raw reset confirm with a Fluent 2 profile picker offering **Basic (minimal)** (`:443`, domain cert, `masquerade proxy`) and **Recommended (v0.6+ hardening)** (adding `tls.sniGuard: dns-san`, `sniff: enable`, and anti-SSRF `acl.inline`: `reject(127.0.0.0/8)`, `reject(::1/128)`, `reject(169.254.0.0/16)`, `reject(fe80::/10)`, `direct(all)`). Trusted Caddy domain TLS is preserved in both presets.
- **Traffic history SVG chart & live speed (`GET /api/stats/history`):** records 5-minute delta buckets into `traffic-history.json` (up to 30 days, handling Hysteria restarts cleanly). *Overview* now renders a CSP-safe DOM-built SVG chart (`24h | 7d | 30d`) and live `↑/↓` throughput in the traffic KPI card.
- **Server health strip (`GET /api/system`):** shows CPU load/vCPU, RAM usage with progress bar, OS uptime, and `caddy.service` state on *Overview*.
- **Persistent user traffic & monthly auto-reset:** tracks `used_bytes` for all active `userpass` users across Hysteria restarts, and adds `quota_reset_day` (`1–28`, `0` = manual) with a `Reset: day N` badge.
- **Panel isolation fix:** `Panel.__init__()` now uses `copy.deepcopy(DEFAULT_PANEL)` so nested `users_meta` / `alerts` dicts are never shared across instances.
- Added `test_18_presets_history_system_and_autoreset`, refreshed screenshots, and updated docs.

## 1.1.1
- **ASCII validation for `trafficStats.secret`:** added server-side validation in `validate()` plus friendly non-ASCII error handling in `stats_call()` / `stats_kick()` (preventing `UnicodeEncodeError: 'latin-1' codec`), UI hint in *Statistics*, and unit tests in `tests/test_api.py`.
- **Always-on live statistics:** *Overview* now automatically refreshes `/api/stats` every 5 seconds with a subtle `● 5s` indicator, overlap protection, and automatic pause/resume on `visibilitychange` (removing the manual toggle).
- **Fluent 2 Modal Dialogs:** moved user *Settings*, *QR Code*, and *Config File* from bottom-of-page cards into centered Fluent 2 modal dialogs (dimmed backdrop, `Esc` / backdrop dismiss, standard DialogFooter action alignment).
- **Fluent 2 button & layout polish:**
  - **Overview:** single-row Service Control CommandBar (`[Test connection] [Start] [Restart] [Stop]` left, `[Autostart] [Refresh]` right) and non-breaking TLS expiry date in the KPI card.
  - **Users:** grouped `👁`/`🎲` subtle icon buttons inline inside the *Password* cell, cleaned up the *Actions* column, and tightened the Add-user footer.
  - **Main / YAML / Panel Settings:** symmetric `.card-head` / `.card-foot` bars with destructive actions pushed right, Fluent 2 segmented controls (`.seg`) for Language & Theme, *Check for updates* aligned in the card header, structured Admin Password form rows, styled file input, and subtle sidebar footer buttons with a logout icon.
- Refreshed screenshots under `docs/screenshots/`.

## 1.1.0
- **Fluent 2 Design System:** upgraded [index.html](index.html) with crisp layered neutral surfaces (no heavy Acrylic/blur), `shadow4` elevation, `#0f6cbd` / `#115ea3` / `#479ef5` brand ramp, bottom focus hairline, inline CSP-safe SVG sidebar icons, and a `domain · TLS` sidebar status strip.
- **Theme switcher (Auto / Light / Dark):** quick `☀`/`☾` toggle on the login screen and sidebar footer plus a 3-way selector in *Panel Settings* (persisted in `localStorage`).
- **Clearer Certificate Source UX:** split the *Certificate Source* dropdown into 3 explicit options — *Domain certificate (Caddy / Let's Encrypt) — recommended* (system paths tucked under a read-only toggle powered by `managed_cert_paths` from `GET /api/config`), *Custom certificate files (tls)*, and *Built-in Hysteria ACME (without Caddy only)* (with a TCP 80/443 port-conflict warning banner).
- **Screen polish:**
  - **Overview:** 4-card KPI dashboard (service status, TLS cert countdown, online now, total traffic), dedicated *Domain Certificate (Caddy)* card with *Sync TLS* button, and user note badges in the traffic table.
  - **Users:** visual quota progress bars (warning at ≥ 85%, error at ≥ 100%).
  - **Logs:** dark terminal viewer with safe DOM-based syntax tinting (timestamps, `INFO`, `WARN`, `ERROR`, `verified`/`active`) and a single-row toolbar at `1280×800`.
- Refreshed screenshots under `docs/screenshots/` and updated `README.md` / `README.en.md`.

## 1.0.1
- **Complete UI translation (RU / EN):** finished translating *Panel Updates* (`buildUpdateCard()`), *Overview*, *Users* (including QR, Config, and Settings cards), *Logs*, *YAML*, and traffic size units (`B/KB/MB/GB/TB`).
- **Masked user passwords:** user password fields in *Users* are now masked by default (`type="password"`) with a `👁` reveal toggle button.
- **Screenshots & redesigned READMEs:** added 4 secret-free Fluent Design screenshots (dark & light themes) under `docs/screenshots/`, and redesigned `README.md` and `README.en.md` with a hero section, badges, 2×2 gallery, Mermaid architecture diagram, and collapsible reference tables.

## 1.0.0
- **UI localization (RU / EN):** added a language switcher on the login screen, sidebar footer, and *Panel Settings* (persisted in `localStorage`).
- **Encrypted server backup (`.hy2bak`):** added `POST /api/backup/export` and `POST /api/backup/import` (`AES-256-CBC` via `openssl` + `PBKDF2-HMAC-SHA256` + Encrypt-then-MAC `HMAC-SHA256` verification before decryption). Exports/restores `config.yaml`, `public_host`, `port_hopping`, `sni`, and `users_meta` without overwriting the admin password or session secret.
- **Optional Telegram alerts:** added `GET/POST /api/alerts`, `POST /api/alerts/test`, and background health checks (Hysteria downtime, expiring TLS, `hy2-domain-tls.timer` failure, 12h cooldown). The bot token is never exposed via the API.
- **Compatibility matrix & tests:** added `test_17_backup_export_import_alerts_and_client_compat` (`hysteria`, `xray`/`v2rayNG`, and `singbox` on trusted domain TLS + obfs + `mport`), and updated `tests/install-ubuntu.sh` to generate a matching test `SHA256SUMS` so post-release E2E runs pass on `main` too.
- Updated `README.md` and `README.en.md`.

## 0.9.0
- **Extended user management:** added search by username/note, active & disabled counters, and a **Settings** (*«Параметры»*) card (`GET/POST /api/users/meta`) with notes, traffic quota (GB), usage reset, and expiration date.
- **Disable/re-enable preserving passwords:** `POST /api/users/toggle` safely moves users in/out of `auth.userpass` with rollback on failed restart, stores passwords privately in `users_meta` (never exposed via API), and kicks active sessions.
- **Quota & expiration enforcement:** a background watcher checks loopback `/traffic` and expiration dates every minute, automatically disabling and kicking violated users while keeping at least one active user.
- **Subscription URLs:** `GET /<key>/sub/<token>?format=base64|uri|hysteria|xray|singbox` with `Subscription-Userinfo`, `Cache-Control: no-store`, token rotation, and disable support (never emitting `insecure`/`pinSHA256` on trusted certs).
- **Port Hopping helper:** added [tools/port-hopping.sh](tools/port-hopping.sh) (`apply`/`clear`/`status`, supporting `nftables` and `iptables`), checked in `ci.yml`.
- **Fixed `SHA256SUMS` asset name:** `tools/releases.py` now uploads the asset with the exact filename `SHA256SUMS` instead of a temp filename.
- Updated `tests/test_api.py` (`test_16_users_meta_toggle_quotas_and_subscription`), `tests/install-ubuntu.sh`, `README.md`, and `README.en.md`.

## 0.8.0
- **Systemd sandboxing (`hy2-panel.service`):** added `PrivateTmp=yes`, `ProtectHome=yes`, `ProtectSystem=strict`, `ReadWritePaths`, `ProtectKernelTunables=yes`, `ProtectKernelModules=yes`, `ProtectKernelLogs=yes`, `ProtectControlGroups=yes`, `RestrictRealtime=yes`, `RestrictSUIDSGID=yes`, and `LockPersonality=yes`.
- **Release checksum verification (`SHA256SUMS`):** `tools/releases.py` now uploads a `SHA256SUMS` asset for `v0.8.0+` releases; `server.py` and the `hy2-panel-update` CLI verify SHA-256 digests of every extracted file (gracefully skipping pre-`v0.8.0` tags without the asset).
- **Strict per-request CSP nonce:** removed `'unsafe-inline'` from `script-src` and `style-src` by injecting a fresh cryptographic `nonce` into `<script>` and `<style>` on every `GET /` response.
- **Caddy conflict guard & `listen` validation:** `validate()` verifies `listen` port range (1–65535) and blocks `masquerade.listenHTTP`/`listenHTTPS` on TCP `80`/`443` while Caddy is active.
- **Safe domain change in `install.sh`:** `sudo ./install.sh --domain new-panel.example.com` now safely rotates domain TLS, updates `sni`/`public_host` and `masquerade.proxy.url`, and rolls back on failure.
- **UI & CI polish:** tightened desktop sidebar spacing so the Logout link stays visible at `1280×800`; upgraded GitHub Actions workflows to `actions/checkout@v6`.
- Updated `tests/test_api.py` (`test_15_csp_nonce_caddy_conflict_and_checksums`), `tests/install-ubuntu.sh`, `README.md`, and `README.en.md`.

## 0.7.6
- **Simplified updater UI:** removed the redundant **Update system components** (*«Обновить системные компоненты»*) button from *Panel Settings*. Upgrading to a new release still updates both the panel and all system components automatically, and legacy domain-TLS migration (*«Перейти на сертификат домена»*) remains available. Use `sudo ./install.sh` over SSH if manual repair is ever needed.
- Updated `README.md` and `README.en.md`.

## 0.7.5
- **Multi-service logs & live filter:** `GET /api/logs?unit=hysteria|tls|caddy|panel&n=...` with a strict server-side allowlist; *Logs* now adds a service selector (`Hysteria 2`, `hy2-domain-tls`, `Caddy`, `hy2-panel`), live substring filter with match count, and a Copy button.
- **Overview auto-refresh & traffic reset:** added a **5s auto-refresh** toggle (automatically stopped on tab switch and skipped when hidden), plus loopback-only `POST /api/stats/clear` and a **Reset counters** button.
- **Manual domain-TLS sync:** added `POST /api/tls/sync` (`systemctl start -- hy2-domain-tls.service`) and a **Sync TLS** button in *Overview* when domain TLS is active.
- **Domain-TLS UX polish:** `GET /api/config` now returns `managed_tls`; *Main* replaces the self-signed generator with a Caddy-managed TLS note, and *Panel Settings* disables `pinSHA256` and `insecure` automatically (updating the `SNI` placeholder to `panel.example.com`).
- Updated `README.md`, `README.en.md`, `tests/test_api.py` (`test_14_logs_units_stats_clear_and_tls_sync`), and `tests/install-ubuntu.sh`.

## 0.7.4
- **Offline QR codes in Users:** added a pure-Python QR encoder (ISO/IEC 18004, EC-L, zero external dependencies), `GET /api/qr?user=...`, and a **QR** button next to Link and Config (strict CSP compatible via `data:image/svg+xml`).
- **Optional Port Hopping (`mport`):** added `port_hopping` to *Panel Settings* (`POST /api/panel` with port-range validation) and emitted it into `hysteria2://` URIs and client configs (`hysteria`, `xray` `udphop`, `singbox` `server_ports`). Unchanged when empty.
- Updated `README.md`, `README.en.md`, `tests/test_api.py` (`test_13_qr_and_port_hopping`), and `tests/install-ubuntu.sh`.

## 0.7.3
- **Per-user client configuration files:** added `GET /api/client-config` (`?user=...&format=hysteria|xray|singbox[&download=1]`) and a **Config** (*«Конфиг»*) button in *Users* (for both `userpass` and `auth.type=password`). Preview, copy, or download ready-to-use `Hysteria 2 (.yaml)`, `v2rayN / v2rayNG (.json)`, or `sing-box (.json)` files. Trusted domain and ACME certificates never emit `insecure`, `pinSHA256`, or `allowInsecure`.
- **TLS status and user kick in Overview:** `GET /api/service` now returns `tls` (mode, expiry date, days left, and `hy2-domain-tls.timer` state); added loopback-only `POST /api/kick` and a **Kick** button in the online users table.
- **Docs & tests:** codified the `v0.7.2` architecture invariants in `AGENTS.md`; updated `README.md`, `README.en.md`, `tests/test_api.py` (`test_12_client_config_and_kick`), and `tests/install-ubuntu.sh`.

## 0.7.2
- Corrected the Caddy ACME directory directive for public HTTPS. After a rollback on 0.7.1, update the panel, then retry the domain certificate migration.
- Show a safe reason for common rollback failures. Ubuntu CI validates the production Caddyfile before substituting the test CA.

## 0.7.1
- Update managed components and migrate to domain TLS from panel settings. After upgrading from 0.6.5 or 0.7.0, choose «Перейти на сертификат домена» separately and reimport links.
- Persistent status, local TLS verification and rollback on failure.

## 0.7.0
- New public domain installs share Caddy's Let's Encrypt certificate with Hysteria, with TLS checks and hourly refresh.
- Existing servers opt in with `sudo ./install.sh --domain-tls`. Reimport client links after migration.

## 0.6.5
- Fixed `hysteria2://` link generation for self-signed certificates (`v2rayNG` / `Xray-core`): `insecure=1` is no longer forced alongside `pinSHA256` (newer `Xray-core` builds removed `allowInsecure` and reject it).
- `install.sh`, `POST /api/selfsigned`, `sync_panel_cert_pin` (`POST /api/config/reset`), and the UI certificate generator now default to `insecure=false`. Users on clients that require `insecure=1` (such as the official `hysteria` CLI or `sing-box`) can opt in via the `insecure` toggle in *Panel Settings*.
- The server-side `POST /api/test` self-test still passes `insecure: true` with `pinSHA256` to the local Go `hysteria client` binary.
- Updated `README.md`, `README.en.md`, unit tests (`tests/test_api.py`), and the Ubuntu E2E test (`tests/install-ubuntu.sh`).

## 0.6.4
- `POST /api/config/reset` (**Reset to defaults**) now automatically syncs `pin_sha256` and `insecure=true` (and empty `sni`) from the real `tls.cert` file on disk and returns the updated `panel` object.
- Added `POST /api/test` and a **Test connection** (*«Проверить подключение»*) button in *Overview* and *Main*: validates `config.yaml`, compares `pinSHA256` against the certificate file, checks `public_host`, verifies the `hysteria-server` service status, and runs a real local `hysteria client` handshake with secret-free diagnostics.
- Saving config without restarting now tracks `needsRestart` and warns when copying a `hysteria2://` link.
- Updated `README.md`, `README.en.md`, unit tests (`tests/test_api.py`, added `test_11_self_test_api`), and the Ubuntu E2E test (`tests/install-ubuntu.sh`).

## 0.6.3
- Restored the original minimal Hysteria 2 default connection settings (as in `v0.3.0`) in `server.py` (`DEFAULT_HY_CONFIG`) and `install.sh`: `listen: :443`, `tls` (`cert`/`key` without `sniGuard`), `auth.userpass`, `masquerade: proxy`, `trafficStats` — without `tls.sniGuard`, `sniff`, or `acl`. Self-signed `hysteria2://` links with `insecure=1` and `pinSHA256` from `v0.6.2` are preserved.
- Added `POST /api/config/reset` and a **Reset to defaults** (*«Сбросить к изначальным»*) button in *Main* and *YAML*: restores default connection settings while preserving existing users and `trafficStats`, backs up the previous config, and restarts the service (with automatic rollback on failure).
- Updated `README.md`, `README.en.md`, unit tests (`tests/test_api.py`, added `test_10_reset_config_to_defaults`), and the Ubuntu E2E test (`tests/install-ubuntu.sh`).

## 0.6.2
- Fixed `hysteria2://` links for self-signed certificates: links now always include `insecure=1` together with colon-free lowercase hex `pinSHA256` (no `%3A`). Hysteria 2 clients treat `pinSHA256` as an additional pin check and still fail CA verification without `insecure=1`.
- `install.sh` and the self-signed certificate generator (`POST /api/selfsigned` / `index.html`) now set `insecure=true` alongside `pin_sha256`. ACME links still omit both parameters.
- Added a real `hysteria client` handshake check to `tests/install-ubuntu.sh`, verifying the generated URI connects and appears as `online['user1'] >= 1` in `/api/stats`.

## 0.6.1
- Fixed the stuck "unsaved changes" badge: `.dirty { display: inline-flex }` overrode the browser's `[hidden]` rule, leaving the badge visible after saving. Added `[hidden] { display: none !important }`.
- Reduced wide empty side margins on large displays: removed `max-width: 980px` from `main` so the header and cards span the content pane cleanly with compact `24px` horizontal padding (`14px` on mobile).

## 0.6.0
- **Fluent Design UI:** full Fluent 2 redesign (Mica/Acrylic surfaces, left active indicator pill, Toggle Switches, dark & light themes, fixed login screen and mobile padding).
- **Hardened Hysteria 2 defaults:** added `tls.sniGuard: dns-san`, `sniff.enable: true`, and default ACL rules blocking loopback and link-local (`127.0.0.0/8`, `::1/128`, `169.254.0.0/16`, `fe80::/10`) to protect the panel, stats API, and cloud metadata.
- **Panel updater:** GitHub release check and one-click update in Panel Settings (`GET/POST /api/update` with tarball validation, compile check, backup, and auto-rollback), plus the `sudo hy2-panel-update` CLI helper.
- **README:** reworked `README.md` and `README.en.md` with clear sections for defaults, updating, options, server layout, and security.

## 0.5.1
- Masquerade page instead of empty `404`: `install.sh` creates `/var/www/masq/index.html` (`Please wait` / `RETRYING CONNECTION`) and configures Caddy to serve it on the root and all unmatched paths (everything except the secret `/<key>/`).
- Added `HY2_MASQ_DIR`; an existing `index.html` is preserved on reinstall.
- Updated `tests/install-ubuntu.sh` to verify the masquerade page on `/`, `/api/session`, and the previous key after `--rotate-path`.

## 0.5.0
- Secret URL path key for domain access (`https://<domain>/<key>/`): the root `/` and all other paths return an empty `404` to hinder scanner discovery.
- Added `--path`, `--rotate-path` and `HY2_PANEL_PATH` to `install.sh` (random 24-char key by default), key preservation on reinstall, `308` redirect for missing trailing slash, `X-Forwarded-Prefix` header forwarding in Caddy, and `0640` permissions on `/etc/caddy/Caddyfile`.
- Scoped session cookies in `server.py` to `Path=/<key>/` based on a validated trusted `X-Forwarded-Prefix`. Updated `index.html` to make API requests relative to the current path prefix.
- Expanded tests: `tests/test_api.py` covers cookie `Path` scoping and invalid prefix rejection; `tests/install-ubuntu.sh` verifies empty `404` on `/` and `/api/session`, full panel access under the secret path, key preservation on reinstall, and rotation via `--rotate-path`.

## 0.4.0
- Domain HTTPS access (`https://<domain>/`) without an SSH tunnel: `install.sh` automatically installs and configures Caddy with Let's Encrypt.
- Caddy disables HTTP/3 (`protocols h1 h2`) so UDP 443 remains free for Hysteria 2. The panel binds only to `127.0.0.1:8787` with `--trust-proxy` (enabling `Secure` session cookies).
- Added `--domain` / `--domain=`, `HY2_PANEL_DOMAIN`, `HY2_PANEL_EMAIL`, `HY2_PANEL_TLS` (`acme`/`internal`), `HY2_SKIP_CADDY`, interactive domain prompt, domain/TLS preservation on reinstall, TCP 80/443 port checks, UFW rules, and Caddy rollback on failure.
- Hardened `_client_ip()` in `server.py` to use the rightmost `X-Forwarded-For` entry from a trusted loopback proxy (prevents rate-limit IP spoofing).
- Expanded tests: `tests/test_api.py` covers `--trust-proxy` (`Secure` cookie and `X-Forwarded-For`), and `tests/install-ubuntu.sh` verifies real domain HTTPS access through Caddy on Ubuntu 24.04.

## 0.3.1
- Security hardening: `config_path`, `service` and `binary` are now read-only in the web API (configured via `--config`/`--service`/`--binary` flags or `panel.json`), added validation for `public_host`/`sni`/`pin_sha256`/`cn`, systemd unit validation with `--`, server-side session revocation on logout, `--secure-cookie` and `--trust-proxy` options, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, tighter CSP, `15s` socket timeout, `Content-Length` limits, atomic writes without TOCTOU windows, and loopback-only stats API (SSRF/redirect protection).
- Self-signed certificates now include `subjectAltName` and use `pinSHA256` without `insecure=1`; ACME links omit `pinSHA256`/`insecure`.
- Reliability and UI: thread-safe writes, unique chronologically sorted backup names (last 30 kept), stricter `validate()`, automatic `config.yaml` rollback on failed restart, IPv6 bracketing in URIs, cleanup of orphaned YAML sections on mode switch, link button for `auth.type=password`, Refresh button and wrapped action row in Overview, and `online.error` handling.
- Installer `install.sh`: added `HY2_STATS_PORT`, `HY2_INSTALLER_SHA256`, `-h/--help`, `--listen=` parsing, IPv6 UDP check, `HY2_HOST`/`api.ipify.org` validation, `masquerade.proxy.url` fix for `www.`/subdomains, `done_ok=1` before `ufw allow`, `network-online.target`, and `shellcheck` SC1007 fix.
- Tests and CI: expanded `tests/test_api.py` (7 tests) and Ubuntu 24.04 E2E `tests/install-ubuntu.sh` (SAN, HTML headers, URI, logs, read-only `/api/panel`, live save + restart, backups, logout revocation), added `shellcheck` to CI, switched `releases.yml` to `actions/checkout@v4`, and used `mktemp --suffix=.js`.

Verified in a live browser (8/8 checks, 0 console errors) and on Ubuntu 24.04 in CI.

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
