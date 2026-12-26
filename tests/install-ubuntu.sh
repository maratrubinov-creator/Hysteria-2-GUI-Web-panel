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
openssl x509 -in /etc/hysteria/server.crt -noout -text | grep -q 'DNS:bing.com'
login() {
  /usr/bin/python3 - "$1" "$api" "${2:-0}" <<'PY'
import json,sys,urllib.error,urllib.request
pw_file, api, full = sys.argv[1], sys.argv[2], sys.argv[3] == '1'
base = api.rsplit('/api', 1)[0]
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
password=next(l.split(': ',1)[1].strip() for l in open(pw_file, encoding='utf-8') if l.startswith('Пароль администратора:'))
with opener.open(base + '/', timeout=5) as res:
    html = res.read().decode('utf-8')
    assert res.status == 200
    assert 'text/html' in (res.getheader('Content-Type') or '')
    assert res.getheader('X-Frame-Options') == 'DENY'
    assert res.getheader('X-Content-Type-Options') == 'nosniff'
    assert res.getheader('Content-Security-Policy')
    assert '<title>Hy2 Panel</title>' in html
req=urllib.request.Request(api+'/login',json.dumps({'password':password}).encode(),{'Content-Type':'application/json'})
with opener.open(req,timeout=5) as res:
    assert res.status==200 and res.getheader('Set-Cookie')
    cookie=res.getheader('Set-Cookie').split(';')[0]
def get(path):
    r=urllib.request.Request(api+path,headers={'Cookie':cookie})
    with opener.open(r,timeout=10) as res:
        return json.load(res)
def post(path, method, payload):
    r=urllib.request.Request(api+path,json.dumps(payload).encode(),{'Content-Type':'application/json','Cookie':cookie},method=method)
    with opener.open(r,timeout=30) as res:
        return res.status, json.load(res)
for path in ('/service','/stats','/config','/uri?user=user1','/logs?n=20'):
    data=get(path)
    if path=='/service':
        assert data['active']=='active' and data['enabled']=='enabled'
    elif path=='/stats':
        assert 'error' not in data['traffic'] and 'error' not in data['online']
    elif path=='/config':
        assert data['exists'] and 'user1' in data['config']['auth']['userpass']
        orig_panel = data['panel']
        orig_cfg = data['config']
    elif path=='/uri?user=user1':
        uri = data['uri'] or ''
        assert uri.startswith('hysteria2://') and '@example.com:443/' in uri
        assert 'sni=bing.com' in uri and 'pinSHA256=' in uri and 'insecure=1' not in uri
    elif path=='/logs?n=20':
        assert isinstance(data.get('logs'), str)
if full:
    st, pdata = post('/panel', 'POST', {
        'config_path': '/etc/passwd',
        'service': 'sshd.service',
        'binary': '/bin/sh',
    })
    assert st == 200
    assert pdata['panel']['config_path'] == orig_panel['config_path']
    assert pdata['panel']['service'] == orig_panel['service']
    assert pdata['panel']['binary'] == orig_panel['binary']
    new_cfg = json.loads(json.dumps(orig_cfg))
    new_cfg['auth']['userpass']['user2'] = 'dummy-test-pass-123'
    st, cdata = post('/config', 'PUT', {'config': new_cfg, 'restart': True})
    assert st == 200 and cdata['restart']['active'] == 'active'
    bnames = get('/backups')['backups']
    assert bnames
    braw = get('/backup?name=' + bnames[0])['raw']
    assert 'user1' in braw and 'user2' not in braw
    st, _ = post('/logout', 'POST', {})
    assert st == 200
    try:
        get('/config')
        raise AssertionError('expected 401 after logout')
    except urllib.error.HTTPError as e:
        assert e.code == 401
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
if cmp -s "$panel" old.json; then exit 1; fi
cmp "$cfg" old.yaml
if journalctl -u hy2-panel --no-pager | grep -q 'Пароль администратора:'; then exit 1; fi
echo "Live panel mutations, backup and logout"
login reset 1
systemctl is-active --quiet hysteria-server
echo "OK"
