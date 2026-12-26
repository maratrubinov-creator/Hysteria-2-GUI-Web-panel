#!/bin/bash
# Только для одноразовой чистой виртуальной машины GitHub Actions.
set -euo pipefail
[[ "${HY2_TEST_VM:-}" == 1 && $EUID == 0 && ! -e /etc/hy2-panel && ! -e /etc/hysteria ]] || exit 1
export HY2_HOST=example.com
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp install.sh server.py index.html "$work/"
cd "$work"
panel=/etc/hy2-panel/panel.json
cfg=/etc/hysteria/config.yaml
api=http://127.0.0.1:18787/api
fail_install() {
  if bash install.sh "$@" >"$work/out" 2>&1; then echo "Ожидался отказ"; exit 1; fi
  if grep -q 'Hy2 Panel установлена' "$work/out"; then exit 1; fi
}
echo "Existing config without binary"
mkdir /etc/hysteria
echo 'listen: :15555' > "$cfg"
fail_install
grep -qx 'listen: :15555' "$cfg"
rm "$cfg"
rmdir /etc/hysteria
echo "Unavailable TCP and UDP ports"
python3 - <<'PY'
import os, socket, subprocess
for kind in [socket.SOCK_STREAM, socket.SOCK_DGRAM]:
    with socket.socket(type=kind) as s:
        s.bind(('127.0.0.1', 0))
        port=str(s.getsockname()[1])
        if kind==socket.SOCK_STREAM:
            s.listen()
        p=subprocess.run(['bash','install.sh','127.0.0.1:'+port],env=dict(os.environ,HY2_PORT=port),capture_output=True)
        assert p.returncode and ('Порт '+port+' недоступен').encode() in p.stderr
PY
test ! -e "$panel"
echo "Failed download"
mkdir mock
printf '#!/bin/sh\nexit 22\n' >mock/curl
chmod +x mock/curl
PATH="$work/mock:$PATH" fail_install
test ! -e "$cfg"
test ! -e "$panel"
echo "Fresh installation"
bash install.sh 127.0.0.1:18787 >first
systemctl is-active --quiet hy2-panel
systemctl is-active --quiet hysteria-server
ss -H -lun 'sport = :443' | grep -q .
openssl x509 -in /etc/hysteria/server.crt -noout -checkend 3600
login() {
  /usr/bin/python3 - "$1" "$api" <<'PY'
import json,sys,urllib.request
password=next(l.split(': ',1)[1].strip() for l in open(sys.argv[1]) if l.startswith('Пароль администратора:'))
req=urllib.request.Request(sys.argv[2]+'/login',json.dumps({'password':password}).encode(),{'Content-Type':'application/json'})
with urllib.request.urlopen(req,timeout=5) as res:
    assert res.status==200 and res.getheader('Set-Cookie')
    cookie=res.getheader('Set-Cookie').split(';')[0]
for path in ('/service','/stats','/config'):
    req=urllib.request.Request(sys.argv[2]+path,headers={'Cookie':cookie})
    with urllib.request.urlopen(req,timeout=10) as res:
        data=json.load(res)
    if path=='/service':
        assert data['active']=='active' and data['enabled']=='enabled'
    elif path=='/stats':
        assert 'error' not in data['traffic'] and 'error' not in data['online']
    else:
        assert data['exists'] and 'user1' in data['config']['auth']['userpass']
PY
}
login first
cp "$cfg" old.yaml
cp /etc/hysteria/server.key old.key
cp "$panel" old.json
echo "Repeat installation"
bash install.sh >second
cmp "$panel" old.json
cmp "$cfg" old.yaml
cmp /etc/hysteria/server.key old.key
login first
echo "Failed update and rollback"
cp server.py good.py
sed -i 's|^    main()$|    raise SystemExit(1)|' server.py
fail_install --reset-password
grep -q 'Нет ответа от API панели' "$work/out"
cmp /opt/hy2-panel/server.py good.py
cmp "$panel" old.json
cp good.py server.py
curl --retry 5 --retry-connrefused -fsS "$api/session" >/dev/null
login first
echo "Panel-only recovery"
HY2_SKIP_SERVER=1 bash install.sh --reset-password >reset
login reset
if cmp -s "$panel" old.json; then exit 1; fi
cmp "$cfg" old.yaml
if journalctl -u hy2-panel --no-pager | grep -q 'Пароль администратора:'; then exit 1; fi
echo "OK"
