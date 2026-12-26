# История версий

**Русский** · [English](CHANGELOG.en.md)

## 1.1.0
- **Дизайн-система Fluent 2 Design:** полностью обновлён интерфейс в [index.html](index.html) — чистые нейтральные слои вместо тяжёлого Acrylic/blur, `shadow4`, палитра `#0f6cbd` / `#115ea3` / `#479ef5`, нижний акцент при фокусе полей, SVG-иконки разделов и компактный статус `домен · TLS` внизу бокового меню.
- **Переключатель темы оформления (Авто / Светлая / Тёмная):** быстрая кнопка `☀`/`☾` на экране входа и в подвале бокового меню + трёхпозиционный выбор в «Настройках панели» (сохраняется в `localStorage`).
- **Улучшенный блок «Источник сертификата»:** выпадающий список разделён на 3 понятных режима — *«Сертификат домена (Caddy / Let’s Encrypt) — рекомендуется»* (пути `tls.cert`/`tls.key` скрыты под кнопкой «только чтение», добавлены через `managed_cert_paths` в `GET /api/config`), *«Свои файлы сертификата (tls)»* и *«Встроенный ACME Hysteria (только без Caddy)»* (с предупреждением о конфликте портов TCP 80/443).
- **Улучшения экранов:**
  - **Обзор:** 4 KPI-карточки (служба, срок сертификата TLS, онлайн, общий трафик), отдельная карточка «Сертификат домена (Caddy)» с кнопкой синхронизации и бейджи заметок в таблице трафика.
  - **Пользователи:** наглядные прогресс-бары квот (с предупреждением от 85 % и ошибкой от 100 %).
  - **Логи:** тёмный терминал с безопасной DOM-подсветкой времени, `INFO`, `WARN`, `ERROR`, `verified`/`active` и компактным однострочным тулбаром.
- Обновлены скриншоты в `docs/screenshots/` и документация (`README.md`, `README.en.md`).

## 1.0.1
- **Полный перевод интерфейса (RU / EN):** допереведены карточка «Обновление панели» (`buildUpdateCard()`), «Обзор», «Пользователи» (включая карточки QR и «Конфиг» и «Параметры»), «Логи», «YAML» и единицы измерения трафика (`B/KB/MB/GB/TB`).
- **Скрытие паролей пользователей:** в разделе «Пользователи» пароли теперь по умолчанию скрыты (`type="password"`) с кнопкой показа/скрытия `👁`.
- **Скриншоты и оформление документации:** добавлены 4 скриншота Fluent Design (тёмная и светлая темы, без реальных секретов и адресов) в `docs/screenshots/`, полностью переработаны `README.md` и `README.en.md` (hero-блок, бейджи, галерея 2×2, Mermaid-схема архитектуры, сворачиваемые справочные таблицы).

## 1.0.0
- **Локализация интерфейса (RU / EN):** добавлен переключатель языка на экране входа, в нижней части бокового меню и в «Настройках панели» (выбор сохраняется в `localStorage`).
- **Зашифрованный снимок сервера (`.hy2bak`):** добавлены `POST /api/backup/export` и `POST /api/backup/import` (`AES-256-CBC` через `openssl` + `PBKDF2-HMAC-SHA256` + проверка целостности `HMAC-SHA256` до расшифровки). Переносит `config.yaml`, `public_host`, `port_hopping`, `sni` и `users_meta`, не перезаписывая пароль панели и секрет сессий.
- **Опциональные уведомления Telegram:** добавлены `GET/POST /api/alerts`, `POST /api/alerts/test` и проверка здоровья в фоновом потоке (падение Hysteria, скорое истечение TLS, сбой `hy2-domain-tls.timer`, cooldown 12 ч). Токен бота никогда не возвращается через API.
- **Матрица совместимости и тесты:** добавлен `test_17_backup_export_import_alerts_and_client_compat` (проверка `hysteria`, `xray` / `v2rayNG`, `singbox` на доверенном TLS + obfs + `mport`), а в `tests/install-ubuntu.sh` добавлена генерация тестового `SHA256SUMS` для сквозной проверки обновлений и после публикации релиза.
- Обновлены `README.md` и `README.en.md`.

