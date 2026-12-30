#!/bin/bash
# Только для одноразовой чистой виртуальной машины GitHub Actions.
set -euo pipefail
[[ "${HY2_TEST_VM:-}" == 1 && $EUID == 0 && ! -e /etc/hy2-panel && ! -e /etc/hysteria ]] || exit 1
export HY2_HOST=example.com
export HY2_PANEL_DOMAIN=panel.example.com
export HY2_PANEL_TLS=internal
work=$(mktemp -d)
cp /etc/hosts "$work/hosts.bak"
cleanup() {
  cp "$work/hosts.bak" /etc/hosts 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT
echo "127.0.0.1 $HY2_PANEL_DOMAIN" >>/etc/hosts
cp install.sh server.py sync_tls.py index.html "$work/"
if [[ -d previous ]]; then
  cp -r previous "$work/"
fi
cd "$work"
panel=/etc/hy2-panel/panel.json
cfg=/etc/hysteria/config.yaml
caddyfile=/etc/caddy/Caddyfile
https_host="https://$HY2_PANEL_DOMAIN"
caddy_ca=/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt
fail_install() {
  if bash install.sh "$@" >"$work/out" 2>&1; then echo "Ожидался отказ"; exit 1; fi
  if grep -q 'Hy2 Panel установлена' "$work/out"; then exit 1; fi
}
extract_url() {
  awk '/^Hy2 Panel установлена: https:\/\// {print $4; exit}' "$1"
}
check_masq() {
  local target="$1" code
  code=$(curl --noproxy '*' --cacert "$caddy_ca" --resolve "$HY2_PANEL_DOMAIN:443:127.0.0.1" -s -o "$work/bodymasq" -w '%{http_code}' "$target")
  [[ "$code" == 200 ]] || { echo "Ожидался 200 (маскировка) для $target, получено $code"; exit 1; }
  grep -q '<title>Please wait</title>' "$work/bodymasq" || { echo "Нет заголовка маскировки для $target"; exit 1; }
  grep -q 'RETRYING CONNECTION' "$work/bodymasq" || { echo "Нет текста маскировки для $target"; exit 1; }
  if grep -q 'Hy2 Panel' "$work/bodymasq" || grep -q '"authed"' "$work/bodymasq"; then
    echo "Утечка данных панели на странице маскировки ($target)"
    exit 1
  fi
}
echo "Missing domain in non-interactive mode"
HY2_PANEL_DOMAIN='' fail_install </dev/null
grep -q 'Укажите домен панели' "$work/out"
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
        proto = 'TCP' if kind == socket.SOCK_STREAM else 'UDP'
        assert p.returncode and f'Порт {port} недоступен ({proto}, IPv4,'.encode() in p.stderr
PY
test ! -e "$panel"
echo "Failed download"
mkdir mock
printf '#!/bin/sh\nexit 22\n' >mock/curl
chmod +x mock/curl
PATH="$work/mock:$PATH" fail_install
test ! -e "$cfg"
test ! -e "$panel"
echo "Fresh installation with Caddy HTTPS and secret path key"
if [[ -d previous ]]; then
  bash previous/dffdcced9e6b410669e651c867b8cb6a15a2a6b5/install.sh 127.0.0.1:18787 >first
else
  bash install.sh 127.0.0.1:18787 >first
fi
panel_url=$(extract_url first)
[[ "$panel_url" =~ ^https://panel\.example\.com/[A-Za-z0-9_-]{8,64}/$ ]]
panel_key="${panel_url#"$https_host"/}"
panel_key="${panel_key%/}"
if grep -q 'ssh -L' first; then echo "SSH-туннель не должен упоминаться"; exit 1; fi
systemctl is-active --quiet hy2-panel
systemctl is-active --quiet hysteria-server
systemctl is-active --quiet caddy
ss -H -lun 'sport = :443' | grep -q .
ss -H -ltn 'sport = :80' | grep -q .
ss -H -ltn 'sport = :443' | grep -q .
if ss -H -lunp 'sport = :443' | grep -q caddy; then echo "Caddy не должен слушать UDP 443"; exit 1; fi
openssl x509 -in /etc/hysteria/server.crt -noout -checkend 3600
openssl x509 -in /etc/hysteria/server.crt -noout -text | grep -q 'DNS:bing.com'
redir_code=$(curl --noproxy '*' --resolve "$HY2_PANEL_DOMAIN:80:127.0.0.1" -s -o /dev/null -w '%{http_code}' "http://$HY2_PANEL_DOMAIN/")
[[ "$redir_code" == 308 || "$redir_code" == 301 ]]
test -s "$caddy_ca"
echo "Masquerade page checks"
check_masq "$https_host/"
check_masq "$https_host/api/session"
noslash_code=$(curl --noproxy '*' --cacert "$caddy_ca" --resolve "$HY2_PANEL_DOMAIN:443:127.0.0.1" -s -o /dev/null -w '%{http_code}' "$https_host/$panel_key")
[[ "$noslash_code" == 308 || "$noslash_code" == 301 ]]
login() {
  local pw_file="$1" target_url="$2" full="${3:-0}"
  /usr/bin/python3 - "$pw_file" "$target_url" "$caddy_ca" "$full" <<'PY'
import json,re,ssl,sys,urllib.error,urllib.parse,urllib.request
pw_file, base, ca_file, full = sys.argv[1], sys.argv[2].rstrip('/'), sys.argv[3], sys.argv[4] == '1'
api = base + '/api'
expected_path = urllib.parse.urlparse(base + '/').path
ctx = ssl.create_default_context(cafile=ca_file)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
password=next(l.split(': ',1)[1].strip() for l in open(pw_file, encoding='utf-8') if l.startswith('Пароль администратора:'))
with opener.open(base + '/', timeout=10) as res:
    html = res.read().decode('utf-8')
    assert res.status == 200
    assert 'text/html' in (res.getheader('Content-Type') or '')
    assert res.getheader('X-Frame-Options') == 'DENY'
    assert res.getheader('X-Content-Type-Options') == 'nosniff'
    assert res.getheader('Content-Security-Policy')
    assert '<title>Hy2 Panel</title>' in html
req=urllib.request.Request(api+'/login',json.dumps({'password':password}).encode(),{'Content-Type':'application/json'})
with opener.open(req,timeout=10) as res:
    sc = res.getheader('Set-Cookie') or ''
    assert res.status==200 and sc
    assert 'HttpOnly' in sc and 'SameSite=Strict' in sc and 'Secure' in sc
    assert f'Path={expected_path}' in sc
    cookie=sc.split(';')[0]
def get(path):
    r=urllib.request.Request(api+path,headers={'Cookie':cookie})
    with opener.open(r,timeout=10) as res:
        return json.load(res)
def post(path, method, payload):
    r=urllib.request.Request(api+path,json.dumps(payload).encode(),{'Content-Type':'application/json','Cookie':cookie},method=method)
    with opener.open(r,timeout=30) as res:
        return res.status, json.load(res)
if sys.argv[4].startswith("version="):
    expected = sys.argv[4].split("=", 1)[1]
    assert get("/session")["version"] == expected
    if expected == "1.7.5":
        post("/users/meta", "POST", {"user": "user1", "note": "upgrade-check"})
    assert get("/users/meta")["users"]["user1"]["note"] == "upgrade-check"
    assert get("/service")["active"] == "active"
    sys.exit(0)
if sys.argv[4] in ("migrate", "update", "rollback", "rollback_tls"):
    import time
    mode = sys.argv[4]
    state = get('/system-update')
    assert state['available']
    assert state['migrate'] == (mode != "update")
    tag = "v" + get("/session")["version"]
    status, job = post("/system-update", "POST", {"action": "update" if mode == "update" else "migrate",
                                                  "tag": tag, "confirm": True})
    assert status == 202
    for _ in range(100):
        time.sleep(1)
        try:
            state = get("/system-update")
        except (OSError, urllib.error.URLError):
            continue
        if state["phase"] not in ("starting", "downloading", "installing"):
            break
    rollback = mode.startswith("rollback")
    assert state["phase"] == ("rolled_back" if rollback else "success"), state["phase"]
    if mode == "rollback":
        assert state["reason"] == "caddy_config", state.get("reason")
    assert state["managed"] == (not rollback)
    assert state["migrate"] == rollback
    assert state["requested_migration"] == (mode != "update")
    sys.exit(0)
for path in ('/service','/stats','/config','/uri?user=user1','/logs?n=20','/update'):
    data=get(path)
    if path=='/service':
        assert data['active']=='active' and data['enabled']=='enabled'
    elif path=='/stats':
        assert 'error' not in data['traffic'] and 'error' not in data['online']
    elif path=='/update':
        assert re.match(r'^\d+\.\d+\.\d+$', str(data.get('current', '')))
    elif path=='/config':
        assert data['exists'] and 'user1' in data['config']['auth']['userpass']
        orig_panel = data['panel']
        orig_cfg = data['config']
        assert orig_cfg.get('listen') == ':443'
        assert 'sniGuard' not in (orig_cfg.get('tls') or {})
        assert 'sniff' not in orig_cfg
        assert 'acl' not in orig_cfg
    elif path=='/uri?user=user1':
        uri = data['uri'] or ''
        assert uri.startswith('hysteria2://') and '@example.com:443/' in uri
        query = urllib.parse.urlparse(uri).query
        assert 'sni=bing.com' in query and 'pinSHA256=' in query and 'insecure=' not in query
        assert '%3A' not in query
        user1_uri = uri
    elif path=='/logs?n=20':
        assert isinstance(data.get('logs'), str)
if full:
    # Реальная проверка подключения клиента Hysteria 2 по сгенерированной ссылке (без вывода URI/пароля)
    import socket, subprocess, tempfile, time, yaml
    u = urllib.parse.urlparse(user1_uri)
    qs = urllib.parse.parse_qs(u.query)
    auth = f"{urllib.parse.unquote(u.username)}:{urllib.parse.unquote(u.password)}"
    cli_cfg = {
        'server': f"127.0.0.1:{u.port or 443}",
        'auth': auth,
        'tls': {
            'sni': qs['sni'][0],
            # Go hysteria client requires insecure: true in YAML alongside pinSHA256 for self-signed certs
            'insecure': True,
            'pinSHA256': qs['pinSHA256'][0],
        },
        'socks5': {'listen': '127.0.0.1:10808'},
    }
    with tempfile.NamedTemporaryFile('w', suffix='.yaml', delete=True) as cf:
        yaml.safe_dump(cli_cfg, cf, sort_keys=False)
        cf.flush()
        proc = subprocess.Popen(
            ['/usr/local/bin/hysteria', 'client', '-c', cf.name],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            connected = False
            for _ in range(12):
                if proc.poll() is not None:
                    out = proc.stdout.read() or ''
                    # Не печатаем пароль/URI, только диагностический текст ошибки подключения
                    raise AssertionError(f'hysteria client exited early ({proc.returncode}): {out[-600:]}')
                on = get('/stats').get('online') or {}
                if not on.get('error') and on.get('user1', 0) >= 1:
                    connected = True
                    break
                time.sleep(0.5)
            assert connected, 'hysteria client did not appear in /api/stats online'
            with socket.create_connection(('127.0.0.1', 10808), timeout=3):
                pass
        finally:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)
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
    mod_cfg = json.loads(json.dumps(new_cfg))
    mod_cfg['tls']['sniGuard'] = 'strict'
    mod_cfg['sniff'] = {'enable': True, 'timeout': '2s'}
    mod_cfg['acl'] = {'inline': ['reject(127.0.0.0/8)']}
    st, mdata = post('/config', 'PUT', {'config': mod_cfg, 'restart': True})
    assert st == 200 and mdata['restart']['active'] == 'active'
    # Портим pin_sha256 — self-test должен поймать несоответствие
    st, _ = post('/panel', 'POST', {'pin_sha256': '00' * 32, 'insecure': True})
    assert st == 200
    st, tdata = post('/test', 'POST', {})
    assert st == 200 and tdata['ok'] is False and tdata['pin_match'] is False
    # reset должен синхронизировать pin_sha256 с реальным сертификатом и выключить insecure
    st, rdata = post('/config/reset', 'POST', {'restart': True})
    assert st == 200 and rdata['restart']['active'] == 'active'
    assert rdata['panel']['insecure'] is False
    assert rdata['panel']['pin_sha256'].replace(':', '').lower() != '00' * 32
    rcfg = rdata['config']
    assert rcfg.get('listen') == ':443'
    assert 'sniGuard' not in (rcfg.get('tls') or {})
    assert 'sniff' not in rcfg and 'acl' not in rcfg
    assert 'user1' in rcfg['auth']['userpass'] and 'user2' in rcfg['auth']['userpass']
    assert rcfg.get('trafficStats', {}).get('listen')
    # После reset self-test должен пройти и не раскрывать пароли
    st, tdata = post('/test', 'POST', {})
    assert st == 200 and tdata['ok'] is True and tdata['pin_match'] is True
    assert isinstance(tdata.get('latency_ms'), int)
    assert 'dummy-test-pass-123' not in json.dumps(tdata)
    st, _ = post('/logout', 'POST', {})
    assert st == 200
    try:
        get('/config')
        raise AssertionError('expected 401 after logout')
    except urllib.error.HTTPError as e:
        assert e.code == 401
PY
}
if [[ -d previous ]]; then
  echo "Upgrade chain 1.7.5 -> 1.7.6 -> 1.7.7 -> checkout"
  login first "$panel_url" version=1.7.5
  cp "$cfg" initial.yaml
  cp "$panel" initial.json
  cp /etc/hysteria/server.key initial.key
  for source in previous/e76a24b6d09d8cbd22806077f0d86d71b6aeabbe previous/b62e8b6760bbadb6a797194350fdf34fcdbc5847 .; do
    version=$(awk -F'"' '/^VERSION = / {print $2; exit}' "$source/server.py")
    HY2_PANEL_DOMAIN='' HY2_PANEL_TLS='' bash "$source/install.sh" >upgrade
    login first "$panel_url" "version=$version"
    cmp "$cfg" initial.yaml
    cmp /etc/hysteria/server.key initial.key
    cmp "$panel" initial.json
    cmp "$source/server.py" /opt/hy2-panel/server.py
    cmp "$source/index.html" /opt/hy2-panel/index.html
    echo "Upgrade to $version OK"
  done
fi
login first "$panel_url"
cp "$cfg" old.yaml
cp /etc/hysteria/server.key old.key
cp "$panel" old.json
cp "$caddyfile" old.caddy
cp /var/www/masq/index.html old.masq
echo "Repeat installation preserves domain, TLS mode, secret path and masquerade page"
HY2_PANEL_DOMAIN='' HY2_PANEL_TLS='' bash install.sh >second
cmp "$panel" old.json
cmp "$cfg" old.yaml
cmp /etc/hysteria/server.key old.key
cmp "$caddyfile" old.caddy
cmp /var/www/masq/index.html old.masq
login first "$panel_url"
echo "Failed update and rollback"
cp server.py good.py
sed -i 's|^    main()$|    raise SystemExit(1)|' server.py
fail_install --reset-password
grep -q 'Нет ответа от API панели' "$work/out"
cmp /opt/hy2-panel/server.py good.py
cmp "$panel" old.json
cmp "$caddyfile" old.caddy
cp good.py server.py
curl --retry 5 --retry-connrefused -fsS "http://127.0.0.1:18787/api/session" >/dev/null
login first "$panel_url"
echo "Panel-only recovery"
HY2_SKIP_SERVER=1 bash install.sh --reset-password >reset
if cmp -s "$panel" old.json; then exit 1; fi
cmp "$cfg" old.yaml
if journalctl -u hy2-panel --no-pager | grep -q 'Пароль администратора:'; then exit 1; fi
echo "Live panel mutations, backup and logout over HTTPS"
login reset "$panel_url" 1
echo "Rotate secret path key"
HY2_SKIP_SERVER=1 bash install.sh --rotate-path >rotated
new_url=$(extract_url rotated)
[[ "$new_url" =~ ^https://panel\.example\.com/[A-Za-z0-9_-]{8,64}/$ && "$new_url" != "$panel_url" ]]
check_masq "$panel_url"
login reset "$new_url"
test -x /usr/local/bin/hy2-panel-update
bash -n /usr/local/bin/hy2-panel-update
systemctl is-active --quiet hysteria-server

echo "Domain TLS migration and strict Hysteria handshake with a disposable local CA"
# Use the actual Caddy chain on this disposable VM. Never contact public ACME for example.com.
storage=/var/lib/caddy/.local/share/caddy
export SSL_CERT_FILE="$storage/pki/authorities/local/root.crt"
test -s "$SSL_CERT_FILE"
cert=$(find "$storage/certificates" -type f -name "$HY2_PANEL_DOMAIN.crt" -print -quit)
test -s "$cert" || { echo "Missing Caddy test leaf"; exit 1; }
fixture="$storage/certificates/acme-v02.api.letsencrypt.org-directory"
mkdir -p "$fixture"
ln -s "$(dirname "$cert")" "$fixture/$HY2_PANEL_DOMAIN"
# Validate production ACME syntax before switching the disposable VM to its local CA.
python3 - <<'PY'
from pathlib import Path
p = Path("install.sh")
script = p.read_text()
anchor = '  caddy_group=$(systemctl show'
assert script.count(anchor) == 1
fixture = r'''  grep -q 'issuer acme' "$tmp/Caddyfile" || die "Missing ACME test block"
  sed -i '/^    tls {$/,/^    }$/c\    tls internal' "$tmp/Caddyfile"
  caddy validate --config "$tmp/Caddyfile" --adapter caddyfile >/dev/null || die "Invalid test Caddyfile"
'''
p.write_text(script.replace(anchor, fixture + anchor))
PY
# Simulate a published archive locally and trust only the VM's temporary test CA.
sed -i 's/^# hy2-panel-tls: internal$/# hy2-panel-tls: acme/' "$caddyfile"
sed -i '2i export SSL_CERT_FILE=/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt' install.sh
sed -i '/^def download_release(tag):/a\    return Path("/root/hy2-test.tar.gz").read_bytes()' server.py
sed -i '/^def fetch_release_checksums(tag: str):/a\    return Path("/root/hy2-test.SHA256SUMS").read_text("utf-8")' server.py
grep -q 'hy2-test.SHA256SUMS' server.py
install -m 644 server.py /opt/hy2-panel/server.py
systemctl restart hy2-panel
sleep 2
cp install.sh working.sh
# Reproduce 0.7.1 with the invalid ACME subdirective before testing corrected syntax.
sed -i 's|dir https://acme-v02.api.letsencrypt.org/directory|ca https://acme-v02.api.letsencrypt.org/directory|' install.sh
test_archive() {
  tar -czf /root/hy2-test.tar.gz --transform='s,^,source/,' server.py index.html sync_tls.py install.sh
  sha256sum server.py index.html sync_tls.py install.sh >/root/hy2-test.SHA256SUMS
}
test_archive
cp "$cfg" before-migrate.yaml
cp "$panel" before-migrate.json
login reset "$new_url" rollback
cmp "$cfg" before-migrate.yaml
cmp "$panel" before-migrate.json
echo "Invalid ACME directive rejected and rollback confirmed"
cp working.sh install.sh
sed -i '/^done_ok=1/i die "Simulated post-install failure"' install.sh
test_archive
login reset "$new_url" rollback_tls
cmp "$cfg" before-migrate.yaml
cmp "$panel" before-migrate.json
cp working.sh install.sh
test_archive
login reset "$new_url" migrate
login reset "$new_url" update
systemctl is-active --quiet hy2-domain-tls.timer
systemctl is-active --quiet hysteria-server
/usr/bin/python3 - <<'PY'
import json, yaml
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from server import Panel, _qr_svg, build_client_config, build_uri, service_status, test_hy_connection
p = Panel(Path("/etc/hy2-panel"))
for name in ("user1", "user2"):
    link = urlsplit(build_uri(p, name))
    assert link.hostname == "panel.example.com"
    assert parse_qs(link.query) == {"sni": ["panel.example.com"]}
svg, qsize = _qr_svg(build_uri(p, "user1"))
assert svg.startswith("<svg") and svg.endswith("</svg>") and len(svg) > 200 and qsize >= 21
for fmt in ("hysteria", "xray", "singbox"):
    cc = build_client_config(p, "user1", fmt)
    assert cc["trusted_tls"] is True
    raw = cc["content"]
    for forbidden in ("insecure", "pinSHA256", "allowInsecure", "pinnedPeerCertSha256"):
        assert forbidden not in raw, (fmt, forbidden)
    obj = yaml.safe_load(raw) if fmt == "hysteria" else json.loads(raw)
    assert "panel.example.com" in json.dumps(obj)
assert service_status(p)["tls"]["mode"] == "domain"
result = test_hy_connection(p)
assert result["ok"] and result["latency_ms"] is not None, result["summary"]
PY
# Verify v0.8.0 systemd sandboxing, strict nonce CSP, and Caddy conflict guard
grep -qx 'ProtectSystem=strict' /etc/systemd/system/hy2-panel.service
grep -qx 'PrivateTmp=yes' /etc/systemd/system/hy2-panel.service
grep -qx 'ProtectHome=yes' /etc/systemd/system/hy2-panel.service
systemctl is-active --quiet hy2-panel
# Verify v0.7.5 + v0.8.0 live HTTPS endpoints (multi-service logs, managed_tls, stats clear, manual TLS sync, CSP nonce, Caddy guard)
mkdir -p /run/systemd/system/hy2-domain-tls.service.d
printf '[Service]\nEnvironment=SSL_CERT_FILE=%s\n' "$SSL_CERT_FILE" >/run/systemd/system/hy2-domain-tls.service.d/test-ca.conf
systemctl daemon-reload
/usr/bin/python3 - reset "$new_url" "$caddy_ca" <<'PY'
import json, re, ssl, sys, urllib.error, urllib.request
pw_file, base, ca_file = sys.argv[1], sys.argv[2].rstrip('/'), sys.argv[3]
api = base + '/api'
ctx = ssl.create_default_context(cafile=ca_file)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx))
with opener.open(base + '/', timeout=10) as res:
    csp = res.getheader('Content-Security-Policy') or ''
    html = res.read().decode('utf-8')
m = re.search(r"script-src 'self' 'nonce-([^']+)'", csp)
assert m and f'<script nonce="{m.group(1)}">' in html and "script-src 'self' 'unsafe-inline'" not in csp, csp
password = next(l.split(': ', 1)[1].strip() for l in open(pw_file, encoding='utf-8') if l.startswith('Пароль администратора:'))
req = urllib.request.Request(api + '/login', json.dumps({'password': password}).encode(), {'Content-Type': 'application/json'})
with opener.open(req, timeout=10) as res:
    cookie = res.getheader('Set-Cookie').split(';')[0]
def call(path, method='GET', body=None):
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {'Cookie': cookie}
    if data is not None:
        hdrs['Content-Type'] = 'application/json'
    r = urllib.request.Request(api + path, data=data, headers=hdrs, method=method)
    try:
        resp = opener.open(r, timeout=30)
    except urllib.error.HTTPError as e:
        resp = e
    return resp.status, json.load(resp)
st, cfg = call('/config')
assert st == 200 and cfg['managed_tls'] is True
bad_cfg = json.loads(json.dumps(cfg['config']))
bad_cfg['masquerade'] = {'type': 'string', 'listenHTTPS': ':443', 'string': {'content': 'x'}}
assert call('/config', 'PUT', {'config': bad_cfg, 'restart': False})[0] == 422
for unit, svc in (('hysteria', 'hysteria-server.service'), ('tls', 'hy2-domain-tls.service'), ('caddy', 'caddy.service'), ('panel', 'hy2-panel.service')):
    st, lg = call(f'/logs?unit={unit}&n=10')
    assert st == 200 and lg['unit'] == unit and lg['service'] == svc and isinstance(lg['logs'], str), (unit, st, lg)
assert call('/logs?unit=bad&n=10')[0] == 400
st, clr = call('/stats/clear', 'POST', {})
assert st == 200 and clr.get('ok') is True and 'traffic' in clr, (st, clr)
st, syn = call('/tls/sync', 'POST', {})
assert st == 200 and syn.get('ok') is True and syn.get('tls', {}).get('mode') == 'domain', (st, syn)
# Verify v0.9.0 user metadata, subscription URL over Caddy HTTPS, and enable/disable toggle
st, um = call('/users/meta', 'POST', {'user': 'user2', 'note': 'ci-note', 'sub_action': 'enable'})
assert st == 200 and um['users']['user2']['note'] == 'ci-note', (st, um)
sub_tok = um['users']['user2']['sub_token']
with opener.open(base + '/sub/' + sub_tok, timeout=10) as res:
    import base64
    assert res.status == 200 and res.getheader('Cache-Control') == 'no-store'
    sub_uri = base64.b64decode(res.read().strip()).decode('utf-8')
    assert 'panel.example.com:443' in sub_uri and 'insecure=' not in sub_uri and 'pinSHA256=' not in sub_uri
st, td = call('/users/toggle', 'POST', {'user': 'user2', 'disabled': True, 'restart': True})
assert st == 200 and td['users']['user2']['disabled'] is True and 'user2' not in td['config']['auth']['userpass']
try:
    opener.open(base + '/sub/' + sub_tok, timeout=10)
    raise AssertionError('disabled subscription should return 404')
except urllib.error.HTTPError as e:
    assert e.code == 404
st, te = call('/users/toggle', 'POST', {'user': 'user2', 'disabled': False, 'restart': True})
assert st == 200 and te['users']['user2']['disabled'] is False and 'user2' in te['config']['auth']['userpass']
call('/users/meta', 'POST', {'user': 'user2', 'sub_action': 'disable', 'note': ''})
# Verify v1.7.1 deleting/emptying all active users stops Hysteria cleanly and restoring restarts it
st_cur, cur_cfg = call('/config')
assert st_cur == 200
saved_userpass = json.loads(json.dumps(cur_cfg['config']['auth']['userpass']))
empty_cfg = json.loads(json.dumps(cur_cfg['config']))
empty_cfg['auth']['userpass'] = {}
st_e, resp_e = call('/config', 'PUT', {'config': empty_cfg, 'restart': True})
assert st_e == 200 and resp_e.get('restart', {}).get('stopped_empty') is True, (st_e, resp_e)
assert resp_e['restart'].get('active') != 'active', resp_e
st_start, resp_start = call('/service', 'POST', {'action': 'start'})
assert st_start == 422, (st_start, resp_start)
restore_cfg = json.loads(json.dumps(cur_cfg['config']))
restore_cfg['auth']['userpass'] = saved_userpass
st_r, resp_r = call('/config', 'PUT', {'config': restore_cfg, 'restart': True})
assert st_r == 200 and resp_r.get('restart', {}).get('active') == 'active', (st_r, resp_r)
# Verify v1.0.0 encrypted backup round-trip and Telegram alerts secret handling over Caddy HTTPS
st, exp = call('/backup/export', 'POST', {'passphrase': 'ci-backup-pass-123'})
assert st == 200 and exp['filename'].endswith('.hy2bak') and '"alg": "aes-256-cbc+hmac-sha256"' in exp['content']
st, imp = call('/backup/import', 'POST', {'content': exp['content'], 'passphrase': 'ci-backup-pass-123', 'restart': True})
assert st == 200 and imp.get('ok') is True and imp.get('restart', {}).get('active') == 'active'
assert call('/config')[1]['managed_tls'] is True
fake_tok = '12345678:ABCDEFGHIJKLMNOPQRSTUVWXYZabcd'
st, al = call('/alerts', 'POST', {'enabled': True, 'bot_token': fake_tok, 'chat_id': '-1001234567', 'tls_warn_days': 14})
assert st == 200 and al['alerts']['has_bot_token'] is True and fake_tok not in json.dumps(al)
assert fake_tok not in json.dumps(call('/alerts')[1])
st, al_clr = call('/alerts', 'POST', {'clear_token': True})
assert st == 200 and al_clr['alerts']['has_bot_token'] is False and al_clr['alerts']['enabled'] is False
call('/logout', 'POST', {})
PY
echo "Real service restart and interrupted configuration recovery"
systemctl stop hy2-panel
cp "$cfg" before-interruption.yaml
/usr/bin/python3 - <<'PY'
import os, subprocess, sys
from pathlib import Path
import server as s

p = s.Panel(Path("/etc/hy2-panel"))
# Use the actual service identity, with deterministic counters instead of external traffic.
initial = s._invocation(p)
assert initial
s._stats_request = lambda ts, path: {"user1": {"tx": value}} if path == "/traffic" else {}
value = 0
s.monitor_once(p)
before = p.data["users_meta"].get("user1", {}).get("used_bytes", 0)
value = 100
s.monitor_once(p)
subprocess.run(["systemctl", "restart", p.data["service"]], check=True)
assert s._invocation(p) not in (None, initial)
value = 150
s.monitor_once(p)
assert p.data["users_meta"]["user1"]["used_bytes"] == before + 250
print("External restart with synthetic counters OK", flush=True)
p.stats._pool.shutdown()
child = """
import os, server as s
from pathlib import Path
p = s.Panel(Path("/etc/hy2-panel"))
cfg = s.read_hy_config(p)[0]
cfg["auth"]["userpass"] = {}
s.apply_service_config(p, s.dump_yaml(cfg), True, lambda: os._exit(73))
"""
result = subprocess.run([sys.executable, "-c", child], timeout=60)
assert result.returncode == 73 and p.journal.exists()
assert not s._was_active(p)
PY
systemctl start hy2-panel
for _ in {1..30}; do
  [[ -e /etc/hy2-panel/config-transaction.json ]] || break
  sleep 1
done
if [[ -e /etc/hy2-panel/config-transaction.json ]]; then
  systemctl show -p ActiveState -p Result -p NRestarts hy2-panel hysteria-server
  journalctl -u hy2-panel --no-pager -n 100 -o cat | awk '/^  File .*server.py/ {print $4, $NF} /^[A-Za-z]+Error:/ {print $1}'
  echo "Journal still pending"
  exit 1
fi
cmp "$cfg" before-interruption.yaml
systemctl is-active --quiet hysteria-server
systemctl is-active --quiet hy2-panel
if journalctl -u hy2-panel -o cat --no-pager | grep -Fx 'config recovery: start-limit-hit'; then
  echo "Recovered after systemd throttled starts"
fi
echo "Interrupted configuration recovery OK"
bash "$OLDPWD/tools/port-hopping.sh" --help >/dev/null
rm -rf /run/systemd/system/hy2-domain-tls.service.d
systemctl daemon-reload
echo "OK"
