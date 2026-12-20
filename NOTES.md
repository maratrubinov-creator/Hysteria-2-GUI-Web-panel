# Заметки для разработки Hy2 Panel

Без паролей, ключей, адресов серверов и доменов владельца. Если понадобятся, спрашивайте владельца, в репозиторий не записывайте.

## Что это

Отдельный проект (не связан с AirGate и VelaRoute): лёгкая веб-панель для сервера Hysteria 2. Запущена как systemd-служба `hy2-panel`, правит `/etc/hysteria/config.yaml` и управляет `hysteria-server.service`.

## Репозитории

- Публичный `maratrubinov-creator/Hysteria-2-GUI-Web-panel` (MIT): код, README (RU/EN), CHANGELOG (RU/EN), `tools/`, `tests/`, workflow `ci` и `releases`. Рабочая копия `/home/claude/hysteria-2-gui-web-panel`.
- Закрытый `maratrubinov-creator/Hysteria-2-GUI-Web-panel_development`: только `CLAUDE.md` и `NOTES.md`.
- Логика выкладки скопирована с AirGate после его выпуска 0.101 (код и выпуски в публичном репозитории, заметки в закрытом), без сборки бинарника и подписи.

## Устройство

- `server.py`: HTTP-сервер на стандартной библиотеке (`ThreadingHTTPServer`) + PyYAML. Константа `VERSION`. Настройки панели в `/etc/hy2-panel/panel.json` (хеш пароля PBKDF2, секрет сессий, путь к конфигу, имя службы, адрес сервера для ссылок). Резервные копии конфига в `/etc/hy2-panel/backups` (последние 30).
- `index.html`: весь интерфейс. Формы строятся из схемы `SECTIONS`; чтобы добавить параметр Hysteria, достаточно описать поле там (`p` — путь в YAML, `t` — тип, `show` — условие показа). Особые разделы: «Пользователи» и «Outbounds».
- API: `/api/session`, `/api/login`, `/api/config` (GET/PUT), `/api/preview`, `/api/service`, `/api/logs`, `/api/stats` (через `trafficStats`), `/api/uri`, `/api/backups`, `/api/panel`, `/api/password`, `/api/selfsigned`. Запись только с `Content-Type: application/json` (защита от CSRF).
- Пустые значения при сохранении убираются из YAML (`clean()` в `server.py`).
- Тесты: `tests/test_api.py` запускает сервер во временной папке (проверяет вход, CSRF, валидацию, запись, ссылку, резервную копию).

## Установка с нуля (0.2)

`install.sh` от root: ставит зависимости, Hysteria 2 официальным `get.hy2.sh` (если её нет), создаёт самоподписанный сертификат и конфиг (`user1` со случайным паролем, `trafficStats` на 127.0.0.1:9999), пишет `panel.json` (адрес сервера через api.ipify.org, SNI, pin), включает `hysteria-server`, ставит службу `hy2-panel`. Если Hysteria уже стоит, её конфиг не трогается. Переменные: `HY2_PORT`, `HY2_SNI`, `HY2_HOST`, `HY2_SKIP_SERVER`; для тестов с подменой путей: `HY2_CONF_DIR`, `PANEL_DATA`, `PANEL_DEST`, `UNIT_DIR`.
Служба `hysteria-server` работает от пользователя `hysteria`: файлам конфига и ключа нужна группа `hysteria` (`share_with_hysteria()` в `server.py`).

## Проверено и нет

- Проверено локально: API, запись конфига, ссылки, резервные копии, синтаксис JS; `install.sh` на чистой песочнице с подменёнными `curl`/`systemctl` (первый и повторный запуск).
- Не проверено: настоящая установка `get.hy2.sh` и запуск `install.sh` на живом сервере; работа на настоящем сервере с Hysteria (systemctl, journalctl, трафик через API), интерфейс в браузере глазами, генерация сертификата через openssl на сервере.

## Идеи на потом

QR-коды для ссылок, обновление панели кнопкой, несколько серверов, кик пользователя через API статистики.
