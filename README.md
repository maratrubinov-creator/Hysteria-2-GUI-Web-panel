# Hy2 Panel

**Русский** · [English](README.en.md)

[![Release](https://img.shields.io/github/v/release/maratrubinov-creator/Hysteria-2-GUI-Web-panel?label=release)](https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Современная веб-панель в стиле **Fluent Design** для сервера [Hysteria 2](https://v2.hysteria.network/): все параметры настраиваются через формы без ручной правки YAML. Минимум зависимостей — один `server.py` (только PyYAML) и один `index.html`.

---

## Быстрая установка

Потребуется чистый сервер **Debian / Ubuntu** с `systemd`, домен с A-записью на IP сервера и открытые порты **TCP 80/443** (Caddy + Let's Encrypt) и **UDP 443** (Hysteria 2).

```bash
apt update && apt install -y git && git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git && cd Hysteria-2-GUI-Web-panel && ./install.sh
```

*(Если заходите не под `root`, добавьте `sudo` перед `apt` и `./install.sh`.)*

Во время установки скрипт сам спросит домен, автоматически установит Hysteria 2 и Caddy, выпустит сертификаты и выведет:
- **Ссылку на панель:** `https://<ваш-домен>/<случайный-ключ>/`
- **Пароль администратора** (в `journalctl` не записывается)
- **Первого пользователя Hysteria 2:** `user1` (ссылка `hysteria2://` доступна в разделе «Пользователи»)

> Корень домена (`https://<ваш-домен>/`) и любые другие пути отдают страницу маскировки из `/var/www/masq/index.html` (`Please wait` / `RETRYING CONNECTION`). Пока работает Caddy, не включайте в Hysteria `masquerade.listenHTTP`/`listenHTTPS` на TCP 80/443.

---

## Возможности

- **Интерфейс Fluent Design (RU / EN):** тёмная и светлая темы (`prefers-color-scheme`), переключение языка **RU / EN** (запоминается в браузере), Mica/Acrylic-поверхности, переключатели Fluent Toggle Switch, адаптивная вёрстка и корректные отступы на всех экранах (включая страницу входа).
- **Зашифрованный снимок и перенос сервера:** экспорт и импорт `config.yaml`, настроек ссылок и метаданных пользователей в файл `.hy2bak` (`AES-256-CBC + PBKDF2-HMAC-SHA256 + HMAC-SHA256`) без перезаписи пароля панели и секрета сессий.
- **Уведомления Telegram (опционально):** оповещения о падении `hysteria-server`, скором истечении TLS и сбое `hy2-domain-tls.timer` с защитой от спама (cooldown 12 ч); токен бота не возвращается через API.
- **Скрытый доступ по домену:** автоматический HTTPS через Caddy (Let's Encrypt) с отключённым HTTP/3 (`protocols h1 h2` — UDP 443 остаётся свободным для Hysteria 2), секретный ключ пути и страница маскировки на всех остальных URL.
- **Полное управление Hysteria 2:** адрес, TLS/ACME (http, tls, dns), Salamander, QUIC, скорость/BBR/Brutal, авторизация (`password`, `userpass`, `http`, `command`), DNS-резолвер, sniff, ACL, outbounds (`direct`, `socks5`, `http`), маскировка, статистика.
- **Пользователи, ссылки, QR, конфиги и подписки:** поиск по имени и заметке, генерация паролей, временное отключение/включение с сохранением пароля, опциональные **квоты трафика (ГБ)** и **срок действия** с автоматическим отключением, копирование `hysteria2://` (включая `auth.type=password`), встроенный офлайн **QR-код** (`GET /api/qr`), готовые файлы конфигурации (`Hysteria 2 .yaml`, `v2rayN / v2rayNG .json`, `sing-box .json`) и **ссылки-подписки** (`/<ключ>/sub/<токен>?format=base64|uri|hysteria|xray|singbox`) без `insecure` и `pinSHA256` на доверенном сертификате домена.
- **Опциональный Port Hopping (`mport`):** задаётся в «Настройках панели» и автоматически добавляется в ссылки и все клиентские конфиги (при пустом значении не используется); для настройки правил фаервола есть `sudo ./tools/port-hopping.sh apply 20000-50000 443` (`nftables` / `iptables`, `clear`, `status`).
- **Мониторинг, логи и управление сессиями:** в разделе «Обзор» отображаются срок действия сертификата TLS, статус `hy2-domain-tls.timer`, кнопка ручной синхронизации сертификата домена (**«Синхронизировать TLS»**), переключатель **«Автообновление (5 с)»**, сброс счётчиков трафика (**«Сбросить счётчики»**) и кнопка **«Кик»** для отключения активных сессий. В разделе «Логи» можно переключать службу (`Hysteria 2`, `hy2-domain-tls`, `Caddy`, `hy2-panel`), фильтровать строки и копировать вывод.
- **Обновление панели в один клик:** проверка новых релизов GitHub и обновление прямо из «Настроек панели» или командой `sudo hy2-panel-update` (с проверкой архива и автоматическим откатом при сбое).
- **Надёжность:** предпросмотр и ручная правка YAML, очистка неактивных секций при смене режимов, последние 30 бэкапов, автооткат `config.yaml` при неудачном рестарте службы, просмотр логов `journalctl`.
- **Сертификаты:** генерация самоподписанного EC-сертификата с `subjectAltName` и отпечатком `pinSHA256` (в ссылку подставляется `pinSHA256` без двоеточий и без `insecure=1` для совместимости с `v2rayNG` / `Xray-core`).

---

## Настройки Hysteria 2 по умолчанию

На чистом сервере панель и Hysteria используют один домен. Запись DNS должна указывать прямо на VPS, включая AAAA, если она есть. Caddy получает сертификат Let's Encrypt по TCP. Hysteria принимает подключения по UDP. В новых ссылках SNI совпадает с доменом, параметры `insecure` и `pinSHA256` отсутствуют.

Для перехода с 0.6.5 или 0.7.0 обновите панель до 0.7.1 или новее. В настройках выберите «Перейти на сертификат домена». Через терминал доступна команда `sudo ./install.sh --domain-tls`. Поддерживаются штатные пути `server.crt` и `server.key`, тот же домен и стандартное хранилище системного Caddy. Перед переходом сделайте снимок VPS для отката. Служба перезапустится. Пользователи и порт сохранятся, прежний YAML попадёт в резервные копии. Скопируйте новые ссылки из «Пользователей» и повторно импортируйте их на всех устройствах. Обычное обновление панели не меняет действующий TLS.

Установщик ждёт выпуска до 180 секунд. Таймер `hy2-domain-tls.timer` каждый час проверяет цепочку, имя и соответствие ключа. При ошибке остаётся предыдущая пара. Диагностика — `sudo journalctl -u hy2-domain-tls.service -u caddy -n 40`. Локальная проверка не проверяет внешний UDP.

| Параметр | Значение | Зачем |
| --- | --- | --- |
| `listen` | `:443` (UDP) | Стандартный порт HTTP/3 / QUIC |
| `tls` | `caddy-tls/current/chain.crt` + `server.key` | Let's Encrypt |
| `auth.type` | `userpass` (`user1`) | Отдельные учётные записи со случайным паролем |
| `masquerade` | `proxy` (`https://<SNI>`, `rewriteHost: true`) | Маскирует HTTP/3-запросы на UDP 443 под обычный сайт |
| `trafficStats` | `127.0.0.1:9999` + случайный `secret` | Включает статистику трафика и онлайна только на loopback |

Вернуть эти настройки в любой момент можно кнопкой **«Сбросить к изначальным»** в разделах *Основное* или *YAML* (`POST /api/config/reset`): пользователи и настройки `trafficStats` сохраняются, для самоподписанного сертификата `pinSHA256` автоматически синхронизируется с реальным сертификатом (с `insecure=false`), текущий `config.yaml` уходит в резервную копию, а служба перезапускается (с автооткатом при сбое).

Проверить работоспособность прямо из панели можно кнопкой **«Проверить подключение»** в разделах *Обзор* или *Основное* (`POST /api/test`): проверяет `config.yaml`, сертификат домена или совпадение `pinSHA256` с сертификатом, заполнение адреса сервера, статус службы и реальное локальное подключение `hysteria client` (без вывода паролей).

В клиентские ссылки при самоподписанном сертификате по умолчанию подставляется только `pinSHA256` (64 hex-символа без двоеточий) **без** `insecure=1` — это необходимо для `v2rayNG` / `Xray-core` (где `allowInsecure` удалён). Если ваш клиент (например, официальный `hysteria` CLI или `sing-box`) требует `insecure=1`, включите переключатель `insecure` в *Настройках панели*.

---

## Обновление панели

На штатной установке с Caddy и systemd обновление через веб-интерфейс с версии 0.7.1 устанавливает файлы панели, её службу, конфигурацию Caddy, CLI и компоненты синхронизации TLS. Бинарные файлы Hysteria и Caddy не заменяются. При нестандартных путях или собственном TLS доступно обновление только файлов панели.

В версиях 0.6.5 и 0.7.0 первый шаг обновляет только панель. Вернитесь в «Настройки панели» и отдельно подтвердите переход на сертификат домена. При обновлении до новой версии панель и системные компоненты обновляются автоматически; для ручного восстановления при необходимости используйте `sudo ./install.sh`. Требуется доступ к GitHub. Результат сохраняется после перезапуска. При ошибке установки выполняется откат файлов и служб. Если откат не завершился, потребуется SSH или восстановление снимка.

1. **Из веб-интерфейса:** откройте *Настройки панели → Обновление панели* → **«Проверить обновления»** → **«Обновить до vX.Y.Z»**. Панель проверит архив, сохранит резервную копию, обновит файлы и перезапустится (с автооткатом, если служба не поднимется).
2. **Из терминала (CLI):**
   ```bash
   sudo hy2-panel-update
   # или конкретный релиз:
   sudo hy2-panel-update --tag v0.6.0
   ```
3. **Из Git-копии:**
   ```bash
   cd Hysteria-2-GUI-Web-panel && git pull --ff-only && ./install.sh
   ```

---

## Обслуживание и команды

```bash
# Сменить секретный ключ пути (старый адрес сразу начнёт отдавать страницу маскировки)
sudo env HY2_SKIP_SERVER=1 ./install.sh --rotate-path

# Задать свой ключ пути (8–64 символа: латиница, цифры, _ или -)
sudo env HY2_SKIP_SERVER=1 ./install.sh --path my_custom_key_123

# Сменить домен панели (и перенести сертификат Hysteria на новый домен)
sudo ./install.sh --domain new-panel.example.com

# Сбросить пароль администратора (все текущие сеансы завершаются)
sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password
```

- **Своя страница маскировки:** замените `/var/www/masq/index.html` — при обновлениях файл не перезаписывается.
- **Откат при сбое:** установщик восстанавливает заменённые файлы и состояние служб (`hy2-panel`, `hysteria-server`, `caddy`). Отдельную резервную копию настроек рекомендуется хранить вне сервера.

---

## Параметры `install.sh`

| Флаг | Назначение |
| --- | --- |
| `--domain <домен>` / `--domain=<домен>` | Домен для веб-панели (если не задан в TTY — запрашивается) |
| `--path <ключ>` / `--path=<ключ>` | Свой ключ пути URL (8–64 символа `[A-Za-z0-9_-]`) |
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

---

## Структура на сервере

| Путь | Служба / Назначение | Порты / Права |
| --- | --- | --- |
| `/opt/hy2-panel/` | `hy2-panel.service` (`server.py`, `index.html`) | `127.0.0.1:8787` (`--trust-proxy`) |
| `/usr/local/bin/hy2-panel-update` | CLI-утилита обновления | `0755` |
| `/etc/hy2-panel/` | `panel.json`, `backups/` (30 копий), `update-backup/` | `0600` / `0700` |
| `/etc/hysteria/` | `hysteria-server.service` (`config.yaml`, `caddy-tls/current/`) | UDP `443`, `127.0.0.1:9999`; `0640` (группа службы) |
| `/etc/caddy/Caddyfile` | `caddy.service` (HTTPS-прокси, HTTP/3 выключен) | TCP `80`, `443`; `0640` (группа Caddy) |
| `/var/www/masq/index.html` | Страница маскировки | `0644` |

---

## Безопасность

- HTTPS через Caddy (Let's Encrypt) + секретный ключ пути + страница маскировки на всех остальных URL; `/etc/caddy/Caddyfile` закрыт правами `0640`.
- Песочница systemd для `hy2-panel.service`: `PrivateTmp=yes`, `ProtectHome=yes`, `ProtectSystem=strict`, `ReadWritePaths`, `ProtectKernelTunables=yes`, `ProtectKernelModules=yes`, `ProtectControlGroups=yes`, `RestrictSUIDSGID=yes`, `LockPersonality=yes`.
- Проверка контрольных сумм `SHA256SUMS` при обновлении панели (веб-интерфейс и `hy2-panel-update`).
- PBKDF2-SHA256 (200 000 итераций), подписанная cookie `HttpOnly; SameSite=Strict; Secure; Path=/<ключ>/` с серверным отзывом при выходе.
- Rate limit по правому IP из `X-Forwarded-For` от доверенного loopback-прокси, CSRF-проверка `Content-Type`, заголовки `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, строгий CSP с per-request `nonce` для `<script>` и `<style>`.
- Защита от случайного конфликта `masquerade.listenHTTP`/`listenHTTPS` на портах TCP `80`/`443` при активном Caddy.
- Атомарная запись файлов без окна TOCTOU; loopback-only API статистики без редиректов и прокси; поля `config_path`, `service`, `binary` в веб-интерфейсе только для чтения.

---

## Ручной запуск и разработка

```bash
python3 server.py --listen 127.0.0.1:8787 --data ./data --config ./config.yaml \
  [--service hysteria-server.service] [--binary hysteria] [--secure-cookie] [--trust-proxy]
```

Проверки:

```bash
pip install "pyyaml>=6.0,<7"
python3 -m py_compile server.py tools/releases.py
python3 -m unittest discover -s tests -v
bash -n install.sh tools/release.sh tests/install-ubuntu.sh
shellcheck -S warning install.sh tools/release.sh tests/install-ubuntu.sh
```

История версий: [CHANGELOG.md](CHANGELOG.md) · Лицензия: [MIT](LICENSE).
