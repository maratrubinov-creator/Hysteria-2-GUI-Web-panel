#!/usr/bin/env bash
# Помощник настройки правил Port Hopping (UDP DNAT/REDIRECT) для Hysteria 2.
set -euo pipefail

die() { echo "Ошибка: $*" >&2; exit 1; }
usage() {
  cat <<'EOF'
Использование:
  sudo ./tools/port-hopping.sh apply <start-end> [hy2_port]   Настроить редирект UDP-портов (по умолчанию на 443)
  sudo ./tools/port-hopping.sh clear                          Удалить правила Port Hopping
  sudo ./tools/port-hopping.sh status                         Показать текущее состояние
  ./tools/port-hopping.sh --help                              Показать справку
EOF
}

cmd="${1:-}"
case "$cmd" in
  -h|--help|"")
    usage
    exit 0
    ;;
esac

[[ $EUID == 0 ]] || die "Запустите через sudo"

NFT_TABLE="hy2_port_hop"
IPT_CHAIN="HY2_PORT_HOP"

have_nft() { command -v nft >/dev/null 2>&1; }
have_ipt() { command -v iptables >/dev/null 2>&1; }

clear_rules() {
  if have_nft && nft list table inet "$NFT_TABLE" >/dev/null 2>&1; then
    nft delete table inet "$NFT_TABLE"
  fi
  if have_ipt; then
    while iptables -t nat -C PREROUTING -j "$IPT_CHAIN" >/dev/null 2>&1; do
      iptables -t nat -D PREROUTING -j "$IPT_CHAIN"
    done
    if iptables -t nat -L "$IPT_CHAIN" >/dev/null 2>&1; then
      iptables -t nat -F "$IPT_CHAIN"
      iptables -t nat -X "$IPT_CHAIN"
    fi
  fi
}

case "$cmd" in
  apply)
    range="${2:-}"
    target="${3:-443}"
    [[ "$range" =~ ^[0-9,-]+$ && "$range" != *, && "$range" != ,* && "$range" != *,,* ]] || die "Неверные порты"
    IFS=, read -ra parts <<<"$range"
    (( ${#parts[@]} <= 16 )) || die "Слишком много диапазонов"
    ports=()
    for part in "${parts[@]}"; do
      [[ "$part" =~ ^([0-9]{1,5})(-([0-9]{1,5}))?$ ]] || die "Неверный диапазон"
      start=$((10#${BASH_REMATCH[1]}))
      (( start >= 1 && start <= 65535 )) || die "Неверный порт"
      if [[ -n ${BASH_REMATCH[3]:-} ]]; then
        end=$((10#${BASH_REMATCH[3]}))
        (( start < end && end <= 65535 )) || die "Неверный диапазон"
        ports+=("$start-$end")
      else
        ports+=("$start")
      fi
    done
    [[ "$target" =~ ^[0-9]{1,5}$ ]] || die "Неверный целевой порт: $target"
    target=$((10#$target))
    (( target >= 1 && target <= 65535 )) || die "Неверный целевой порт: $target"
    clear_rules
    if have_nft; then
      nft -f - <<EOF
table inet $NFT_TABLE {
  chain prerouting {
    type nat hook prerouting priority dstnat; policy accept;
$(printf "    udp dport %s redirect to :$target\n" "${ports[@]}")
  }
}
EOF
      echo "nftables: UDP $range -> :$target"
    elif have_ipt; then
      iptables -t nat -N "$IPT_CHAIN"
      for part in "${ports[@]}"; do
        iptables -t nat -A "$IPT_CHAIN" -p udp --dport "${part/-/:}" -j REDIRECT --to-ports "$target"
      done
      iptables -t nat -A PREROUTING -j "$IPT_CHAIN"
      echo "iptables: UDP $range -> :$target"
    else
      die "Не найдены nft или iptables"
    fi
    ;;
  clear)
    clear_rules
    echo "Правила Port Hopping удалены"
    ;;
  status)
    found=0
    if have_nft && nft list table inet "$NFT_TABLE" >/dev/null 2>&1; then
      nft list table inet "$NFT_TABLE"
      found=1
    fi
    if have_ipt && iptables -t nat -L "$IPT_CHAIN" >/dev/null 2>&1; then
      iptables -t nat -L "$IPT_CHAIN" -n -v
      found=1
    fi
    if (( ! found )); then
      echo "inactive"
    fi
    ;;
  *)
    usage >&2
    exit 1
    ;;
esac
