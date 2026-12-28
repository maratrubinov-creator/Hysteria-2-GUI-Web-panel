#!/usr/bin/env bash
# sudo ./install.sh --domain panel.example.com [127.0.0.1:8787] [--path KEY | --rotate-path] [--reset-password]
set -euo pipefail
die() { echo "Ошибка: $*" >&2; exit 1; }
usage() {
  cat <<'EOF'
Использование: sudo ./install.sh --domain panel.example.com [127.0.0.1:8787] [--path KEY | --rotate-path] [--reset-password]
  --domain-tls         Перевести существующую Hysteria с server.crt на сертификат домена
Переменные окружения:
  HY2_SELF_SIGNED      1 для прежнего режима на чистой установке
  HY2_PANEL_DOMAIN     Домен для веб-панели (если не указан — запрашивается интерактивно)
  HY2_PANEL_PATH       Секретный ключ пути URL (8–64 символа [A-Za-z0-9_-]; по умолчанию случайный)
  HY2_MASQ_DIR         Каталог страницы маскировки (по умолчанию /var/www/masq)
  HY2_PANEL_EMAIL      Email для сертификатов Let's Encrypt (опционально)
  HY2_PANEL_TLS        acme (по умолчанию) или internal (локальный CA Caddy для тестов)
  HY2_SKIP_CADDY       0 (по умолчанию) или 1 (не ставить и не настраивать Caddy)
  HY2_PORT             UDP-порт Hysteria 2 (по умолчанию 443)
  HY2_STATS_PORT       TCP-порт API статистики на 127.0.0.1 (по умолчанию 9999)
  HY2_SNI              SNI самоподписанного сертификата Hysteria (по умолчанию bing.com)
  HY2_HOST             Внешний адрес сервера для клиентских ссылок (автоопределение)
  HY2_SKIP_SERVER      0 (по умолчанию) или 1 (установка/обновление только панели)
  HY2_INSTALLER_SHA256 Опциональная проверка SHA-256 скрипта get.hy2.sh
EOF
}
[[ $EUID == 0 ]] || die "Запустите sudo ./install.sh"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_DIR="${HY2_CONF_DIR:-/etc/hysteria}"
PANEL_DATA="${PANEL_DATA:-/etc/hy2-panel}"
DEST="${PANEL_DEST:-/opt/hy2-panel}"
UNIT_DIR="${UNIT_DIR:-/etc/systemd/system}"
UNIT="$UNIT_DIR/hy2-panel.service"
CADDYFILE="${CADDYFILE:-/etc/caddy/Caddyfile}"
MASQ_DIR="${HY2_MASQ_DIR:-/var/www/masq}"
UPDATE_BIN="${HY2_UPDATE_BIN:-/usr/local/bin/hy2-panel-update}"
CFG="$CONF_DIR/config.yaml"
PORT="${HY2_PORT:-443}"
STATS_PORT="${HY2_STATS_PORT:-9999}"
SNI="${HY2_SNI:-bing.com}"
SKIP="${HY2_SKIP_SERVER:-0}"
SKIP_CADDY="${HY2_SKIP_CADDY:-0}"
DOMAIN="${HY2_PANEL_DOMAIN:-}"
PANEL_PATH="${HY2_PANEL_PATH:-}"
PANEL_PATH_EXPLICIT="${HY2_PANEL_PATH:-}"
PANEL_EMAIL="${HY2_PANEL_EMAIL:-}"
PANEL_TLS_EXPLICIT="${HY2_PANEL_TLS:-}"
PANEL_TLS="${HY2_PANEL_TLS:-acme}"
INSTALLER_SHA="${HY2_INSTALLER_SHA256:-}"
LISTEN=""
RESET=0
ROTATE_PATH=0
migrate=0
domain_tls=0
timer_changed=0
refresh_tls=0
change_domain=0
previous_slot=""
timer_active=0
timer_enabled=0
expect_domain=0
expect_path=0
for arg in "$@"; do
  if (( expect_domain )); then
    DOMAIN="$arg"
    expect_domain=0
    continue
  fi
  if (( expect_path )); then
    PANEL_PATH="$arg"
    PANEL_PATH_EXPLICIT="$arg"
    expect_path=0
    continue
  fi
  case "$arg" in
    -h|--help) usage; exit 0 ;;
    --domain-tls) migrate=1 ;;
    --reset-password) RESET=1 ;;
    --rotate-path) ROTATE_PATH=1 ;;
    --domain) expect_domain=1 ;;
    --domain=*) DOMAIN="${arg#--domain=}" ;;
    --path) expect_path=1 ;;
    --path=*) PANEL_PATH="${arg#--path=}"; PANEL_PATH_EXPLICIT="$PANEL_PATH" ;;
    -*) die "Неизвестный параметр: $arg" ;;
    *) [[ -z "$LISTEN" ]] || die "Укажите только один адрес"; LISTEN="$arg" ;;
  esac
