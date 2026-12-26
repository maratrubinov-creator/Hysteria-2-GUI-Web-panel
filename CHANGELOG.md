# История версий

**Русский** · [English](CHANGELOG.en.md)

## 0.3.1
- Усилена безопасность панели: `config_path`, `service` и `binary` стали только для чтения в веб-API (задаются флагами `--config`/`--service`/`--binary` или в `panel.json`), добавлена валидация `public_host`/`sni`/`pin_sha256`/`cn`, проверка имени systemd-службы и `--` перед ним, отзыв сессий при выходе, опции `--secure-cookie` и `--trust-proxy`, заголовки `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` и усиленный CSP, таймаут сокета `15s`, лимиты `Content-Length`, атомарная запись без окна TOCTOU и защита API статистики от SSRF.
- Самоподписанные сертификаты выпускаются с `subjectAltName` и отпечатком `pinSHA256` без `insecure=1`; для ACME `pinSHA256`/`insecure` не добавляются в ссылки.
- Надёжность и интерфейс: потокобезопасная запись, уникальные хронологически сортируемые имена бэкапов (до 30), усиленная `validate()`, автооткат `config.yaml` при неудачном рестарте, скобки для IPv6 в URI, очистка устаревших секций YAML при смене режимов, ссылка для `auth.type=password`, кнопка «Обновить» и перенос строки кнопок в «Обзоре», исправление `online.error`.
- Установщик `install.sh`: `HY2_STATS_PORT`, `HY2_INSTALLER_SHA256`, `-h/--help`, поддержка `--listen=`, проверка IPv6 UDP, валидация `HY2_HOST`/`api.ipify.org`, корректный `masquerade.proxy.url` для `www.`/поддоменов, `done_ok=1` перед `ufw allow`, `network-online.target`, исправление `shellcheck` SC1007.
- Тесты и CI: расширены `tests/test_api.py` (7 тестов) и E2E `tests/install-ubuntu.sh` (SAN, заголовки HTML, URI, логи, read-only `/api/panel`, живое сохранение с рестартом, бэкапы и отзыв cookie), добавлен `shellcheck` в CI, безопасный `actions/checkout@v4` в `releases.yml`, `mktemp --suffix=.js`.

Проверено в браузере (8/8 сценариев, 0 ошибок в консоли) и на Ubuntu 24.04 в CI.

**Установка на чистом сервере**

```bash
git clone --branch v0.3.1 --depth 1 https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git hy2-panel-0.3.1 &&
cd hy2-panel-0.3.1 &&
sudo ./install.sh
```

[Доступ по SSH и параметры установки](https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/blob/v0.3.1/README.md)

## 0.3.0
- Установщик проверяет порты, загрузку, службы systemd и API панели. При сбое обновления пытается восстановить прежние файлы и состояние служб.
- Повторная установка сохраняет адрес панели, пароль и готовую конфигурацию Hysteria. Для восстановления доступа из каталога проекта выполните `sudo env HY2_SKIP_SERVER=1 ./install.sh --reset-password`. Действующие сеансы завершатся.
- Новый пароль показывается в терминале. Смените пароль, если прежняя версия записала его в журнал.

Проверено на Ubuntu 24.04. Перед обновлением сохраните резервную копию. Откат не удаляет пакеты и компоненты официального установщика Hysteria.

**Установка на чистом сервере**

```bash
git clone --branch v0.3.0 --depth 1 https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git hy2-panel-0.3.0 &&
cd hy2-panel-0.3.0 &&
sudo ./install.sh
```

[Доступ по SSH и параметры установки](https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/blob/v0.3.0/README.md)

## 0.2
- Установка с нуля одной командой: `install.sh` сам ставит Hysteria 2, создаёт самоподписанный сертификат и рабочий конфиг с первым пользователем, запускает сервер и панель.
- Исправлено: конфиг и ключ, записанные панелью, были недоступны службе Hysteria (она работает от пользователя `hysteria`). Теперь файлам выдаётся группа `hysteria`.

## 0.1
- Первый выпуск: лёгкая веб-панель для сервера Hysteria 2 (Python, без внешних зависимостей, кроме PyYAML).
- Формы для всех параметров серверного конфига: адрес, TLS и ACME, обфускация Salamander, QUIC, скорость, авторизация, DNS-резолвер, sniff, ACL, outbounds, маскировка, статистика.
- Пользователи userpass и ссылки `hysteria2://`.
- Управление службой, трафик и онлайн, логи, YAML с резервными копиями, самоподписанный сертификат.