## 0.9.0
- **Расширенное управление пользователями:** добавлены поиск по имени/заметке, счётчики активных и отключённых аккаунтов, карточка **«Параметры»** (`GET/POST /api/users/meta`) с заметками, лимитом трафика (ГБ), сбросом счётчика и сроком действия.
- **Включение и отключение без потери пароля:** `POST /api/users/toggle` безопасно убирает/возвращает пользователя в `auth.userpass` с автооткатом при сбое рестарта, сохраняет пароль в `users_meta` (не раскрывается через API) и отключает активные сессии.
- **Контроль квот и сроков действия:** фоновый поток проверяет `/traffic` на loopback и даты истечения раз в минуту, автоматически отключает и кикает нарушителей (при сохранении минимум одного активного пользователя).
- **Ссылки-подписки:** `GET /<ключ>/sub/<токен>?format=base64|uri|hysteria|xray|singbox` с заголовком `Subscription-Userinfo`, `Cache-Control: no-store`, перевыпуском и отключением токена (без `insecure`/`pinSHA256` на доверенном сертификате).
- **Утилита Port Hopping:** добавлен [tools/port-hopping.sh](tools/port-hopping.sh) (`apply`/`clear`/`status`, поддержка `nftables` и `iptables`), добавлена проверка в `ci.yml`.
- **Исправление публикации `SHA256SUMS`:** `tools/releases.py` теперь загружает ассет под точным именем `SHA256SUMS` (а не временным именем файла).
- Обновлены `tests/test_api.py` (`test_16_users_meta_toggle_quotas_and_subscription`), `tests/install-ubuntu.sh`, `README.md` и `README.en.md`.

## 0.8.0
- **Песочница systemd (`hy2-panel.service`):** добавлены `PrivateTmp=yes`, `ProtectHome=yes`, `ProtectSystem=strict`, `ReadWritePaths`, `ProtectKernelTunables=yes`, `ProtectKernelModules=yes`, `ProtectKernelLogs=yes`, `ProtectControlGroups=yes`, `RestrictRealtime=yes`, `RestrictSUIDSGID=yes`, `LockPersonality=yes`.
- **Проверка целостности обновлений (`SHA256SUMS`):** `tools/releases.py` публикует ассет `SHA256SUMS` для релизов начиная с `v0.8.0`; `server.py` и CLI `hy2-panel-update` сверяют SHA-256 всех извлекаемых файлов (для старых релизов без ассета сохранена совместимость).
- **Строгий CSP с `nonce`:** убран `'unsafe-inline'` из `script-src` и `style-src` — на каждый запрос к `/` генерируется уникальный `nonce` для `<script>` и `<style>`.
- **Защита от конфликта с Caddy и проверка `listen`:** `validate()` проверяет корректность порта `listen` (1–65535) и блокирует `masquerade.listenHTTP`/`listenHTTPS` на TCP `80`/`443` при активном Caddy.
- **Безопасная смена домена в `install.sh`:** `sudo ./install.sh --domain new-panel.example.com` теперь умеет переносить сертификат домена, обновлять `sni` / `public_host` и `masquerade.proxy.url` с полным откатом при ошибке.
- **Полировка UI и CI:** уплотнены вертикальные отступы бокового меню (ссылка «Выйти» видна без прокрутки на `1280×800`); GitHub Actions переведены на `actions/checkout@v6`.
- Обновлены `tests/test_api.py` (`test_15_csp_nonce_caddy_conflict_and_checksums`), `tests/install-ubuntu.sh`, `README.md` и `README.en.md`.

## 0.7.6
- **Упрощён интерфейс обновлений:** убрана лишняя кнопка «Обновить системные компоненты» в разделе «Настройки панели». Обновление до новых версий по-прежнему автоматически обновляет и панель, и все системные компоненты, а переход со старых установок («Перейти на сертификат домена») сохранён. Для ручного восстановления всегда доступно `sudo ./install.sh`.
- Обновлены `README.md` и `README.en.md`.

