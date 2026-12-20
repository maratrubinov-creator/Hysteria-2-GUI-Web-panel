# Hy2 Panel

**Русский** · [English](README.en.md)

Лёгкая веб-панель для сервера [Hysteria 2](https://v2.hysteria.network/): все параметры серверного конфига настраиваются в формах, без ручной правки YAML. Один файл на Python (`server.py`, зависимость только PyYAML) и один HTML.

**Статус:** ранняя версия 0.1.

## Возможности

- **Все параметры сервера:** адрес прослушивания, свой сертификат или автовыпуск ACME (http, tls, dns), обфускация Salamander, QUIC, ограничения скорости, `speedTest`, `disableUDP`, авторизация (`password`, `userpass`, `http`, `command`), DNS-резолвер, sniff, ACL, outbounds (`direct`, `socks5`, `http`), маскировка (`proxy`, `file`, `string`), статистика трафика.
- **Пользователи:** добавление, генерация паролей, копирование ссылки `hysteria2://`.
- **Обзор:** статус службы, старт, стоп, рестарт, автозапуск, онлайн и трафик по пользователям.
- **YAML:** предпросмотр, ручная правка, резервная копия при каждом сохранении (последние 30).
- **Логи** из journalctl и **самоподписанный сертификат** с отпечатком для ссылок.

## Установка

На сервере, где уже стоит Hysteria 2 (`hysteria-server.service`, `/etc/hysteria/config.yaml`):

```bash
git clone https://github.com/maratrubinov-creator/Hysteria-2-GUI-Web-panel
cd Hysteria-2-GUI-Web-panel
sudo ./install.sh                 # слушает 127.0.0.1:8787
sudo ./install.sh 0.0.0.0:8787    # открыть наружу (лучше за HTTPS-прокси)
```

Пароль администратора печатается при первом запуске: `journalctl -u hy2-panel | grep Пароль`.
Доступ по SSH-туннелю: `ssh -L 8787:127.0.0.1:8787 user@server`, затем http://127.0.0.1:8787.

Обновление: `git pull && sudo ./install.sh`. Настройки и пароль сохраняются в `/etc/hy2-panel`.

Ручной запуск: `python3 server.py --listen 127.0.0.1:8787 --data ./data --config ./config.yaml`.

## Безопасность

PBKDF2-пароль, подписанная HttpOnly/SameSite=Strict cookie, ограничение попыток входа, проверка Content-Type против CSRF. Панель работает от root (нужно для `systemctl` и записи конфига), поэтому не выставляйте её в интернет без HTTPS.

## Разработка

```bash
pip install pyyaml
python3 -m unittest discover -s tests -v
```

История версий: [CHANGELOG.md](CHANGELOG.md). Лицензия: MIT.
