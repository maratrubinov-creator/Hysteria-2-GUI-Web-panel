<div align="center">

# Hy2 Panel

**Лёгкая и защищённая веб-панель в стиле Fluent 2 Design для сервера [Hysteria 2](https://v2.hysteria.network/)**

<p>
  <strong>Русский</strong> · <a href="README.en.md">English</a>
</p>

<p>
  <a href="https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/releases/latest"><img src="https://img.shields.io/github/v/release/maratrubinov-creator/Hysteria-2-GUI-Web-panel?style=flat-square&label=release&color=0078d4" alt="Release"></a>
  <a href="https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/maratrubinov-creator/Hysteria-2-GUI-Web-panel/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.8%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/deps-PyYAML%20only-2ea44f?style=flat-square" alt="PyYAML only">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="License: MIT"></a>
</p>

<p>
  <a href="#быстрая-установка">Быстрая установка</a> ·
  <a href="#скриншоты">Скриншоты</a> ·
  <a href="#возможности">Возможности</a> ·
  <a href="#архитектура">Архитектура</a> ·
  <a href="#обновление-и-обслуживание">Обновление</a> ·
  <a href="#безопасность">Безопасность</a>
</p>

<br>

<img src="docs/screenshots/overview-dark.png" alt="Hy2 Panel — Обзор (тёмная тема)" width="90%">

</div>

---

## Зачем Hy2 Panel

Один `server.py` (только `PyYAML`) и один `index.html` без сборщиков, Node.js и баз данных. Вся конфигурация Hysteria 2, пользователи, QR-коды, бэкапы и сертификаты управляются из браузера в **4 дизайн-системах** (**Fluent 2 Design** по умолчанию, **Fluent M365**, **Carbon**, **Atlassian**) с единой верхней шапкой на десктопе, обычной плотностью, темой (**Авто / Светлая / Тёмная**) и языком (**RU / EN**).

- **Единый доверенный TLS из коробки:** Caddy автоматически получает сертификат Let's Encrypt по TCP `443` и передаёт его Hysteria 2 (UDP `443`) через `sync_tls.py` и `hy2-domain-tls.timer`. Ссылки и конфиги работают без `insecure` и `pinSHA256` в **v2rayN**, **v2rayNG**, **sing-box** и официальном **Hysteria 2 CLI**.
- **Скрытый вход:** панель доступна только по случайному секретному пути `https://<ваш-домен>/<ключ>/`, а корень и любые другие URL отдают страницу маскировки из `/var/www/masq/index.html`.
- **Эксплуатационная надёжность:** автооткат при сбое рестарта, песочница systemd, строгий CSP с `nonce`, проверка `SHA256SUMS` при обновлениях и реальный E2E-прогон на Ubuntu 24.04 в GitHub Actions.

---

## Скриншоты

Архивные снимки 1.7.3. В текущем интерфейсе используется обычная плотность, а управление квотами и подписками доступно через API. На узких экранах действия расположены под полями пользователя.

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/overview-dark.png" alt="Обзор (тёмная тема)">
      <br><sub><b>Обзор (Dark)</b> — единая верхняя шапка, 4 KPI, здоровье сервера, SVG-график трафика и TLS домена</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/users-light.png" alt="Пользователи (светлая тема)">
      <br><sub><b>Пользователи (Light)</b> · 1.7.3</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/logs-dark.png" alt="Логи (тёмная тема)">
      <br><sub><b>Логи (Dark)</b> — тёмный терминал с подсветкой уровней, выбор службы и фильтр</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/settings-light.png" alt="Настройки панели (светлая тема)">
      <br><sub><b>Настройки (Light)</b> · 1.7.3</sub>
    </td>
  </tr>
</table>

---

## Быстрая установка

Потребуется чистый сервер **Debian / Ubuntu** с `systemd`, домен с A-записью на IP сервера (включая AAAA, если задана) и открытые порты **TCP 80/443** (Caddy + Let's Encrypt) и **UDP 443** (Hysteria 2).

```bash
apt update && apt install -y git && git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git && cd Hysteria-2-GUI-Web-panel && ./install.sh
```

*(Если заходите не под `root`, добавьте `sudo` перед `apt` и `./install.sh`.)*

Скрипт интерактивно спросит домен, установит Hysteria 2 и Caddy, выпустит сертификат и выведет:
- **Адрес панели:** `https://<ваш-домен>/<случайный-ключ>/`
- **Пароль администратора** (в `journalctl` не записывается)
- **Первого пользователя:** `user1` (ссылка `hysteria2://`, QR-код и конфиги — в разделе *«Пользователи»*)

> Корень домена (`https://<ваш-домен>/`) и любые другие пути отдают страницу маскировки (`Please wait` / `RETRYING CONNECTION`). Пока работает Caddy, не включайте в Hysteria `masquerade.listenHTTP`/`listenHTTPS` на TCP `80`/`443` (валидатор панели заблокирует такой конфликт автоматически).

---

## Архитектура

```mermaid
flowchart LR
    C["Клиенты Hysteria 2<br/>v2rayN · v2rayNG · sing-box"] -->|"UDP 443"| H["hysteria-server<br/>config.yaml"]
    A["Браузер администратора"] -->|"TCP 443 · HTTPS h1/h2<br/>/секретный-ключ/"| P["Caddy<br/>Let's Encrypt"]
    S["Посторонний трафик"] -->|"TCP 443 · любые пути"| P
    P -->|"проксирует /ключ/*"| W["hy2-panel<br/>127.0.0.1:8787"]
    P -->|"остальные URL"| M["/var/www/masq<br/>маскировка"]
    P -.->|"ежечасно · sync_tls.py<br/>hy2-domain-tls.timer"| H
    W -->|"loopback API<br/>127.0.0.1:9999"| H
```

---

## Возможности

| Раздел | Что умеет |
| --- | --- |
| **Интерфейс** | **4 дизайн-системы** (**Fluent 2** по умолчанию, **Fluent M365**, **Carbon**, **Atlassian** с горизонтальным меню), единая верхняя шапка на десктопе, обычная плотность, темы **Авто / Светлая / Тёмная**, перевод **RU / EN**, мобильный drawer, **`Ctrl+K`** и **`Ctrl+S`** |
| **Обзор** | 4 KPI-карточки, живая скорость `↑/↓` (5 с), **SVG-график трафика** (`24 ч / 7 д`), срок TLS и `hy2-domain-tls.timer`, кнопка «Синхронизировать TLS», сброс счётчиков, кик сессий, самодиагностика (`POST /api/test`). Панель запрашивает трафик и число подключений параллельно. При отказе одного источника она ждёт до 4,5 секунды и показывает доступные данные. |
| **Пользователи** | Автоприменение, скрытые пароли, заметки, QR-коды и ссылки. При удалении последнего активного пользователя Hysteria останавливается. Управление квотами, сроками и подписками доступно через API. |
| **Клиенты** | Ссылки `hysteria2://`, карточка **«Поделиться доступом»**, офлайн **QR-коды**, конфиги (`Hysteria 2 .yaml`, `v2rayN/v2rayNG .json`, `sing-box .json`) и **подписки** (`/<ключ>/sub/<токен>?format=base64\|uri\|hysteria\|xray\|singbox`) |
| **Port Hopping** | Опциональный `mport` в «Настройках панели» + **живой статус правил** `nftables` / `iptables` (`GET /api/port-hopping/status`) и готовые команды `tools/port-hopping.sh` |
| **Hysteria 2** | Все параметры сервера без ручного YAML: TLS/ACME, Salamander, QUIC, BBR/Brutal, авторизация, DNS-резолвер, Sniff, **готовые шаблоны ACL**, Outbounds, маскировка, статистика |
| **Логи и YAML** | Просмотр `journalctl` для **4 служб** (`Hysteria 2`, `hy2-domain-tls`, `Caddy`, `hy2-panel`) с живым фильтром и копированием; предпросмотр, **построчный diff и отмена правок**, ручная правка и 30 локальных бэкапов |
| **Защита и алерты** | **2FA (TOTP RFC 6238)** с офлайн QR, **журнал аудита** (150 событий без секретов), зашифрованный снимок **`.hy2bak`** (`AES-256-CBC + PBKDF2 + HMAC-SHA256`); опциональные **Telegram-уведомления** (падение службы, TLS, таймер, блокировка входа, автоотключение по квоте) |
| **Обновления** | В один клик из веб-панели или через `sudo hy2-panel-update`, с проверкой `SHA256SUMS` и автоматическим откатом при сбое |

---

## Настройки Hysteria 2 по умолчанию

| Параметр | Значение | Назначение |
| --- | --- | --- |
| `listen` | `:443` (UDP) | Стандартный порт HTTP/3 / QUIC |
| `tls` | `caddy-tls/current/chain.crt` + `server.key` | Единый доверенный сертификат Let's Encrypt от Caddy |
| `auth.type` | `userpass` (`user1`) | Отдельные учётные записи со случайным паролем |
| `masquerade` | `proxy` (`https://<SNI>`, `rewriteHost: true`) | Маскирует HTTP/3-запросы на UDP `443` под обычный сайт |
| `trafficStats` | `127.0.0.1:9999` + случайный `secret` | API статистики и онлайна только на loopback |

### Профили протокола

В разделе **Основное**, **QUIC** или **Скорость** нажмите **Выбрать профиль**. После ручных изменений вернуться к любому из двух профилей можно там же. Откройте **Изменения**, затем нажмите **Сохранить и применить**. До сохранения кнопка **Отменить** вернёт всю сохранённую конфигурацию. При сохранении будут записаны и другие изменения формы.

- **Базовые · Hysteria 2** убирают переопределения транспорта. Установленное ядро использует [штатные настройки](https://v2.hysteria.network/docs/advanced/Full-Server-Config/). Клиент может запросить скорость для Brutal.
- **Рекомендуемые · Hy2 Panel** добавляют `ignoreClientBandwidth: true`. Подходит для переменной скорости канала, когда желательна автоматическая регулировка без заданной клиентом скорости. На сервере по умолчанию используется BBR. Рост скорости не гарантирован.

Оба варианта сбрасывают разделы `quic`, `congestion`, `bandwidth`, а также настройки `ignoreClientBandwidth`, `speedTest`, `disableUDP` и `udpIdleTimeout`. Ограничения скорости снимаются, пересылка UDP включается. Порт, TLS, пользователи, DNS, правила доступа, маршруты и статистика сохраняются. Установка обновления сама по себе профиль не меняет.

**Полный сброс** в разделах *Основное* и *YAML* заменяет весь конфиг по шаблону и сразу применяет его. Если меняете только протокол, используйте **Выбрать профиль**.

### Совместимость и обновление

- При переходе с `0.6.5` / `0.7.0` сначала обновите панель, затем в *Настройках панели* отдельно подтвердите **«Перейти на сертификат домена»** (или через терминал `sudo ./install.sh --domain-tls`) и переимпортируйте новые ссылки на всех устройствах.
- Для старого самоподписанного режима в ссылки по умолчанию добавляется только `pinSHA256` без `insecure=1` (для совместимости с `v2rayNG` / `Xray-core`).

---

## Обновление и обслуживание

С версии 1.7.8 перед запуском панель сверяет незавершённую запись YAML с данными пользователей. При конфликте с ручными правками она останавливает запуск. Сохраните копию каталога панели, текущий YAML и журнал `config-transaction.json` в закрытом месте. До устранения конфликта не удаляйте журнал и не понижайте версию. [Восстановление](PROJECT_STATE.md).

Внешний перезапуск Hysteria определяется по смене InvocationID в systemd между опросами. Трафик после последней выборки перед остановкой может быть потерян.

```bash
# Обновление через CLI (или в один клик в «Настройках панели»)
sudo hy2-panel-update
# Возврат с 1.8.0 на 1.7.8. Данные пользователей восстанавливаются отдельно.
sudo hy2-panel-update --tag v1.7.8

# Сменить секретный ключ пути (старый URL сразу начнёт отдавать маскировку)
sudo env HY2_SKIP_SERVER=1 ./install.sh --rotate-path

# Задать свой ключ пути (8–64 символа: латиница, цифры, _ или -)
sudo env HY2_SKIP_SERVER=1 ./install.sh --path my_custom_key_123

# Сменить домен панели (и перенести сертификат Hysteria на новый домен)
sudo ./install.sh --domain new-panel.example.com

# Сбросить пароль администратора (завершает все текущие сеансы)
sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password

# Настроить / проверить / удалить правила Port Hopping (nftables или iptables)
sudo ./tools/port-hopping.sh apply 20000-50000 443
sudo ./tools/port-hopping.sh status
sudo ./tools/port-hopping.sh clear
```

При сбое обновления или установки автоматически восстанавливаются заменённые файлы и состояние служб (`hy2-panel`, `hysteria-server`, `caddy`). Заменить страницу маскировки можно в `/var/www/masq/index.html` — при обновлениях она не перезаписывается.

<details>
<summary><strong>Параметры и переменные окружения <code>install.sh</code></strong></summary>

<br>

| Флаг | Назначение |
| --- | --- |
| `--domain <домен>` | Домен для веб-панели (если не задан в TTY — запрашивается) |
| `--domain-tls` | Перевести существующую Hysteria с `server.crt` на сертификат домена |
| `--path <ключ>` | Свой ключ пути URL (8–64 символа `[A-Za-z0-9_-]`) |
| `--rotate-path` | Сгенерировать новый случайный ключ пути |
| `--reset-password` | Сбросить пароль администратора и завершить сеансы |
| `-h`, `--help` | Показать справку |

| Переменная (`sudo env ...`) | По умолчанию | Назначение |
| --- | --- | --- |
| `HY2_PANEL_DOMAIN` | — | Домен панели |
| `HY2_PANEL_PATH` | случайный (24 hex) | Ключ пути URL |
| `HY2_MASQ_DIR` | `/var/www/masq` | Каталог страницы маскировки |
| `HY2_PANEL_EMAIL` | — | Email для Let's Encrypt |
| `HY2_PANEL_TLS` | `acme` | `acme` (Let's Encrypt) или `internal` (локальный CA Caddy) |
| `HY2_SKIP_CADDY` | `0` | `1` — свой HTTPS-прокси (не ставить Caddy) |
| `HY2_SKIP_SERVER` | `0` | `1` — установка/обновление только панели |
| `HY2_PORT` | `443` | UDP-порт Hysteria 2 |
| `HY2_STATS_PORT` | `9999` | TCP-порт API статистики на `127.0.0.1` |
| `HY2_SELF_SIGNED` | `0` | `1` для прежнего режима при чистой установке |
| `HY2_SNI` | `bing.com` | SNI самоподписанного сертификата Hysteria |
| `HY2_HOST` | домен или автоопределение | Внешний адрес для клиентских ссылок |
| `HY2_INSTALLER_SHA256` | — | Проверка SHA-256 скрипта `get.hy2.sh` |

</details>

<details>
<summary><strong>Структура на сервере</strong></summary>

<br>

| Путь | Служба / Назначение | Порты / Права |
| --- | --- | --- |
| `/opt/hy2-panel/` | `hy2-panel.service` (`server.py`, `index.html`, `sync_tls.py`) | `127.0.0.1:8787` (`--trust-proxy`) |
| `/usr/local/bin/hy2-panel-update` | CLI-утилита обновления с проверкой `SHA256SUMS` | `0755` |
| `/etc/hy2-panel/` | `panel.json`, `backups/` (30 копий), `update-backup/` | `0600` / `0700` |
| `/etc/hysteria/` | `hysteria-server.service` (`config.yaml`, `caddy-tls/current/`) | UDP `443`, `127.0.0.1:9999`; `0640` |
| `/etc/caddy/Caddyfile` | `caddy.service` (HTTPS-прокси, `protocols h1 h2`) | TCP `80`, `443`; `0640` |
| `/var/www/masq/index.html` | Страница маскировки | `0644` |

</details>

---

## Безопасность

- **Изоляция и скрытность:** HTTPS через Caddy (Let's Encrypt) + случайный ключ пути + страница маскировки на всех остальных URL; `/etc/caddy/Caddyfile` закрыт правами `0640`.
- **Песочница systemd (`hy2-panel.service`):** `PrivateTmp=yes`, `ProtectHome=yes`, `ProtectSystem=strict`, `ReadWritePaths`, `ProtectKernelTunables/Modules/Logs`, `ProtectControlGroups`, `RestrictRealtime`, `RestrictSUIDSGID`, `LockPersonality`.
- **Целостность и криптография:** проверка `SHA256SUMS` при веб- и CLI-обновлениях; PBKDF2-SHA256 (200 000 итераций) для пароля панели; снимки `.hy2bak` (`AES-256-CBC` + `PBKDF2` + Encrypt-then-MAC `HMAC-SHA256`).
- **Веб-защита:** подписанная cookie `HttpOnly; SameSite=Strict; Secure; Path=/<ключ>/` с серверным отзывом, rate limit по правому IP `X-Forwarded-For`, CSRF-проверка `Content-Type`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, строгий CSP с per-request `nonce`.
- **Защита от SSRF и конфликтов:** loopback-only API статистики без редиректов и прокси; поля `config_path`, `service`, `binary` в UI только для чтения; запрет занять TCP `80`/`443` через `masquerade.listenHTTP`/`listenHTTPS` при активном Caddy.

---

## Разработка и проверки

[Архитектура](ARCHITECTURE.md) · [Состояние и восстановление](PROJECT_STATE.md) · [План](ROADMAP.md)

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
  <sub><a href="CHANGELOG.md">История версий (CHANGELOG)</a> · <a href="AGENTS.md">Заметки для разработчиков</a> · Лицензия <a href="LICENSE">MIT</a></sub>
</div>
