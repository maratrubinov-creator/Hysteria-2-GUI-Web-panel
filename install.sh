#!/usr/bin/env bash
# Hy2 Panel: установка с нуля на чистый сервер (от root).
#   sudo ./install.sh [listen]       listen по умолчанию 127.0.0.1:8787
# Что делает: ставит Hysteria 2 (если её нет), создаёт самоподписанный сертификат и рабочий
# начальный конфиг, запускает сервер Hysteria, затем ставит и запускает панель.
# Если Hysteria уже стоит, её конфиг не трогается: ставится только панель.
# Переменные (необязательно): HY2_PORT=443  HY2_SNI=bing.com  HY2_HOST=<адрес для ссылок>
#   HY2_SKIP_SERVER=1 (не ставить Hysteria, только панель)
set -euo pipefail

LISTEN="${1:-127.0.0.1:8787}"
PORT="${HY2_PORT:-443}"
SNI="${HY2_SNI:-bing.com}"
CONF_DIR="${HY2_CONF_DIR:-/etc/hysteria}"
PANEL_DATA="${PANEL_DATA:-/etc/hy2-panel}"
DEST="${PANEL_DEST:-/opt/hy2-panel}"
UNIT_DIR="${UNIT_DIR:-/etc/systemd/system}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

say() { printf '\n== %s\n' "$*"; }
need_root() { [ "$(id -u)" = 0 ] || { echo "Нужен root: sudo ./install.sh"; exit 1; }; }
rand() { python3 -c 'import secrets;print(secrets.token_urlsafe(15))'; }

pkg_install() {
  if command -v apt-get >/dev/null; then apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$@"
  elif command -v dnf >/dev/null; then dnf install -y -q "$@"
  elif command -v yum >/dev/null; then yum install -y -q "$@"
  else echo "Не нашёл apt/dnf/yum: поставьте вручную: $*"; exit 1; fi
}

need_root

say "Зависимости"
for c in curl openssl python3; do command -v "$c" >/dev/null || pkg_install "$c"; done
python3 -c 'import yaml' 2>/dev/null || {
  (apt-get install -y -qq python3-yaml 2>/dev/null) || (dnf install -y -q python3-pyyaml 2>/dev/null) || pip3 install pyyaml
}

HY_FRESH=0
if [ "${HY2_SKIP_SERVER:-0}" != 1 ]; then
  if ! command -v hysteria >/dev/null && [ ! -e /usr/local/bin/hysteria ]; then
    say "Установка Hysteria 2 (официальный установщик get.hy2.sh)"
    bash <(curl -fsSL https://get.hy2.sh/)
    HY_FRESH=1
  fi
  mkdir -p "$CONF_DIR"
  CFG="$CONF_DIR/config.yaml"
  if [ "$HY_FRESH" = 1 ] || [ ! -s "$CFG" ]; then
    say "Сертификат и начальный конфиг"
    [ -e "$CFG" ] && cp -a "$CFG" "$CFG.orig"
    openssl req -x509 -nodes -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
      -keyout "$CONF_DIR/server.key" -out "$CONF_DIR/server.crt" -subj "/CN=$SNI" -days 3650 2>/dev/null
    PIN="$(openssl x509 -noout -fingerprint -sha256 -in "$CONF_DIR/server.crt" | cut -d= -f2)"
    cat > "$CFG" <<EOF
listen: :$PORT
tls:
  cert: $CONF_DIR/server.crt
  key: $CONF_DIR/server.key
auth:
  type: userpass
  userpass:
    user1: $(rand)
masquerade:
  type: proxy
  proxy:
    url: https://www.$SNI
    rewriteHost: true
trafficStats:
  listen: 127.0.0.1:9999
  secret: $(rand)
EOF
    chmod 640 "$CFG" "$CONF_DIR/server.key"; chmod 644 "$CONF_DIR/server.crt"
    if getent group hysteria >/dev/null; then chgrp hysteria "$CFG" "$CONF_DIR/server.key"; fi
    # Настройки панели для ссылок: адрес сервера, SNI, отпечаток сертификата.
    HOST="${HY2_HOST:-$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || true)}"
    mkdir -p "$PANEL_DATA"
    [ -e "$PANEL_DATA/panel.json" ] || PANEL_JSON="$(HOST="$HOST" SNI="$SNI" PIN="$PIN" python3 -c '
import json, os
print(json.dumps({"public_host": os.environ["HOST"], "sni": os.environ["SNI"],
                  "pin_sha256": os.environ["PIN"], "insecure": True}))')"
    [ -z "${PANEL_JSON:-}" ] || { umask 077; printf '%s\n' "$PANEL_JSON" > "$PANEL_DATA/panel.json"; }
  fi
  say "Запуск Hysteria"
  systemctl enable --now hysteria-server.service || echo "Не удалось запустить hysteria-server: смотрите journalctl -u hysteria-server"
  if command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
    ufw allow "$PORT/udp" >/dev/null && echo "ufw: открыт UDP $PORT"
  fi
fi

say "Установка панели"
mkdir -p "$DEST" "$PANEL_DATA"
install -m 644 "$HERE/server.py" "$HERE/index.html" "$DEST/"
cat > "$UNIT_DIR/hy2-panel.service" <<EOF
[Unit]
Description=Hy2 Panel
After=network.target

[Service]
ExecStart=/usr/bin/env python3 $DEST/server.py --listen $LISTEN --data $PANEL_DATA
Restart=on-failure
User=root

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable hy2-panel >/dev/null 2>&1 || true
systemctl restart hy2-panel
for _ in 1 2 3 4 5; do
  PW="$(journalctl -u hy2-panel -n 30 --no-pager 2>/dev/null | grep -o 'Пароль администратора: .*' | tail -1 || true)"
  [ -n "$PW" ] && break; sleep 1
done

PORTONLY="${LISTEN##*:}"
printf '\n============================================================\n'
echo " Hy2 Panel установлена: http://$LISTEN"
[ -n "${PW:-}" ] && echo " $PW" || echo " Пароль уже был задан ранее (сменить: «Настройки панели» → «Пароль»)."
if [ "${LISTEN%%:*}" = 127.0.0.1 ]; then
  echo " Доступ с вашего компьютера через SSH-туннель:"
  echo "   ssh -L $PORTONLY:127.0.0.1:$PORTONLY root@<адрес сервера>"
  echo " затем откройте http://127.0.0.1:$PORTONLY"
fi
[ "$HY_FRESH" = 1 ] && echo " Hysteria 2: UDP $PORT, пользователь и пароль — в панели («Пользователи»)."
echo " Сертификат самоподписанный: в ссылках клиентов нужен pinSHA256 (панель подставит)."
printf '============================================================\n'
