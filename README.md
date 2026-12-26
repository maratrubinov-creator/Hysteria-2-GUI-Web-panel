# Hy2 Panel

**Русский** · [English](README.en.md)

Лёгкая веб-панель для сервера [Hysteria 2](https://v2.hysteria.network/): все параметры серверного конфига настраиваются в формах, без ручной правки YAML. Один файл на Python (`server.py`, зависимость только PyYAML) и один HTML.

**Статус:** ранняя версия 0.5.1.

## Возможности

- **Скрытый доступ по домену с автоматическим HTTPS и маскировкой:** `install.sh` ставит Caddy (сертификат Let's Encrypt), генерирует случайный ключ пути и открывает панель только по адресу `https://<ваш-домен>/<ключ>/`. Корень `/` и все остальные пути отдают страницу-заглушку из `/var/www/masq/index.html` (`Please wait` / `RETRYING CONNECTION`). HTTP/3 в Caddy отключён (`protocols h1 h2`), чтобы UDP 443 остался свободным для Hysteria 2.
- **Все параметры сервера:** адрес прослушивания, свой сертификат или автовыпуск ACME (http, tls, dns), обфускация Salamander, QUIC, ограничения скорости, `speedTest`, `disableUDP`, авторизация (`password`, `userpass`, `http`, `command`), DNS-резолвер, sniff, ACL, outbounds (`direct`, `socks5`, `http`), маскировка (`proxy`, `file`, `string`), статистика трафика.
- **Пользователи:** добавление, генерация паролей, копирование ссылки `hysteria2://` (в том числе для режима `auth.type=password`).
- **Обзор:** статус службы, старт, стоп, рестарт, автозапуск, онлайн и трафик по пользователям.
- **YAML:** предпросмотр, ручная правка, резервная копия при каждом сохранении (последние 30) и автооткат при неудачном рестарте.
- **Логи** из journalctl и **самоподписанный сертификат** с SAN и отпечатком `pinSHA256` для ссылок (без `insecure=1`).

## Установка

Потребуется Debian или Ubuntu с systemd, Git и домен, чья DNS A-запись указывает на IP сервера. На межсетевом экране сервера и провайдера должны быть открыты TCP 80/443 (для Caddy и Let's Encrypt) и UDP 443 (для Hysteria 2).

```bash
git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel
cd Hysteria-2-GUI-Web-panel
sudo ./install.sh --domain panel.example.com
```

Если запустить `sudo ./install.sh` без `--domain` в интерактивном терминале, установщик спросит домен. После установки сохраните напечатанную ссылку со случайным ключом и пароль администратора:

```text
https://panel.example.com/<случайный-ключ>/
```

Корень домена (`https://panel.example.com/`) и любые другие адреса отдают страницу маскировки из `/var/www/masq/index.html` (можно заменить на свою — при обновлении файл сохраняется). Внутри сервера `hy2-panel` слушает только `127.0.0.1:8787` с флагом `--trust-proxy`.

- Для обновления выполните `git pull --ff-only && sudo ./install.sh`. Домен, ключ пути, режим TLS, адрес backend, пароль и настройки сохраняются.
- Для смены секретного ключа пути выполните:
  ```bash
  sudo env HY2_SKIP_SERVER=1 ./install.sh --rotate-path
  ```
  (или задайте свой ключ через `--path <ключ>` / `HY2_PANEL_PATH`, 8–64 символа `[A-Za-z0-9_-]`).
- Переменные окружения через `sudo env`:
  - `HY2_PANEL_DOMAIN` — домен панели (альтернатива флагу `--domain`).
  - `HY2_PANEL_PATH` — свой ключ пути URL (альтернатива флагу `--path`).
  - `HY2_MASQ_DIR` — каталог страницы маскировки (по умолчанию `/var/www/masq`).
  - `HY2_PANEL_EMAIL` — email для уведомлений Let's Encrypt (опционально).
  - `HY2_PANEL_TLS` — `acme` (по умолчанию) или `internal` (локальный CA Caddy для тестов).
  - `HY2_SKIP_CADDY=1` — не ставить и не настраивать Caddy (если используете собственный HTTPS-прокси).
  - `HY2_PORT` (UDP 443), `HY2_STATS_PORT` (TCP 9999 на `127.0.0.1`), `HY2_SNI` (bing.com), `HY2_HOST` (автоопределение), `HY2_INSTALLER_SHA256` (опциональная проверка SHA-256 скрипта `get.hy2.sh`).
- Готовый непустой конфиг Hysteria сохраняется. Если бинарного файла нет, восстановите его отдельно. Для нестандартной службы Hysteria или установки одной панели используйте `sudo env HY2_SKIP_SERVER=1 ./install.sh`.
- Для восстановления доступа из доверенной копии проекта выполните `sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password`. Панель переустановится, выдаст новый пароль и завершит действующие сеансы. Рекомендуется сменить прежний пароль, если старая версия записала его в журнал.
- При ошибке установщик пытается восстановить заменённые файлы и состояние служб (`hy2-panel`, `hysteria-server`, `caddy`). Пакеты, бинарный файл, служебная учётная запись и файлы служб официального установщика могут остаться. Сохраните отдельную резервную копию.

Ручной запуск: `python3 server.py --listen 127.0.0.1:8787 --data ./data --config ./config.yaml [--service hysteria-server.service] [--binary hysteria] [--secure-cookie] [--trust-proxy]`.

## Безопасность

HTTPS по домену через Caddy (автоматический Let's Encrypt) + секретный ключ пути (страница маскировки из `/var/www/masq/index.html` на остальных URL, права `0640` на `/etc/caddy/Caddyfile`), PBKDF2-пароль, подписанная `HttpOnly; SameSite=Strict; Secure` cookie с привязкой `Path=/<ключ>/` и отзывом при выходе, ограничение попыток входа по реальному IP клиента (правый адрес `X-Forwarded-For` от доверенного loopback-прокси), проверка Content-Type против CSRF, атомарная запись конфига и ключей без окна TOCTOU, проверка loopback для API статистики (без редиректов и прокси).

Пути `config_path`, имя службы `service` и бинарник `binary` доступны в веб-интерфейсе **только для чтения**: они задаются флагами запуска (`--config`, `--service`, `--binary`) или в `panel.json`.

## Разработка

```bash
pip install "pyyaml>=6.0,<7"
python3 -m unittest discover -s tests -v
```

История версий: [CHANGELOG.md](CHANGELOG.md). Лицензия: MIT.
