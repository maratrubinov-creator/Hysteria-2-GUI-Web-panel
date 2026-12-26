#!/usr/bin/env bash
# sudo ./install.sh [IPv4:port] [--reset-password]
set -euo pipefail
die() { echo "Ошибка: $*" >&2; exit 1; }
usage() {
  cat <<'EOF'
Использование: sudo ./install.sh [IPv4:port] [--reset-password]
Переменные окружения: HY2_PORT (443), HY2_STATS_PORT (9999), HY2_SNI (bing.com),
  HY2_HOST, HY2_SKIP_SERVER (0|1), HY2_INSTALLER_SHA256.
EOF
}
[[ $EUID == 0 ]] || die "Запустите sudo ./install.sh"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_DIR="${HY2_CONF_DIR:-/etc/hysteria}"
PANEL_DATA="${PANEL_DATA:-/etc/hy2-panel}"
DEST="${PANEL_DEST:-/opt/hy2-panel}"
UNIT_DIR="${UNIT_DIR:-/etc/systemd/system}"
UNIT="$UNIT_DIR/hy2-panel.service"
CFG="$CONF_DIR/config.yaml"
PORT="${HY2_PORT:-443}"
STATS_PORT="${HY2_STATS_PORT:-9999}"
SNI="${HY2_SNI:-bing.com}"
SKIP="${HY2_SKIP_SERVER:-0}"
INSTALLER_SHA="${HY2_INSTALLER_SHA256:-}"
LISTEN=""
RESET=0
for arg in "$@"; do
  case "$arg" in
    -h|--help) usage; exit 0 ;;
    --reset-password) RESET=1 ;;
    -*) die "Неизвестный параметр: $arg" ;;
    *) [[ -z "$LISTEN" ]] || die "Укажите только один адрес"; LISTEN="$arg" ;;
  esac
