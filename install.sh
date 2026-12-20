#!/usr/bin/env bash
# Установка Hy2 Panel как systemd-сервиса. Запускать от root из папки проекта.
# Использование: ./install.sh [listen]   (по умолчанию 127.0.0.1:8787)
set -euo pipefail
LISTEN="${1:-127.0.0.1:8787}"
DEST=/opt/hy2-panel

[ "$(id -u)" = 0 ] || { echo "Нужен root"; exit 1; }
command -v python3 >/dev/null || { echo "Нужен python3"; exit 1; }

python3 -c 'import yaml' 2>/dev/null || {
  (apt-get install -y python3-yaml 2>/dev/null) || (dnf install -y python3-pyyaml 2>/dev/null) || pip3 install pyyaml
}

mkdir -p "$DEST" /etc/hy2-panel
install -m 644 server.py index.html "$DEST/"

cat > /etc/systemd/system/hy2-panel.service <<EOF
[Unit]
Description=Hy2 Panel
After=network.target

[Service]
ExecStart=/usr/bin/python3 $DEST/server.py --listen $LISTEN --data /etc/hy2-panel
Restart=on-failure
User=root

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now hy2-panel
sleep 1
echo "Готово: http://$LISTEN"
echo "Пароль администратора при первом запуске:"
journalctl -u hy2-panel -n 20 --no-pager | grep "Пароль администратора" || true