## 0.7.5
- **Мультисервисные логи и фильтр:** `GET /api/logs?unit=hysteria|tls|caddy|panel&n=...` с серверным allowlist; в разделе «Логи» добавлены выбор службы (`Hysteria 2`, `hy2-domain-tls`, `Caddy`, `hy2-panel`), живой фильтр строк со счётчиком совпадений и кнопка «Скопировать».
- **Автообновление и сброс счётчиков в «Обзоре»:** добавлен переключатель «Автообновление (5 с)» (с автоостановкой при смене вкладки и в фоновом режиме), а также эндпоинт `POST /api/stats/clear` (только loopback API) и кнопка «Сбросить счётчики».
- **Ручная синхронизация сертификата домена:** добавлен эндпоинт `POST /api/tls/sync` (`systemctl start -- hy2-domain-tls.service`) и кнопка «Синхронизировать TLS» в «Обзоре» при активном сертификате домена.
- **Полировка UX для сертификата домена:** `GET /api/config` возвращает `managed_tls`; в «Основном» вместо генератора самоподписанного сертификата выводится пояснение для сертификата Caddy, а в «Настройках панели» поля `pinSHA256` и `insecure` автоматически блокируются (подсказка `SNI` обновлена на `panel.example.com`).
- Обновлены `README.md`, `README.en.md`, `tests/test_api.py` (`test_14_logs_units_stats_clear_and_tls_sync`) и `tests/install-ubuntu.sh`.

## 0.7.4
- **Офлайн QR-коды в «Пользователях»:** добавлен встроенный генератор QR (ISO/IEC 18004, EC-L, без внешних библиотек), эндпоинт `GET /api/qr?user=...` и кнопка **«QR»** рядом с «Ссылка» и «Конфиг» (совместимо со строгим CSP через `data:image/svg+xml`).
- **Опциональный Port Hopping (`mport`):** добавлено поле `port_hopping` в «Настройках панели» (`POST /api/panel` с валидацией диапазона портов) с автоматической подстановкой в `hysteria2://` и клиентские конфиги (`hysteria`, `xray` `udphop`, `singbox` `server_ports`). При пустом поле поведение не меняется.
- Обновлены `README.md`, `README.en.md`, `tests/test_api.py` (`test_13_qr_and_port_hopping`) и `tests/install-ubuntu.sh`.

## 0.7.3
- **Файлы конфигурации для пользователей:** добавлен эндпоинт `GET /api/client-config` (`?user=...&format=hysteria|xray|singbox[&download=1]`) и кнопка **«Конфиг»** в разделе «Пользователи» (для `userpass` и `auth.type=password`). Можно просмотреть, скопировать или скачать готовый файл `Hysteria 2 (.yaml)`, `v2rayN / v2rayNG (.json)` или `sing-box (.json)`. Для доверенного сертификата домена и ACME не добавляются `insecure`, `pinSHA256` или `allowInsecure`.
- **Статус сертификата и кик пользователей в «Обзоре»:** `GET /api/service` возвращает `tls` (режим, дата истечения, остаток дней и статус `hy2-domain-tls.timer`); добавлен эндпоинт `POST /api/kick` (только loopback API) и кнопка **«Кик»** в таблице онлайна.
- **Документация и тесты:** в `AGENTS.md` зафиксированы требования архитектуры `v0.7.2`; обновлены `README.md`, `README.en.md`, `tests/test_api.py` (`test_12_client_config_and_kick`) и `tests/install-ubuntu.sh`.

## 0.7.2
- Исправлена директива каталога ACME в конфигурации Caddy. После отката на 0.7.1 обновите панель и повторите переход на сертификат домена.
- Панель поясняет причину отката для типовых ошибок. Тест Ubuntu проверяет конфигурацию публичного HTTPS до подключения тестового центра сертификации.

## 0.7.1
- Обновление служб и переход на сертификат домена из настроек панели. После обновления с 0.6.5 или 0.7.0 отдельно нажмите «Перейти на сертификат домена», затем импортируйте новые ссылки.
- Сохранение статуса, проверка локального TLS и откат при ошибке установки.

## 0.7.0
- Для новых установок с публичным доменом Hysteria использует сертификат Let's Encrypt от Caddy. Добавлены проверка TLS и почасовое обновление.
- Переход существующих серверов выполняется отдельно через `sudo ./install.sh --domain-tls`. После перехода импортируйте новые ссылки.

## 0.6.5
- Исправлена генерация ссылок `hysteria2://` для самоподписанных сертификатов (`v2rayNG` / `Xray-core`): параметр `insecure=1` больше не добавляется принудительно при наличии `pinSHA256` (в новых `Xray-core` опция `allowInsecure` удалена и отклоняется).
- По умолчанию `install.sh`, `POST /api/selfsigned`, `sync_panel_cert_pin` (`POST /api/config/reset`) и кнопка генерации сертификата в UI выставляют `insecure=false`. Если нужен `insecure=1` (например, для официального `hysteria` CLI или `sing-box`), его можно включить вручную в «Настройках панели».
- Внутренний тест `POST /api/test` по-прежнему передаёт `insecure: true` в локальный Go-клиент `hysteria client` вместе с `pinSHA256`.
- Обновлены `README.md`, `README.en.md`, unit-тесты (`tests/test_api.py`) и E2E-тест (`tests/install-ubuntu.sh`).