done
(( ! expect_domain )) || die "Укажите значение после --domain"
(( ! expect_path )) || die "Укажите значение после --path"
[[ "$SKIP" == 0 || "$SKIP" == 1 ]] || die "HY2_SKIP_SERVER должен быть 0 или 1"
[[ "$SKIP_CADDY" == 0 || "$SKIP_CADDY" == 1 ]] || die "HY2_SKIP_CADDY должен быть 0 или 1"
[[ "$PANEL_TLS" == acme || "$PANEL_TLS" == internal ]] || die "HY2_PANEL_TLS должен быть acme или internal"
for path in "$CONF_DIR" "$PANEL_DATA" "$DEST" "$UNIT_DIR" "$CADDYFILE" "$MASQ_DIR" "$UPDATE_BIN"; do
  [[ "$path" =~ ^/[a-zA-Z0-9_./-]+$ && "$path/" != */../* ]] || die "Проверьте пути установки"
done
if [[ -n "$PANEL_EMAIL" && ! "$PANEL_EMAIL" =~ ^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$ ]]; then
  die "Проверьте HY2_PANEL_EMAIL"
fi
[[ -s "$HERE/server.py" && -s "$HERE/index.html" ]] || die "Нет файлов панели"
command -v systemctl >/dev/null && [[ -d /run/systemd/system ]] || die "Требуется запущенный systemd"
exec 9>/run/hy2-panel-install.lock
flock -n 9 || die "Установка уже выполняется"

old_listen=""
if [[ -f "$UNIT" ]]; then
  old_listen=$(awk '/^ExecStart=/ {for(i=1;i<=NF;i++){if($i=="--listen" && i<NF) print $(i+1); else if($i~/^--listen=/) print substr($i,10)}}' "$UNIT")
  LISTEN=${LISTEN:-$old_listen}
  [[ -n "$LISTEN" ]] || die "Укажите адрес существующей панели явно"
fi
LISTEN=${LISTEN:-127.0.0.1:8787}
[[ "$LISTEN" =~ ^([0-9.]+|localhost):[0-9]+$ ]] || die "Ожидается IPv4:порт"
if [[ "$SKIP_CADDY" == 0 && ! "$LISTEN" =~ ^(127\.0\.0\.1|localhost):[0-9]+$ ]]; then
  die "При работе через Caddy адрес панели должен быть локальным (127.0.0.1:порт)"
fi

old_domain=""
old_tls=""
old_path=""
if [[ -f "$CADDYFILE" ]] && grep -qx '# Managed by hy2-panel' "$CADDYFILE"; then
  old_domain=$(awk '/^# hy2-panel-domain:/ {print $3; exit}' "$CADDYFILE")
  old_tls=$(awk '/^# hy2-panel-tls:/ {print $3; exit}' "$CADDYFILE")
  old_path=$(awk '/^# hy2-panel-path:/ {print $3; exit}' "$CADDYFILE")
fi
if [[ -z "$PANEL_TLS_EXPLICIT" && ( "$old_tls" == acme || "$old_tls" == internal ) ]]; then
  PANEL_TLS="$old_tls"
fi
if [[ "$SKIP_CADDY" == 0 ]]; then
  DOMAIN="${DOMAIN:-$old_domain}"
  if [[ -z "$DOMAIN" ]]; then
    if [[ -t 0 ]]; then
      read -r -p "Домен для веб-панели (например panel.example.com): " DOMAIN
    else
      die "Укажите домен панели: sudo ./install.sh --domain panel.example.com (или HY2_PANEL_DOMAIN=...)"
    fi
  fi
  DOMAIN="${DOMAIN,,}"
  DOMAIN="${DOMAIN%.}"
  [[ "$DOMAIN" =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$ && ! "$DOMAIN" =~ ^[0-9.]+$ ]] ||
    die "Неверный домен панели: $DOMAIN"
  if (( ROTATE_PATH )) && [[ -z "$PANEL_PATH_EXPLICIT" ]]; then
    PANEL_PATH=""
  else
    PANEL_PATH="${PANEL_PATH:-$old_path}"
  fi
fi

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

if (( migrate )); then
  [[ $fresh == 0 && $SKIP == 0 && $SKIP_CADDY == 0 && $PANEL_TLS == acme && -s "$CFG" && -s "$PANEL_DATA/panel.json" && "$old_domain" == "$DOMAIN" ]] ||
    die "--domain-tls требует установленную панель с тем же доменом и публичным HTTPS"
  domain_tls=1
elif [[ $fresh == 1 && $SKIP_CADDY == 0 && $PANEL_TLS == acme && ${HY2_SELF_SIGNED:-0} == 0 ]]; then
  domain_tls=1
fi
timer=hy2-domain-tls.timer
if (( domain_tls )); then
  [[ -f "$HERE/sync_tls.py" && ! -e "$UNIT_DIR/$timer" && ! -e "$UNIT_DIR/hy2-domain-tls.service" ]] ||
    die "Проверьте sync_tls.py и существующий таймер сертификата"
  SNI="$DOMAIN"
elif [[ -e "$UNIT_DIR/$timer" && $SKIP_CADDY == 0 && ( "$DOMAIN" != "$old_domain" || $PANEL_TLS != acme ) ]]; then
  if [[ "$PANEL_TLS" != acme ]]; then
    die "Для смены режима TLS сначала отключите сертификат домена Hysteria"
  fi
  if [[ ${HY2_WEB_UPDATE:-0} == 1 ]]; then
    die "Смена домена через веб-обновление не поддерживается"
  fi
  if [[ "$SKIP" == 1 ]]; then
    die "Для смены домена с сертификатом Hysteria запустите без HY2_SKIP_SERVER=1: sudo ./install.sh --domain $DOMAIN"
  fi
  [[ $fresh == 0 && -s "$HERE/sync_tls.py" && -s "$CFG" && -s "$PANEL_DATA/panel.json" ]] ||
    die "Проверьте sync_tls.py и текущую конфигурацию перед сменой домена"
  change_domain=1
  refresh_tls=1
  previous_slot=$(readlink "$CONF_DIR/caddy-tls/current") || die "Нет текущего сертификата"
  [[ "$previous_slot" == a || "$previous_slot" == b ]] || die "Нестандартный каталог TLS"
  if systemctl is-active --quiet "$timer"; then timer_active=1; fi
  if systemctl is-enabled --quiet "$timer"; then timer_enabled=1; fi
fi

if [[ ${HY2_WEB_UPDATE:-0} == 1 ]]; then
  [[ $fresh == 0 && $SKIP == 0 && $SKIP_CADDY == 0 && -n "$old_domain" && "$old_domain" == "$DOMAIN" && -s "$PANEL_DATA/panel.json" ]] ||
    die "Требуется штатная установленная панель"
  if [[ -f "$UNIT_DIR/$timer" ]]; then
    [[ -s "$HERE/sync_tls.py" && -f "$UNIT_DIR/hy2-domain-tls.service" ]] || die "Неполный комплект TLS"
    refresh_tls=1
    previous_slot=$(readlink "$CONF_DIR/caddy-tls/current") || die "Нет текущего сертификата"
    [[ "$previous_slot" == a || "$previous_slot" == b ]] || die "Нестандартный каталог TLS"
    if systemctl is-active --quiet "$timer"; then timer_active=1; fi
    if systemctl is-enabled --quiet "$timer"; then timer_enabled=1; fi
  fi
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

if [[ "$SKIP_CADDY" == 0 ]]; then
  if [[ -z "$PANEL_PATH" ]]; then
    PANEL_PATH=$(/usr/bin/python3 -c 'import secrets; print(secrets.token_hex(12))')
  fi
  PANEL_PATH="${PANEL_PATH#/}"
  PANEL_PATH="${PANEL_PATH%/}"
  [[ "$PANEL_PATH" =~ ^[A-Za-z0-9_-]{8,64}$ ]] ||
    die "Ключ пути должен содержать от 8 до 64 символов: латиница, цифры, _ или -"
fi

panel=hy2-panel.service
hy=hysteria-server.service
caddy_svc=caddy.service
active() { systemctl is-active --quiet "$1"; }
enabled() { systemctl is-enabled --quiet "$1"; }
pa=0 pe=0 ha=0 he=0 ca=0 ce=0
active "$panel" && pa=1
enabled "$panel" && pe=1
active "$hy" && ha=1
enabled "$hy" && he=1
active "$caddy_svc" && ca=1
enabled "$caddy_svc" && ce=1
if (( fresh && ha )); then die "Активная Hysteria использует другую конфигурацию"; fi
if [[ $SKIP == 0 && ! -x /usr/local/bin/hysteria ]] && ! command -v hysteria >/dev/null; then
  (( fresh )) || die "Конфигурация существует, но Hysteria не найдена. Восстановите бинарный файл или задайте HY2_SKIP_SERVER=1"
fi
# Проверяем привязку портов до создания пароля. Работающая панель проверяется после остановки.
check_ports() {
  /usr/bin/python3 - "$LISTEN" "$1" "$2" "$PORT" "$STATS_PORT" "$SKIP_CADDY" "$ca" <<'PY'
import errno, ipaddress, socket, sys
host, port = sys.argv[1].split(':')
panel_active, is_fresh = sys.argv[2], sys.argv[3]
hy_port, stats_port = int(sys.argv[4]), int(sys.argv[5])
skip_caddy, caddy_active = sys.argv[6], sys.argv[7]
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
            proto = 'TCP' if kind == socket.SOCK_STREAM else 'UDP'
            ip = 'IPv6' if family == socket.AF_INET6 else 'IPv4'
            sys.exit(f'Порт {p} недоступен ({proto}, {ip}, {e.strerror})')
if panel_active == '0':
    check(socket.AF_INET, socket.SOCK_STREAM, host, int(port))
if is_fresh == '1':
    check(socket.AF_INET, socket.SOCK_DGRAM, '', hy_port)
    try:
        check(socket.AF_INET6, socket.SOCK_DGRAM, '::', hy_port)
    except OSError as e:
        if e.errno not in (errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL):
            sys.exit(f'Порт {hy_port} IPv6 недоступен ({e.strerror})')
    check(socket.AF_INET, socket.SOCK_STREAM, '127.0.0.1', stats_port)
    if int(port) == stats_port and host in ('127.0.0.1', '0.0.0.0'):
        sys.exit(f'Порт {stats_port} занят API статистики')
if skip_caddy == '0' and caddy_active == '0':
    check(socket.AF_INET, socket.SOCK_STREAM, '0.0.0.0', 80)
    check(socket.AF_INET, socket.SOCK_STREAM, '0.0.0.0', 443)
PY
}
check_ports "$pa" "$fresh"
tmp=$(mktemp -d)
files=()
panel_changed=0 hy_changed=0 caddy_changed=0 done_ok=0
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
wait_caddy_internal() {
  local dom="$1" path_key="$2"
  for _ in {1..10}; do
    active "$caddy_svc" &&
      curl --noproxy '*' --resolve "$dom:443:127.0.0.1" -k -fsS --max-time 3 "https://$dom/$path_key/api/session" 2>/dev/null |
      /usr/bin/python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(not (d.get("authed") is False and d.get("version")))' 2>/dev/null &&
      return 0
    sleep 1
  done
  return 1
}
install_caddy() {
  echo "Установка Caddy"
  if command -v apt-get >/dev/null; then
    apt-get update -qq
    if apt-cache show caddy >/dev/null 2>&1; then
      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq caddy
    else
      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https curl gnupg
      curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 --max-time 30 \
        https://dl.cloudsmith.io/public/caddy/stable/gpg.key -o "$tmp/caddy.gpg"
      gpg --batch --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg "$tmp/caddy.gpg"
      curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 --max-time 30 \
        https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt -o /etc/apt/sources.list.d/caddy-stable.list
      chmod 644 /usr/share/keyrings/caddy-stable-archive-keyring.gpg /etc/apt/sources.list.d/caddy-stable.list
      apt-get update -qq
      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq caddy
    fi
  elif command -v dnf >/dev/null; then
    dnf install -y 'dnf-command(copr)' || true
    dnf copr enable -y @caddy/caddy || true
    dnf install -y caddy
  elif command -v yum >/dev/null; then
    yum install -y yum-plugin-copr || true
    yum copr enable -y @caddy/caddy || true
    yum install -y caddy
  else
    die "Не удалось автоматически установить Caddy. Установите его вручную или задайте HY2_SKIP_CADDY=1"
  fi
}
rollback() {
  local rc=$? n failed=0
  trap - EXIT INT TERM
  set +e
  if (( ! done_ok )); then
    echo "Установка прервана. Восстанавливаю файлы и службы." >&2
    if (( timer_changed )); then
      systemctl disable --now "$timer" 2>/dev/null || true
    fi
    if (( caddy_changed )); then
      (( ca )) || systemctl stop "$caddy_svc" 2>/dev/null || failed=1
      (( ce )) || systemctl disable "$caddy_svc" 2>/dev/null || failed=1
    fi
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
    if (( refresh_tls && timer_changed )); then
      ln -sfn "$previous_slot" "$CONF_DIR/caddy-tls/current" || failed=1
      if (( timer_enabled )); then systemctl enable "$timer" || failed=1; fi
      if (( timer_active )); then systemctl start "$timer" || failed=1; fi
    fi
    if (( (migrate || change_domain) && timer_changed && ha )); then systemctl restart "$hy" || failed=1; fi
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
    if (( caddy_changed && ca )); then
      systemctl reset-failed "$caddy_svc" 2>/dev/null || true
      systemctl restart "$caddy_svc" || failed=1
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
    if (( domain_tls )); then
      PIN=""
    else
    openssl req -x509 -nodes -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
      -keyout "$tmp/server.key" -out "$tmp/server.crt" -subj "/CN=$SNI" \
      -addext "subjectAltName=DNS:$SNI" -days 3650
    PIN=$(openssl x509 -noout -fingerprint -sha256 -in "$tmp/server.crt" | cut -d= -f2)
    fi
    if (( domain_tls )); then
      RAW_HOST="${HY2_HOST:-$DOMAIN}"
    else
      RAW_HOST="${HY2_HOST:-$(curl -fsS --max-time 5 https://api.ipify.org 2>/dev/null || true)}"
    fi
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
    /usr/bin/python3 - "$CONF_DIR" "$PORT" "$SNI" "$STATS_PORT" "$domain_tls" >"$tmp/config.yaml" <<'PY'
import secrets, sys, yaml
base, port, sni, stats_port, managed = sys.argv[1:]
masq_host = sni if sni.startswith('www.') or sni.count('.') >= 2 else 'www.' + sni
print(yaml.safe_dump({
    'listen': ':' + port,
    'tls': ({'cert': base+'/caddy-tls/current/chain.crt', 'key': base+'/caddy-tls/current/server.key'}
            if managed == '1' else {'cert': base+'/server.crt', 'key': base+'/server.key'}),
    'auth': {'type': 'userpass', 'userpass': {'user1': secrets.token_urlsafe(15)}},
    'masquerade': {'type': 'proxy', 'proxy': {'url': 'https://'+(sni if managed == '1' else masq_host), 'rewriteHost': True}},
    'trafficStats': {'listen': '127.0.0.1:'+stats_port, 'secret': secrets.token_urlsafe(15)}
}, sort_keys=False))
PY
    group=$(systemctl show "$hy" -p Group --value)
    if [[ -z "$group" ]]; then
      service_user=$(systemctl show "$hy" -p User --value)
      group=$(id -gn "${service_user:-root}")
    fi
    if (( ! domain_tls )); then
      install -m 640 -g "$group" "$tmp/server.key" "$CONF_DIR/server.key"
      install -m 644 "$tmp/server.crt" "$CONF_DIR/server.crt"
    fi
    install -m 640 -g "$group" "$tmp/config.yaml" "$CFG"
  fi
  hy_bin=$(command -v hysteria || echo /usr/local/bin/hysteria)
  "$hy_bin" version >/dev/null || die "Бинарный файл Hysteria не работает"
  hy_changed=1
  if (( ! domain_tls )); then
  systemctl enable --now "$hy"
  sleep 2
  active "$hy" || die "Hysteria не запустилась, проверьте journalctl -u $hy"
  if (( fresh )); then
    ss -H -lun "sport = :$PORT" | grep -q . || die "Hysteria не слушает UDP $PORT"
  fi
  fi
fi

mkdir -p "$DEST" "$PANEL_DATA" "$(dirname "$UPDATE_BIN")"
for f in "$DEST/server.py" "$DEST/index.html" "$UNIT" "$UPDATE_BIN"; do backup "$f"; done
panel_changed=1
if (( pa )); then systemctl stop "$panel"; check_ports 0 0; fi
backup "$PANEL_DATA/panel.json"
install -m 644 "$HERE/server.py" "$HERE/index.html" "$DEST/"
cat >"$tmp/hy2-panel-update" <<'UPD'
#!/usr/bin/env bash
# CLI-обновление Hy2 Panel до последнего (или указанного --tag vX.Y.Z) релиза.
set -euo pipefail
die() { echo "Ошибка: $*" >&2; exit 1; }
[[ $EUID == 0 ]] || die "Запустите sudo hy2-panel-update"
REPO="maratrubinov-creator/Hysteria-2-GUI-Web-panel"
TAG=""
PASS=()
expect_tag=0
for arg in "$@"; do
  if (( expect_tag )); then
    TAG="$arg"
    expect_tag=0
    continue
  fi
  case "$arg" in
    --tag) expect_tag=1 ;;
    --tag=*) TAG="${arg#--tag=}" ;;
    *) PASS+=("$arg") ;;
  esac
done
(( ! expect_tag )) || die "Укажите значение после --tag"
if [[ -z "$TAG" ]]; then
  TAG=$(curl --proto '=https' --proto-redir '=https' -fsSL --max-time 15 \
    -H 'Accept: application/vnd.github+json' \
    "https://api.github.com/repos/$REPO/releases/latest" |
    /usr/bin/python3 -c 'import json,sys; print(json.load(sys.stdin).get("tag_name",""))')
fi
[[ "$TAG" =~ ^v[0-9]+(\.[0-9]+)+$ ]] || die "Некорректный тег релиза: $TAG"
echo "Загрузка Hy2 Panel $TAG..."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
curl --proto '=https' --proto-redir '=https' -fsSL --retry 2 --max-time 60 \
  -H 'Accept: application/vnd.github+json' \
  "https://api.github.com/repos/$REPO/tarball/$TAG" -o "$tmp/release.tar.gz"
mkdir "$tmp/src"
tar -xzf "$tmp/release.tar.gz" -C "$tmp/src" --strip-components=1
[[ -s "$tmp/src/install.sh" && -s "$tmp/src/server.py" && -s "$tmp/src/index.html" ]] ||
  die "В архиве отсутствуют необходимые файлы"
sums_code=$(curl --proto '=https' --proto-redir '=https' -sSL --max-time 15 \
  -w '%{http_code}' -o "$tmp/SHA256SUMS" \
  "https://github.com/$REPO/releases/download/$TAG/SHA256SUMS" || echo "000")
if [[ "$sums_code" == 200 ]]; then
  for file in server.py index.html install.sh sync_tls.py; do
    awk -v file="$file" 'length($1)==64 && $2==file {found=1} END {exit !found}' "$tmp/SHA256SUMS" ||
      die "Нет контрольной суммы $file"
  done
  (cd "$tmp/src" && sha256sum -c "$tmp/SHA256SUMS") || die "Несовпадение контрольной суммы SHA-256"
else
  die "Не удалось проверить контрольные суммы релиза (HTTP $sums_code)"
fi
bash -n "$tmp/src/install.sh" || die "Ошибка синтаксиса install.sh"
/usr/bin/python3 -m py_compile "$tmp/src/server.py" || die "Ошибка синтаксиса server.py"
bash "$tmp/src/install.sh" "${PASS[@]}"
UPD
install -m 755 "$tmp/hy2-panel-update" "$UPDATE_BIN"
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
    if host and (not pin or not p.data.get('public_host')):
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
ExecStart=/usr/bin/python3 $DEST/server.py --listen $LISTEN --data $PANEL_DATA --trust-proxy
Restart=on-failure
UMask=0077
User=root
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=$PANEL_DATA $CONF_DIR $DEST
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$panel"
systemctl restart "$panel"
url="$(norm_url "$LISTEN")"
wait_api "$url" || die "Нет ответа от API панели, проверьте journalctl -u $panel"
if (( ! SKIP && ! domain_tls )); then active "$hy" || die "Hysteria остановилась"; fi

if [[ "$SKIP_CADDY" == 0 ]]; then
  caddy_installed_now=0
  if ! command -v caddy >/dev/null; then
    install_caddy
    caddy_installed_now=1
  fi
  if (( ! caddy_installed_now )) && [[ -s "$CADDYFILE" ]] &&
     ! grep -qx '# Managed by hy2-panel' "$CADDYFILE" &&
     ! grep -q 'The Caddyfile is an easy way to configure your Caddy web server\.' "$CADDYFILE"; then
    die "Найден пользовательский $CADDYFILE. Настройте проксирование на $LISTEN вручную или задайте HY2_SKIP_CADDY=1"
  fi
  mkdir -p "$(dirname "$CADDYFILE")" "$MASQ_DIR"
  chmod 755 "$MASQ_DIR"
  if [[ ! -e "$MASQ_DIR/index.html" ]]; then
    backup "$MASQ_DIR/index.html"
    cat >"$tmp/masq-index.html" <<'HTML'
<!DOCTYPE html><html><head><meta charset="utf-8"><title>Please wait</title><style>body{background:#080808;height:100vh;margin:0;display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:sans-serif}.dots{display:flex;gap:15px;margin-bottom:30px}.d{width:20px;height:20px;background:#fff;border-radius:50%;animation:b 1.4s infinite ease-in-out both}.d:nth-child(1){animation-delay:-0.32s}.d:nth-child(2){animation-delay:-0.16s}@keyframes b{0%,80%,100%{transform:scale(0);opacity:0.2}40%{transform:scale(1);opacity:1}}.t{color:#555;font-size:14px;letter-spacing:2px;font-weight:600}</style></head><body><div class="dots"><div class="d"></div><div class="d"></div><div class="d"></div></div><div class="t">RETRYING CONNECTION</div></body></html>
HTML
    install -m 644 "$tmp/masq-index.html" "$MASQ_DIR/index.html"
  fi
  backup "$CADDYFILE"
  backend_addr="${LISTEN/#localhost:/127.0.0.1:}"
  {
    echo "# Managed by hy2-panel"
    echo "# hy2-panel-domain: $DOMAIN"
    echo "# hy2-panel-tls: $PANEL_TLS"
    echo "# hy2-panel-path: $PANEL_PATH"
    echo "{"
    echo "    servers {"
    echo "        protocols h1 h2"
    echo "    }"
    if [[ -n "$PANEL_EMAIL" ]]; then
      echo "    email $PANEL_EMAIL"
    fi
    echo "}"
    echo ""
    echo "$DOMAIN {"
    if [[ "$PANEL_TLS" == internal ]]; then
      echo "    tls internal"
    elif (( domain_tls )) || [[ -f "$UNIT_DIR/$timer" ]]; then
      echo "    tls {"
      echo "        issuer acme {"
      echo "            dir https://acme-v02.api.letsencrypt.org/directory"
      echo "        }"
      echo "    }"
    fi
    echo "    redir /$PANEL_PATH /$PANEL_PATH/ 308"
    echo "    handle_path /$PANEL_PATH/* {"
    echo "        reverse_proxy $backend_addr {"
    echo "            header_up X-Forwarded-Prefix /$PANEL_PATH"
    echo "        }"
    echo "    }"
    echo "    handle {"
    echo "        root * $MASQ_DIR"
    echo "        try_files {path} /index.html"
    echo "        file_server"
    echo "    }"
    echo "}"
  } >"$tmp/Caddyfile"
  caddy validate --config "$tmp/Caddyfile" --adapter caddyfile >/dev/null || die "Ошибка конфигурации Caddy"
  caddy_group=$(systemctl show "$caddy_svc" -p Group --value 2>/dev/null || true)
  if [[ -z "$caddy_group" ]]; then
    caddy_user=$(systemctl show "$caddy_svc" -p User --value 2>/dev/null || true)
    if [[ -n "$caddy_user" ]]; then
      caddy_group=$(id -gn "$caddy_user" 2>/dev/null || true)
    fi
  fi
  caddy_changed=1
  if [[ -n "$caddy_group" ]]; then
    install -m 640 -g "$caddy_group" "$tmp/Caddyfile" "$CADDYFILE"
  else
    install -m 644 "$tmp/Caddyfile" "$CADDYFILE"
  fi
  systemctl enable "$caddy_svc"
  systemctl restart "$caddy_svc"
  active "$caddy_svc" || die "Caddy не запустился, проверьте journalctl -u $caddy_svc"
  ss -H -ltn 'sport = :443' | grep -q . || die "Caddy не слушает TCP 443"
  if [[ "$PANEL_TLS" == internal ]]; then
    wait_caddy_internal "$DOMAIN" "$PANEL_PATH" || die "Нет HTTPS-ответа через Caddy на https://$DOMAIN/$PANEL_PATH/api/session"
  fi
fi

if [[ ${HY2_WEB_UPDATE:-0} != 1 ]] && command -v ufw >/dev/null && LC_ALL=C ufw status | grep -q 'Status: active'; then
  if (( fresh )); then
    ufw allow "$PORT/udp" || echo "Предупреждение: не удалось добавить правило UFW для UDP $PORT" >&2
  fi
  if [[ "$SKIP_CADDY" == 0 ]]; then
    ufw allow 80/tcp || echo "Предупреждение: не удалось добавить правило UFW для TCP 80" >&2
    ufw allow 443/tcp || echo "Предупреждение: не удалось добавить правило UFW для TCP 443" >&2
  fi
fi
if (( domain_tls || refresh_tls )); then
  if (( refresh_tls )); then
    timer_changed=1
    systemctl stop "$timer"
    systemctl stop hy2-domain-tls.service
    previous_slot=$(readlink "$CONF_DIR/caddy-tls/current")
  fi
  for f in "$DEST/sync_tls.py" "$UNIT_DIR/hy2-domain-tls.service" "$UNIT_DIR/$timer"; do backup "$f"; done
  install -m 644 "$HERE/sync_tls.py" "$DEST/sync_tls.py"
  cat >"$UNIT_DIR/hy2-domain-tls.service" <<EOF
[Unit]
Description=Refresh verified Hysteria TLS certificate from Caddy
After=caddy.service

[Service]
Type=oneshot
UMask=0077
ExecStart=/usr/bin/python3 -B "$DEST/sync_tls.py" "$CONF_DIR" "$DOMAIN"
EOF
  cat >"$UNIT_DIR/$timer" <<EOF
[Timer]
OnBootSec=5min
OnUnitActiveSec=1h

[Install]
WantedBy=timers.target
EOF
  echo "Ожидаю сертификат Let's Encrypt (до 180 секунд)"
  /usr/bin/python3 -B "$DEST/sync_tls.py" "$CONF_DIR" "$DOMAIN" --wait 180
  if (( migrate )); then
    systemctl stop "$panel"
    backup "$CFG"
    /usr/bin/python3 -B "$DEST/sync_tls.py" "$CONF_DIR" "$DOMAIN" --migrate "$PANEL_DATA"
    systemctl start "$panel"
    wait_api "$url" || die "Панель не запустилась"
  elif (( change_domain )); then
    systemctl stop "$panel"
    backup "$CFG"
    (cd "$DEST" && /usr/bin/python3 -B - "$PANEL_DATA" "$CFG" "$old_domain" "$DOMAIN" <<'PY'
from pathlib import Path
import sys, yaml
from server import Panel, read_hy_config, write_hy_config, validate
data_dir, cfg_path, old_dom, new_dom = sys.argv[1:]
p = Panel(Path(data_dir))
cfg, _, exists = read_hy_config(p)
if exists and isinstance(cfg, dict):
    masq = cfg.get("masquerade")
    if isinstance(masq, dict) and masq.get("type") == "proxy" and isinstance(masq.get("proxy"), dict):
        if masq["proxy"].get("url") == f"https://{old_dom}":
            masq["proxy"]["url"] = f"https://{new_dom}"
            raw = yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True)
            if validate(raw)[0]:
                write_hy_config(p, raw)
pub = (p.data.get("public_host") or "").strip()
updates = {"sni": new_dom, "pin_sha256": "", "insecure": False}
if not pub or pub == old_dom:
    updates["public_host"] = new_dom
p.data.update(updates)
p.save()
PY
    )
    systemctl start "$panel"
    wait_api "$url" || die "Панель не запустилась"
  fi
  systemctl daemon-reload
  timer_changed=1
  if (( ! refresh_tls || change_domain )); then
    systemctl enable "$hy"
    systemctl restart "$hy"
    sleep 2
  fi
  active "$hy" || die "Hysteria не запустилась с сертификатом домена"
  if (( fresh )); then
    ss -H -lun "sport = :$PORT" | grep -q . || die "Hysteria не слушает UDP $PORT"
  fi
  systemctl enable --now "$timer"
  active "$timer" || die "Таймер сертификата не запустился"
  if [[ ${HY2_WEB_UPDATE:-0} == 1 ]]; then
    (cd "$DEST" && /usr/bin/python3 -B - "$PANEL_DATA" <<'PY'
from pathlib import Path
import sys
from server import Panel, test_hy_connection
result = test_hy_connection(Panel(Path(sys.argv[1])))
if not result["ok"] or result["latency_ms"] is None:
    sys.exit("Не удалось подтвердить локальное TLS-подключение")
PY
    )
  fi
  echo "Hysteria использует сертификат $DOMAIN. Импортируйте новые ссылки из панели."
fi
if [[ ${HY2_WEB_UPDATE:-0} == 1 ]]; then
  wait_api "$url" || die "Панель не отвечает после обновления"
  if ! active "$caddy_svc" || ! active "$hy"; then die "Не все службы запустились"; fi
fi
done_ok=1
if [[ "$SKIP_CADDY" == 0 ]]; then
  echo "Hy2 Panel установлена: https://$DOMAIN/$PANEL_PATH/"
  echo "Корень домена и остальные пути отдают страницу маскировки ($MASQ_DIR/index.html). Сменить ключ: sudo env HY2_SKIP_SERVER=1 ./install.sh --rotate-path"
  if [[ "$PANEL_TLS" == acme ]]; then
    echo "Убедитесь, что A-запись $DOMAIN указывает на IP сервера и открыты TCP 80/443 — Caddy выпустит сертификат Let's Encrypt автоматически."
  fi
else
  echo "Hy2 Panel установлена (локальный backend): $url"
fi
if [[ -n "$PW" ]]; then echo "Пароль администратора: $PW"
else echo "Пароль сохранён. Для сброса запустите sudo ./install.sh --reset-password"; fi
if (( fresh )); then echo "Hysteria 2: UDP $PORT, user1. Ссылка доступна в панели."; fi