done
[[ "$SKIP" == 0 || "$SKIP" == 1 ]] || die "HY2_SKIP_SERVER должен быть 0 или 1"
for path in "$CONF_DIR" "$PANEL_DATA" "$DEST" "$UNIT_DIR"; do
  [[ "$path" =~ ^/[a-zA-Z0-9_./-]+$ && "$path/" != */../* ]] || die "Проверьте пути установки"
done
[[ -s "$HERE/server.py" && -s "$HERE/index.html" ]] || die "Нет файлов панели"
command -v systemctl >/dev/null && [[ -d /run/systemd/system ]] || die "Требуется запущенный systemd"
exec 9>/run/hy2-panel-install.lock
flock -n 9 || die "Установка уже выполняется"
old_listen=
if [[ -f "$UNIT" ]]; then
  old_listen=$(awk '/^ExecStart=/ {for(i=1;i<=NF;i++){if($i=="--listen" && i<NF) print $(i+1); else if($i~/^--listen=/) print substr($i,10)}}' "$UNIT")
  LISTEN=${LISTEN:-$old_listen}
  [[ -n "$LISTEN" ]] || die "Укажите адрес существующей панели явно"
fi
LISTEN=${LISTEN:-127.0.0.1:8787}
[[ "$LISTEN" =~ ^([0-9.]+|localhost):[0-9]+$ ]] || die "Ожидается IPv4:порт"
[[ "$PORT" =~ ^[0-9]{1,5}$ ]] && (( 10#$PORT >= 1 && 10#$PORT <= 65535 )) || die "Неверный UDP-порт"
PORT=$((10#$PORT))
[[ "$STATS_PORT" =~ ^[0-9]{1,5}$ ]] && (( 10#$STATS_PORT >= 1 && 10#$STATS_PORT <= 65535 )) || die "Неверный порт статистики"
STATS_PORT=$((10#$STATS_PORT))
[[ "$SNI" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ ]] || die "Проверьте HY2_SNI"
[[ -d "$UNIT_DIR" ]] || die "Нет каталога systemd"
if [[ $SKIP == 0 && -e "$CFG" && ! -s "$CFG" ]]; then die "Пустой config.yaml. Проверьте его вручную"; fi
fresh=0
if [[ $SKIP == 0 && ! -e "$CFG" ]]; then
  for f in "$CFG" "$CONF_DIR/server.key" "$CONF_DIR/server.crt"; do
    [[ ! -e "$f" && ! -L "$f" ]] || die "Найдены файлы Hysteria без конфигурации. Проверьте их вручную"
  done
  fresh=1
fi

install_deps() {
  if command -v apt-get >/dev/null; then
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ca-certificates curl openssl python3 python3-yaml iproute2
  elif command -v dnf >/dev/null || command -v yum >/dev/null; then
    "$(command -v dnf || command -v yum)" install -y ca-certificates curl openssl python3 python3-pyyaml iproute
  else die "Требуются Python 3, PyYAML, curl, openssl, ss"; fi
}
if ! /usr/bin/python3 -c 'import yaml' 2>/dev/null || ! command -v curl >/dev/null ||
   ! command -v openssl >/dev/null || ! command -v ss >/dev/null; then install_deps; fi
/usr/bin/python3 -c 'import sys, yaml; assert sys.version_info >= (3,8)' || die "Нужны системный Python 3.8+ и PyYAML"
for c in curl openssl ss; do command -v "$c" >/dev/null || die "Нет $c"; done

panel=hy2-panel.service
hy=hysteria-server.service
active() { systemctl is-active --quiet "$1"; }
enabled() { systemctl is-enabled --quiet "$1"; }
pa=0 pe=0 ha=0 he=0
active "$panel" && pa=1
enabled "$panel" && pe=1
active "$hy" && ha=1
enabled "$hy" && he=1
if (( fresh && ha )); then die "Активная Hysteria использует другую конфигурацию"; fi
if [[ $SKIP == 0 && ! -x /usr/local/bin/hysteria ]] && ! command -v hysteria >/dev/null; then
  (( fresh )) || die "Конфигурация существует, но Hysteria не найдена. Восстановите бинарный файл или задайте HY2_SKIP_SERVER=1"
fi
# Проверяем привязку TCP до создания пароля. Работающая панель проверяется после остановки.
check_ports() {
  /usr/bin/python3 - "$LISTEN" "$1" "$2" "$PORT" "$STATS_PORT" <<'PY'
import errno, ipaddress, socket, sys
host, port = sys.argv[1].split(':')
stats_port = int(sys.argv[5])
host = '127.0.0.1' if host == 'localhost' else str(ipaddress.IPv4Address(host))
if not 1 <= int(port) <= 65535:
    sys.exit('Неверный порт панели')
def check(family, kind, addr, p):
    with socket.socket(family, kind) as s:
        if family == socket.AF_INET6:
            s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        if kind == socket.SOCK_STREAM:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((addr, p))
            if kind == socket.SOCK_STREAM:
                s.listen(1)
        except OSError as e:
            sys.exit(f'Порт {p} недоступен ({e.strerror})')
if sys.argv[2] == '0':
    check(socket.AF_INET, socket.SOCK_STREAM, host, int(port))
if sys.argv[3] == '1':
    check(socket.AF_INET, socket.SOCK_DGRAM, '', int(sys.argv[4]))
    try:
        check(socket.AF_INET6, socket.SOCK_DGRAM, '::', int(sys.argv[4]))
    except OSError as e:
        if e.errno not in (errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL):
            sys.exit(f'Порт {sys.argv[4]} IPv6 недоступен ({e.strerror})')
    check(socket.AF_INET, socket.SOCK_STREAM, '127.0.0.1', stats_port)
    if int(port) == stats_port and host in ('127.0.0.1', '0.0.0.0'):
        sys.exit(f'Порт {stats_port} занят API статистики')
PY
}
check_ports "$pa" "$fresh"
tmp=$(mktemp -d)
files=()
panel_changed=0 hy_changed=0 done_ok=0
backup() {
  local file=$1 n=${#files[@]}
  [[ ! -L "$file" && ( ! -e "$file" || -f "$file" ) ]] || die "Нестандартный файл: $file"
  if [[ -e "$file" ]]; then cp -a -- "$file" "$tmp/$n"; fi
  printf '%s %s\n' "$n" "$file" >>"$tmp/files.txt"
  files+=("$file")
}
norm_url() {
  local u="$1"
  u="${u/#0.0.0.0:/127.0.0.1:}"
  u="${u/#localhost:/127.0.0.1:}"
  printf 'http://%s' "$u"
}
ready() {
  active "$panel" &&
    curl --noproxy '*' -fsS --max-time 2 "$1/api/session" 2>/dev/null |
    /usr/bin/python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(not (d.get("authed") is False and d.get("version")))' 2>/dev/null
}
wait_api() {
  for _ in {1..10}; do ready "$1" && return 0; sleep 1; done
  return 1
}
rollback() {
  local rc=$? n failed=0
  trap - EXIT INT TERM
  set +e
  if (( ! done_ok )); then
    echo "Установка прервана. Восстанавливаю файлы и службы." >&2
    if (( panel_changed )); then
      systemctl stop "$panel" 2>/dev/null || true
      (( pe )) || systemctl disable "$panel" 2>/dev/null
    fi
    if (( hy_changed )); then
      (( ha )) || systemctl stop "$hy" || failed=1
      (( he )) || systemctl disable "$hy" || failed=1
    fi
    for n in "${!files[@]}"; do
      if [[ -e "$tmp/$n" ]]; then cp -a -- "$tmp/$n" "${files[n]}" || failed=1
      else rm -f -- "${files[n]}" || failed=1; fi
    done
    systemctl daemon-reload || failed=1
    if (( panel_changed )); then
      if (( pe )); then systemctl enable "$panel" || failed=1; fi
      systemctl reset-failed "$panel" 2>/dev/null || true
      if (( pa )); then
        systemctl start "$panel" || failed=1
        if [[ "$old_listen" =~ ^([0-9.]+|localhost):[0-9]+$ ]]; then
          wait_api "$(norm_url "$old_listen")" || failed=1
        else
          active "$panel" || failed=1
        fi
      fi
    fi
    rc=1
  fi
  if (( failed )); then echo "Откат неполный. Резервные файлы: $tmp" >&2
  else rm -rf -- "$tmp"; fi
  exit "$rc"
}
trap rollback EXIT
trap 'exit 1' INT TERM
hy_bin=""
if (( ! SKIP )); then
  if (( fresh )); then
    mkdir -p "$CONF_DIR"
    for f in "$CFG" "$CONF_DIR/server.key" "$CONF_DIR/server.crt"; do backup "$f"; done
    if ! command -v hysteria >/dev/null && [[ ! -x /usr/local/bin/hysteria ]]; then
      echo "Установка Hysteria 2"
      curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 --max-time 90 https://get.hy2.sh/ -o "$tmp/install-hy.sh"
      [[ -s "$tmp/install-hy.sh" ]] && bash -n "$tmp/install-hy.sh" || die "Не удалось получить установщик Hysteria"
      if [[ -n "$INSTALLER_SHA" ]]; then
        printf '%s  %s\n' "$INSTALLER_SHA" "$tmp/install-hy.sh" | sha256sum -c - >/dev/null ||
          die "Несовпадение контрольной суммы установщика Hysteria"
      fi
      bash "$tmp/install-hy.sh"
    fi
    openssl req -x509 -nodes -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
      -keyout "$tmp/server.key" -out "$tmp/server.crt" -subj "/CN=$SNI" \
      -addext "subjectAltName=DNS:$SNI" -days 3650
    PIN=$(openssl x509 -noout -fingerprint -sha256 -in "$tmp/server.crt" | cut -d= -f2)
    RAW_HOST="${HY2_HOST:-$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || true)}"
    HOST=$(/usr/bin/python3 - "$RAW_HOST" "${HY2_HOST+1}" <<'PY'
import ipaddress, re, sys
val, explicit = sys.argv[1].strip(), bool(sys.argv[2])
if not val:
    sys.exit(0)
host_re = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
try:
    ipaddress.ip_address(val.strip("[]"))
    ok = True
except ValueError:
    ok = bool(host_re.match(val))
if not ok:
    if explicit:
        sys.exit("Неверный HY2_HOST")
    sys.exit(0)
print(val)
PY
)
    /usr/bin/python3 - "$CONF_DIR" "$PORT" "$SNI" "$STATS_PORT" >"$tmp/config.yaml" <<'PY'
import secrets, sys, yaml
base, port, sni, stats_port = sys.argv[1:]
masq_host = sni if sni.startswith('www.') or sni.count('.') >= 2 else 'www.' + sni
print(yaml.safe_dump({
    'listen': ':' + port,
    'tls': {'cert': base+'/server.crt', 'key': base+'/server.key'},
    'auth': {'type': 'userpass', 'userpass': {'user1': secrets.token_urlsafe(15)}},
    'masquerade': {'type': 'proxy', 'proxy': {'url': 'https://'+masq_host, 'rewriteHost': True}},
    'trafficStats': {'listen': '127.0.0.1:'+stats_port, 'secret': secrets.token_urlsafe(15)}
}, sort_keys=False))
PY
    group=$(systemctl show "$hy" -p Group --value)
    if [[ -z "$group" ]]; then
      service_user=$(systemctl show "$hy" -p User --value)
      group=$(id -gn "${service_user:-root}")
    fi
    install -m 640 -g "$group" "$tmp/server.key" "$CONF_DIR/server.key"
    install -m 644 "$tmp/server.crt" "$CONF_DIR/server.crt"
    install -m 640 -g "$group" "$tmp/config.yaml" "$CFG"
  fi
  hy_bin=$(command -v hysteria || echo /usr/local/bin/hysteria)
  "$hy_bin" version >/dev/null || die "Бинарный файл Hysteria не работает"
  hy_changed=1
  systemctl enable --now "$hy"
  sleep 2
  active "$hy" || die "Hysteria не запустилась, проверьте journalctl -u $hy"
  if (( fresh )); then
    ss -H -lun "sport = :$PORT" | grep -q . || die "Hysteria не слушает UDP $PORT"
  fi
fi

mkdir -p "$DEST" "$PANEL_DATA"
for f in "$DEST/server.py" "$DEST/index.html" "$UNIT"; do backup "$f"; done
panel_changed=1
if (( pa )); then systemctl stop "$panel"; check_ports 0 0; fi
backup "$PANEL_DATA/panel.json"
install -m 644 "$HERE/server.py" "$HERE/index.html" "$DEST/"
# Создание учётной записи вне systemd исключает печать пароля в журнал.
PW=$(cd "$DEST" && /usr/bin/python3 -B - "$PANEL_DATA" "$RESET" "$fresh" "${HOST:-}" "$SNI" "${PIN:-}" "$CFG" "$SKIP" "$hy_bin" <<'PY'
import sys, secrets
from pathlib import Path
from server import Panel, hash_password
data, reset, fresh, host, sni, pin, cfg, skip, hy_bin = sys.argv[1:]
existing = (Path(data)/'panel.json').exists()
p = Panel(Path(data))
if not existing and skip == '0':
    p.data['config_path'] = cfg
    if hy_bin:
        p.data['binary'] = hy_bin
if fresh == '1':
    p.data.update(sni=sni, pin_sha256=pin, insecure=False)
    if host and not p.data.get('public_host'):
        p.data['public_host'] = host
if reset == '1' and not p.first_password:
    p.first_password = secrets.token_urlsafe(16)
    p.data.update(password_hash=hash_password(p.first_password), secret=secrets.token_hex(32))
if not existing or reset == '1' or fresh == '1':
    p.save()
print(p.first_password or '')
PY
)
cat > "$UNIT" <<EOF
[Unit]
Description=Hy2 Panel
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 $DEST/server.py --listen $LISTEN --data $PANEL_DATA
Restart=on-failure
UMask=0077
User=root

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$panel"
systemctl restart "$panel"
url="$(norm_url "$LISTEN")"
wait_api "$url" || die "Нет ответа от API панели, проверьте journalctl -u $panel"
if (( ! SKIP )); then active "$hy" || die "Hysteria остановилась"; fi
done_ok=1
if (( fresh )) && command -v ufw >/dev/null && LC_ALL=C ufw status | grep -q 'Status: active'; then
  ufw allow "$PORT/udp" || echo "Предупреждение: не удалось добавить правило UFW для UDP $PORT" >&2
fi
echo "Hy2 Panel установлена: $url"
if [[ -n "$PW" ]]; then echo "Пароль администратора: $PW"
else echo "Пароль сохранён. Для сброса запустите sudo ./install.sh --reset-password"; fi
if [[ "$LISTEN" == 127.0.0.1:* || "$LISTEN" == localhost:* ]]; then
  echo "SSH-туннель: ssh -L ${LISTEN##*:}:127.0.0.1:${LISTEN##*:} root@<адрес сервера>"
fi
if (( fresh )); then echo "Hysteria 2: UDP $PORT, user1. Ссылка доступна в панели."; fi