## 0.6.4
- `POST /api/config/reset` («Сбросить к изначальным») теперь автоматически сверяет и синхронизирует `pin_sha256` и `insecure=true` (а также пустой `sni`) с реальным файлом сертификата `tls.cert` и возвращает обновлённый `panel` в ответе.
- Добавлен эндпоинт `POST /api/test` и кнопка **«Проверить подключение»** в разделах «Обзор» и «Основное»: проверяют `config.yaml`, совпадение `pinSHA256` с сертификатом, заполненный `public_host`, статус `hysteria-server` и выполняют реальное локальное подключение `hysteria client` (с безопасной диагностикой без вывода паролей и секретов).
- При сохранении конфига без перезапуска службы (`Сохранить`) панель запоминает состояние `needsRestart` и предупреждает об этом при копировании ссылки `hysteria2://`.
- Обновлены `README.md`, `README.en.md`, unit-тесты (`tests/test_api.py`, добавлен `test_11_self_test_api`) и E2E-тест (`tests/install-ubuntu.sh`).

## 0.6.3
- Возвращены изначальные минимальные настройки подключения Hysteria 2 (как в `v0.3.0`) в `server.py` (`DEFAULT_HY_CONFIG`) и `install.sh`: `listen: :443`, `tls` (`cert`/`key` без `sniGuard`), `auth.userpass`, `masquerade: proxy`, `trafficStats` — без `tls.sniGuard`, `sniff` и `acl`. Генерация ссылок `hysteria2://` с `insecure=1` и `pinSHA256` из `v0.6.2` сохранена.
- Добавлен эндпоинт `POST /api/config/reset` и кнопка **«Сбросить к изначальным»** в разделах «Основное» и «YAML»: восстанавливают изначальные настройки подключения, сохраняя пользователей и `trafficStats`, создают резервную копию прежнего конфига и перезапускают службу (с автооткатом при сбое).
- Обновлены `README.md`, `README.en.md`, unit-тесты (`tests/test_api.py`, добавлен `test_10_reset_config_to_defaults`) и E2E-тест (`tests/install-ubuntu.sh`).

## 0.6.2
- Исправлены ссылки `hysteria2://` для самоподписанного сертификата: теперь всегда передаются `insecure=1` вместе с `pinSHA256` (в формате hex без двоеточий вместо `%3A`). В клиентах Hysteria 2 `pinSHA256` является дополнительной проверкой и не отключает системную проверку CA без `insecure=1`, из-за чего подключение не проходило.
- В `install.sh` и генераторе сертификата (`POST /api/selfsigned` / `index.html`) также выставляется `insecure=true` вместе с `pin_sha256`. Для ACME по-прежнему оба параметра не добавляются.
- В E2E-тест `tests/install-ubuntu.sh` добавлена реальная проверка подключения клиента `hysteria client` по ссылке из `/api/uri` с проверкой `online['user1'] >= 1` в `/api/stats`.

## 0.6.1
- Исправлен индикатор «● есть несохранённые изменения»: правило `.dirty { display: inline-flex }` перекрывало атрибут `[hidden]`, из-за чего бейдж оставался видимым после сохранения. Добавлено `[hidden] { display: none !important }`.
- Уменьшены пустые поля по бокам на широких экранах: снят `max-width: 980px` у `main`, верхняя панель и карточки теперь ровно растягиваются на ширину области контента с компактным отступом `24px` (на мобильных `14px`).

## 0.6.0
- **Fluent Design UI:** полная переработка интерфейса в стиле Fluent 2 (Mica/Acrylic-поверхности, левый индикатор активного раздела, переключатели Toggle Switch, тёмная и светлая темы, исправлены отступы на экране входа и на мобильных экранах).
- **Безопасные настройки Hysteria 2 по умолчанию:** добавлены `tls.sniGuard: dns-san`, `sniff.enable: true` и базовые ACL-правила `reject(127.0.0.0/8)`, `reject(::1/128)`, `reject(169.254.0.0/16)`, `reject(fe80::/10)` для защиты панели, статистики и cloud metadata от VPN-клиентов.
- **Механизм обновления панели:** проверка релизов и обновление в один клик прямо из «Настроек панели» (`GET/POST /api/update` с проверкой архива, компиляцией, бэкапом и автооткатом), плюс CLI-утилита `sudo hy2-panel-update`.
- **README:** полностью переработаны `README.md` и `README.en.md` (структура, таблица настроек по умолчанию, способы обновления, флаги, переменные и раскладка файлов).

