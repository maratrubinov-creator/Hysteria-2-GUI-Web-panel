# Hy2 Panel

**Русский** · [English](README.en.md)

Лёгкая веб-панель для сервера [Hysteria 2](https://v2.hysteria.network/): все параметры серверного конфига настраиваются в формах, без ручной правки YAML. Один файл на Python (`server.py`, зависимость только PyYAML) и один `index.html`.

**Актуальная версия:** [v0.5.1](https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/releases/tag/v0.5.1) (ранняя версия).

## Возможности

- **Скрытый доступ по домену с автоматическим HTTPS и маскировкой:** `install.sh` ставит Caddy (Let's Encrypt), генерирует случайный ключ пути и открывает панель только по `https://<домен>/<ключ>/`. Корень `/` и все остальные пути отдают страницу-заглушку из `/var/www/masq/index.html` (`Please wait` / `RETRYING CONNECTION`). HTTP/3 в Caddy отключён (`protocols h1 h2`), чтобы порт **UDP 443** оставался свободным для Hysteria 2.
- **Все параметры сервера:** адрес прослушивания, свой сертификат или ACME (http, tls, dns), обфускация Salamander, QUIC, ограничения скорости, `speedTest`, `disableUDP`, авторизация (`password`, `userpass`, `http`, `command`), DNS-резолвер, sniff, ACL, outbounds (`direct`, `socks5`, `http`), маскировка (`proxy`, `file`, `string`), статистика трафика.
- **Пользователи:** добавление, генерация паролей, копирование ссылки `hysteria2://` (в том числе для режима `auth.type=password`).
- **Обзор:** статус службы, старт, стоп, рестарт, автозапуск, онлайн и трафик по пользователям, кнопка обновления.
- **YAML:** предпросмотр, ручная правка, очистка устаревших секций при смене режимов, резервная копия при каждом сохранении (хранятся последние 30) и автооткат при неудачном рестарте.
- **Логи и сертификаты:** просмотр `journalctl`, генерация самоподписанного сертификата с `subjectAltName` и отпечатком `pinSHA256` для ссылок (без `insecure=1`).

## Быстрая установка

Потребуются Debian или Ubuntu с systemd, Git и домен, чья DNS A-запись указывает на IP сервера. На межсетевом экране сервера и провайдера должны быть открыты **TCP 80/443** (Caddy и Let's Encrypt) и **UDP 443** (Hysteria 2).

```bash
apt update && apt install -y git && git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git && cd Hysteria-2-GUI-Web-panel && ./install.sh
```

Во время установки скрипт сам спросит домен (если вы заходите не под `root`, добавьте `sudo` перед `apt` и `./install.sh`). Для неинтерактивной установки передайте `--domain panel.example.com`.

После установки сохраните выведенные в терминал данные:
- **Ссылка на панель:** `https://panel.example.com/<случайный-ключ>/`
- **Пароль администратора** (в `journalctl` не записывается)
- **Первый пользователь Hysteria 2:** `user1` (ссылка подключения доступна в разделе «Пользователи»)

> **Важно:** корень домена (`https://panel.example.com/`) и любые другие пути отдают страницу маскировки `/var/www/masq/index.html`. Обращение без конечного слэша (`/<ключ>`) перенаправляется `308` на `/<ключ>/`. Пока работает Caddy, не включайте в конфиге Hysteria `masquerade.listenHTTP`/`listenHTTPS` на TCP 80/443.

## Управление и обслуживание

```bash
# Обновление (домен, ключ пути, режим TLS, страница маскировки, пароль и конфиг Hysteria сохраняются)
git pull --ff-only && sudo ./install.sh

# Смена секретного ключа пути (старый адрес сразу начнёт отдавать страницу маскировки)
sudo env HY2_SKIP_SERVER=1 ./install.sh --rotate-path

# Задание своего ключа пути (8–64 символа: латиница, цифры, _ или -)
sudo env HY2_SKIP_SERVER=1 ./install.sh --path my_custom_key_123

# Смена домена панели
sudo env HY2_SKIP_SERVER=1 ./install.sh --domain new-panel.example.com

# Сброс пароля администратора (действующие сеансы завершаются)
sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password
```

- **Своя страница маскировки:** замените `/var/www/masq/index.html` — при повторном запуске `install.sh` существующий файл сохраняется.
- **Откат при сбое:** при ошибке установки/обновления `install.sh` пытается восстановить заменённые файлы и состояние служб (`hy2-panel`, `hysteria-server`, `caddy`). Пакеты, бинарный файл, служебная учётная запись и файлы служб официального установщика могут остаться — храните отдельную резервную копию.
- **Готовый конфиг Hysteria:** существующий непустой `config.yaml` сохраняется. Если бинарного файла нет, восстановите его отдельно. Для нестандартной службы Hysteria или обновления одной панели используйте `HY2_SKIP_SERVER=1`.

## Параметры `install.sh`

### Флаги

| Флаг | Назначение |
| --- | --- |
| `--domain <домен>` / `--domain=<домен>` | Домен для веб-панели (если не указан в TTY — запрашивается) |
| `--path <ключ>` / `--path=<ключ>` | Свой ключ пути URL (8–64 символа `[A-Za-z0-9_-]`) |
| `--rotate-path` | Сгенерировать новый случайный ключ пути |
| `--reset-password` | Сбросить пароль администратора и завершить сеансы |
| `-h`, `--help` | Показать справку |

### Переменные окружения (`sudo env ... ./install.sh`)

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `HY2_PANEL_DOMAIN` | — | Домен панели (альтернатива `--domain`) |
| `HY2_PANEL_PATH` | случайный (24 hex) | Ключ пути URL (альтернатива `--path`) |
| `HY2_MASQ_DIR` | `/var/www/masq` | Каталог страницы маскировки |
| `HY2_PANEL_EMAIL` | — | Email для уведомлений Let's Encrypt |
| `HY2_PANEL_TLS` | `acme` | `acme` (Let's Encrypt) или `internal` (локальный CA Caddy для тестов) |
| `HY2_SKIP_CADDY` | `0` | `1` — не ставить и не настраивать Caddy (свой HTTPS-прокси) |
| `HY2_SKIP_SERVER` | `0` | `1` — установка/обновление только панели |
| `HY2_PORT` | `443` | UDP-порт Hysteria 2 |
| `HY2_STATS_PORT` | `9999` | TCP-порт API статистики на `127.0.0.1` |
| `HY2_SNI` | `bing.com` | SNI самоподписанного сертификата Hysteria |
| `HY2_HOST` | автоопределение | Внешний адрес сервера для ссылок `hysteria2://` |
| `HY2_INSTALLER_SHA256` | — | Опциональная проверка SHA-256 скрипта `get.hy2.sh` |

## Файлы и службы на сервере

| Путь | Служба / Назначение | Порты / Права |
| --- | --- | --- |
| `/opt/hy2-panel/` | `hy2-panel.service` (`server.py`, `index.html`) | `127.0.0.1:8787` (TCP, `--trust-proxy`) |
| `/etc/hy2-panel/` | `panel.json` и `backups/` (последние 30 копий) | `0600` / `0700` |
| `/etc/hysteria/` | `hysteria-server.service` (`config.yaml`, `server.crt`, `server.key`) | UDP `443`, статистика `127.0.0.1:9999`; ключ и конфиг `0640` (группа службы) |
| `/etc/caddy/Caddyfile` | `caddy.service` (HTTPS-прокси, HTTP/3 отключён) | TCP `80`, `443`; `0640` (группа Caddy) |
| `/var/www/masq/index.html` | Статическая страница маскировки | `0644` |

## Безопасность

- HTTPS по домену через Caddy (автоматический Let's Encrypt) + секретный ключ пути; остальные URL отдают страницу маскировки, а `/etc/caddy/Caddyfile` защищён правами `0640`.
- Пароль хранится как PBKDF2-SHA256 (200 000 итераций); подписанная cookie `HttpOnly; SameSite=Strict; Secure; Path=/<ключ>/` с серверным отзывом при выходе.
- Ограничение попыток входа по реальному IP клиента (правый адрес `X-Forwarded-For` от доверенного loopback-прокси), проверка `Content-Type` против CSRF, заголовки `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` и CSP.
- Атомарная запись конфигов, ключей и `panel.json` без окна TOCTOU; лимиты `Content-Length`, таймаут сокета `15s`.
- API статистики работает только на loopback (`127.0.0.1`/`[::1]`) без редиректов и системных прокси.
- `config_path`, `service` и `binary` доступны в веб-интерфейсе **только для чтения** — задаются флагами запуска или в `panel.json`.

## Ручной запуск и разработка

```bash
python3 server.py --listen 127.0.0.1:8787 --data ./data --config ./config.yaml \
  [--service hysteria-server.service] [--binary hysteria] [--secure-cookie] [--trust-proxy]
```

Локальные проверки:

```bash
pip install "pyyaml>=6.0,<7"
python3 -m py_compile server.py tools/releases.py
python3 -m unittest discover -s tests -v
bash -n install.sh tools/release.sh tests/install-ubuntu.sh
shellcheck -S warning install.sh tools/release.sh tests/install-ubuntu.sh
```

История версий: [CHANGELOG.md](CHANGELOG.md). Лицензия: MIT.