**Установка на чистом сервере**

```bash
apt update && apt install -y git && git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git && cd Hysteria-2-GUI-Web-panel && ./install.sh
```

## 0.5.1
- Страница маскировки вместо пустого `404`: `install.sh` создаёт `/var/www/masq/index.html` (`Please wait` / `RETRYING CONNECTION`) и настраивает Caddy отдавать её на корне домена и всех остальных путях (кроме секретного `/<ключ>/`).
- Добавлена переменная `HY2_MASQ_DIR`; существующий файл `index.html` сохраняется при повторной установке.
- Обновлён E2E-тест `tests/install-ubuntu.sh` для проверки страницы маскировки на `/`, `/api/session` и старом ключе после `--rotate-path`.

**Установка на чистом сервере**

```bash
git clone --branch v0.5.1 --depth 1 https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git hy2-panel-0.5.1 &&
cd hy2-panel-0.5.1 &&
sudo ./install.sh --domain panel.example.com
```

[Параметры установки](https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/blob/v0.5.1/README.md)

## 0.5.0
- Секретный ключ пути для домена (`https://<домен>/<ключ>/`): корень `/` и все остальные пути возвращают пустой `404`, усложняя обнаружение входа сканерами.
- В `install.sh` добавлены `--path`, `--rotate-path` и `HY2_PANEL_PATH` (по умолчанию случайный 24-символьный ключ), сохранение ключа при повторной установке, редирект `308` без слэша, передача `X-Forwarded-Prefix` в Caddy и права `0640` на `/etc/caddy/Caddyfile`.
- В `server.py` cookie сессии привязываются к `Path=/<ключ>/` по доверенному `X-Forwarded-Prefix` (с валидацией). В `index.html` запросы к API идут относительно текущего префикса.
- Расширены тесты: `tests/test_api.py` проверяет `Path` cookie и отклонение невалидного префикса; `tests/install-ubuntu.sh` проверяет пустой `404` на `/` и `/api/session`, работу панели по секретному пути, сохранение ключа при переустановке и смену ключа через `--rotate-path`.

**Установка на чистом сервере**

```bash
git clone --branch v0.5.0 --depth 1 https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git hy2-panel-0.5.0 &&
cd hy2-panel-0.5.0 &&
sudo ./install.sh --domain panel.example.com
```

[Параметры установки](https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/blob/v0.5.0/README.md)

## 0.4.0
- Доступ к веб-панели по домену (`https://<домен>/`) без SSH-туннеля: `install.sh` автоматически ставит и настраивает Caddy с сертификатом Let's Encrypt.
- В Caddy отключён HTTP/3 (`protocols h1 h2`), чтобы не конфликтовать с Hysteria 2 за порт UDP 443. Панель слушает только `127.0.0.1:8787` с `--trust-proxy` (выставляется флаг `Secure` на cookie).
- Добавлены флаги `--domain` / `--domain=`, переменные `HY2_PANEL_DOMAIN`, `HY2_PANEL_EMAIL`, `HY2_PANEL_TLS` (`acme`/`internal`), `HY2_SKIP_CADDY`, интерактивный запрос домена, сохранение домена и режима TLS при повторной установке, проверка портов TCP 80/443, правила UFW и откат конфигурации Caddy при сбое.
- Усилен `_client_ip()` в `server.py`: используется правый адрес из `X-Forwarded-For` от доверенного loopback-прокси (защита от подмены IP при ограничении попыток входа).
- Расширены тесты: `tests/test_api.py` проверяет `--trust-proxy` (`Secure` cookie и `X-Forwarded-For`), а `tests/install-ubuntu.sh` проверяет реальный HTTPS-доступ к панели по домену через Caddy на Ubuntu 24.04.

**Установка на чистом сервере**

```bash
git clone --branch v0.4.0 --depth 1 https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel.git hy2-panel-0.4.0 &&
cd hy2-panel-0.4.0 &&
sudo ./install.sh --domain panel.example.com
```

[Параметры установки](https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel/blob/v0.4.0/README.md)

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
