#!/usr/bin/env python3
"""Hy2 Panel — лёгкая веб-панель для Hysteria 2 (сервер).

Зависимости: python3 >= 3.8, PyYAML.
Запуск:  python3 server.py [--listen 127.0.0.1:8787] [--data /etc/hy2-panel]
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
VERSION = "0.3.0"
SESSION_TTL = 12 * 3600

DEFAULT_PANEL = {
    "config_path": "/etc/hysteria/config.yaml",
    "service": "hysteria-server.service",
    "binary": "hysteria",
    "public_host": "",
    "password_hash": "",
    "secret": "",
}

DEFAULT_HY_CONFIG = {
    "listen": ":443",
    "tls": {"cert": "/etc/hysteria/server.crt", "key": "/etc/hysteria/server.key"},
    "auth": {"type": "userpass", "userpass": {}},
    "masquerade": {"type": "proxy", "proxy": {"url": "https://www.bing.com", "rewriteHost": True}},
}


# ───────────────────────── хранилище настроек панели ─────────────────────────
class Panel:
    def __init__(self, data_dir: Path):
        self.dir = data_dir
        self.file = data_dir / "panel.json"
        self.lock_fail = {}  # ip -> (count, until)
        self.data = dict(DEFAULT_PANEL)
        self.first_password = None
        self.load()

    def load(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        if self.file.exists():
            self.data.update(json.loads(self.file.read_text("utf-8")))
        changed = False
        if not self.data["secret"]:
            self.data["secret"] = secrets.token_hex(32)
            changed = True
        if not self.data["password_hash"]:
            self.first_password = secrets.token_urlsafe(12)
            self.data["password_hash"] = hash_password(self.first_password)
            changed = True
        if changed:
            self.save()

    def save(self):
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.file)

    # --- сессии: HMAC-подписанный токен "exp.nonce.sig"
    def make_token(self):
        exp = str(int(time.time()) + SESSION_TTL)
        body = exp + "." + secrets.token_hex(8)
        sig = hmac.new(self.data["secret"].encode(), body.encode(), hashlib.sha256).hexdigest()
        return body + "." + sig

    def check_token(self, token):
        try:
            exp, nonce, sig = token.split(".")
            good = hmac.new(self.data["secret"].encode(), f"{exp}.{nonce}".encode(), hashlib.sha256).hexdigest()
            return hmac.compare_digest(sig, good) and int(exp) > time.time()
        except Exception:
            return False


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return "pbkdf2$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, s, d = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), base64.b64decode(s), 200_000)
        return hmac.compare_digest(dk, base64.b64decode(d))
    except Exception:
        return False


# ───────────────────────── работа с Hysteria ─────────────────────────
def run(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except FileNotFoundError:
        return 127, f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "timeout"


def read_hy_config(panel: Panel):
    path = Path(panel.data["config_path"])
    if not path.exists():
        return DEFAULT_HY_CONFIG, yaml.safe_dump(DEFAULT_HY_CONFIG, sort_keys=False, allow_unicode=True), False
    raw = path.read_text("utf-8")
    return (yaml.safe_load(raw) or {}), raw, True


def clean(obj):
    """Убирает пустые значения из конфига, чтобы YAML был чистым."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            v = clean(v)
            if v is None or v == "" or v == {} or v == []:
                continue
            out[k] = v
        return out
    if isinstance(obj, list):
        return [x for x in (clean(i) for i in obj) if x not in (None, "", {}, [])]
    return obj


def dump_yaml(cfg) -> str:
    return yaml.safe_dump(clean(cfg), sort_keys=False, allow_unicode=True, default_flow_style=False)


def validate(raw: str):
    """Проверка: валидный YAML + (если есть бинарник) нет ошибок структуры."""
    try:
        obj = yaml.safe_load(raw)
    except yaml.YAMLError as e:
        return False, f"YAML: {e}"
    if not isinstance(obj, dict):
        return False, "Корень конфига должен быть словарём"
    if "listen" in obj and not isinstance(obj["listen"], str):
        return False, "listen должен быть строкой, например ':443'"
    a = obj.get("auth")
    if not a or "type" not in a:
        return False, "Не задан auth.type"
    if a["type"] == "password" and not a.get("password"):
        return False, "auth.type=password, но password пуст"
    if a["type"] == "userpass" and not a.get("userpass"):
        return False, "auth.type=userpass, но список пользователей пуст"
    if not obj.get("tls") and not obj.get("acme"):
        return False, "Нужен либо tls (cert/key), либо acme"
    return True, "ok"


def share_with_hysteria(path):
    """Служба hysteria-server работает от пользователя hysteria: даём ему группу на файл (если он есть)."""
    try:
        shutil.chown(str(path), group="hysteria")
    except (LookupError, PermissionError, OSError):
        pass


def write_hy_config(panel: Panel, raw: str):
    path = Path(panel.data["config_path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        bdir = panel.dir / "backups"
        bdir.mkdir(exist_ok=True)
        shutil.copy2(path, bdir / f"config-{time.strftime('%Y%m%d-%H%M%S')}.yaml")
        for old in sorted(bdir.glob("config-*.yaml"))[:-30]:
            old.unlink(missing_ok=True)
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(raw, "utf-8")
    os.chmod(tmp, 0o640)
    share_with_hysteria(tmp)
    tmp.replace(path)


def service_status(panel: Panel):
    svc = panel.data["service"]
    _, active = run(["systemctl", "is-active", svc])
    _, enabled = run(["systemctl", "is-enabled", svc])
    _, ver = run([panel.data["binary"], "version"])
    version = next((l.split(":", 1)[1].strip() for l in ver.splitlines() if l.lower().startswith("version")), ver[:80])
    return {"active": active, "enabled": enabled, "version": version, "service": svc}


def stats_call(panel: Panel, path: str):
    cfg, _, _ = read_hy_config(panel)
    ts = cfg.get("trafficStats") or {}
    listen = ts.get("listen")
    if not listen:
        return {"error": "trafficStats.listen не задан — включите его в разделе «Статистика»"}
    host = listen if not listen.startswith(":") else "127.0.0.1" + listen
    host = host.replace("0.0.0.0", "127.0.0.1").replace("[::]", "127.0.0.1")
    req = urllib.request.Request(f"http://{host}{path}")
    if ts.get("secret"):
        req.add_header("Authorization", ts["secret"])
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            return json.loads(r.read().decode() or "{}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"error": f"API статистики недоступен: {e}"}


def build_uri(panel: Panel, user: str):
    cfg, _, _ = read_hy_config(panel)
    a = cfg.get("auth") or {}
    if a.get("type") == "userpass":
        pw = (a.get("userpass") or {}).get(user)
        if pw is None:
            return None
        cred = f"{urllib.parse.quote(str(user), safe='')}:{urllib.parse.quote(str(pw), safe='')}"
    elif a.get("type") == "password":
        cred = urllib.parse.quote(str(a.get("password", "")), safe="")
    else:
        return None
    host = panel.data["public_host"] or "YOUR_HOST"
    listen = str(cfg.get("listen", ":443"))
    port = listen.rsplit(":", 1)[-1] or "443"
    q = {}
    obfs = cfg.get("obfs") or {}
    if obfs.get("type") == "salamander":
        q["obfs"] = "salamander"
        q["obfs-password"] = (obfs.get("salamander") or {}).get("password", "")
    if panel.data.get("sni"):
        q["sni"] = panel.data["sni"]
    if panel.data.get("insecure"):
        q["insecure"] = "1"
    if panel.data.get("pin_sha256"):
        q["pinSHA256"] = panel.data["pin_sha256"]
    qs = urllib.parse.urlencode(q, quote_via=urllib.parse.quote)
    name = urllib.parse.quote(user or "hy2", safe="")
    return f"hysteria2://{cred}@{host}:{port}/" + (f"?{qs}" if qs else "") + f"#{name}"


def gen_selfsigned(panel: Panel, cn: str):
    cfg, _, _ = read_hy_config(panel)
    tls = cfg.get("tls") or {}
    cert = tls.get("cert") or "/etc/hysteria/server.crt"
    key = tls.get("key") or "/etc/hysteria/server.key"
    Path(cert).parent.mkdir(parents=True, exist_ok=True)
    code, out = run(["openssl", "req", "-x509", "-nodes", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                     "-keyout", key, "-out", cert, "-subj", f"/CN={cn}", "-days", "3650"], 30)
    if code:
        return {"error": out}
    code, fp = run(["openssl", "x509", "-noout", "-fingerprint", "-sha256", "-in", cert])
    pin = fp.split("=", 1)[-1].strip() if code == 0 else ""
    os.chmod(key, 0o640)
    share_with_hysteria(key)
    os.chmod(cert, 0o644)
    return {"cert": cert, "key": key, "pin_sha256": pin}


# ───────────────────────── HTTP ─────────────────────────
class Handler(BaseHTTPRequestHandler):
    panel: Panel = None
    server_version = "Hy2Panel"

    def log_message(self, fmt, *a):
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % a))

    # --- утилиты
    def send_json(self, obj, status=200, headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000:
            raise ValueError("too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def authed(self):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return "hy2s" in c and self.panel.check_token(c["hy2s"].value)

    # --- маршруты
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path in ("/", "/index.html"):
            data = (HERE / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; img-src 'self' data:")
            self.end_headers()
            self.wfile.write(data)
            return
        if not u.path.startswith("/api/"):
            return self.send_json({"error": "not found"}, 404)
        if u.path == "/api/session":
            return self.send_json({"authed": self.authed(), "version": VERSION})
        if not self.authed():
            return self.send_json({"error": "unauthorized"}, 401)
        q = urllib.parse.parse_qs(u.query)
        p = self.panel
        if u.path == "/api/config":
            cfg, raw, exists = read_hy_config(p)
            return self.send_json({"config": cfg, "raw": raw, "exists": exists, "panel": public_panel(p)})
        if u.path == "/api/service":
            return self.send_json(service_status(p))
        if u.path == "/api/logs":
            n = max(10, min(int(q.get("n", ["200"])[0]), 2000))
            _, out = run(["journalctl", "-u", p.data["service"], "-n", str(n), "--no-pager", "-o", "short-iso"], 15)
            return self.send_json({"logs": out})
        if u.path == "/api/stats":
            return self.send_json({
                "traffic": stats_call(p, "/traffic"),
                "online": stats_call(p, "/online"),
            })
        if u.path == "/api/uri":
            uri = build_uri(p, q.get("user", [""])[0])
            return self.send_json({"uri": uri})
        if u.path == "/api/backups":
            bdir = p.dir / "backups"
            names = sorted((x.name for x in bdir.glob("config-*.yaml")), reverse=True) if bdir.exists() else []
            return self.send_json({"backups": names})
        if u.path == "/api/backup":
            name = os.path.basename(q.get("name", [""])[0])
            f = p.dir / "backups" / name
            if not f.exists():
                return self.send_json({"error": "not found"}, 404)
            return self.send_json({"raw": f.read_text("utf-8")})
        return self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        self.mutate("POST")

    def do_PUT(self):
        self.mutate("PUT")

    def mutate(self, method):
        # CSRF: требуем JSON content-type (форма с другого сайта так не отправит) + SameSite cookie
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.send_json({"error": "bad content-type"}, 415)
        path = urllib.parse.urlparse(self.path).path
        p = self.panel
        try:
            data = self.body()
        except Exception:
            return self.send_json({"error": "bad json"}, 400)

        if path == "/api/login":
            ip = self.client_address[0]
            cnt, until = p.lock_fail.get(ip, (0, 0))
            if until > time.time():
                return self.send_json({"error": "Слишком много попыток, подождите минуту"}, 429)
            if verify_password(str(data.get("password", "")), p.data["password_hash"]):
                p.lock_fail.pop(ip, None)
                cookie = f"hy2s={p.make_token()}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_TTL}"
                return self.send_json({"ok": True}, headers={"Set-Cookie": cookie})
            cnt += 1
            p.lock_fail[ip] = (cnt, time.time() + 60 if cnt >= 5 else 0)
            time.sleep(0.6)
            return self.send_json({"error": "Неверный пароль"}, 403)

        if path == "/api/logout":
            return self.send_json({"ok": True}, headers={"Set-Cookie": "hy2s=; Max-Age=0; Path=/"})

        if not self.authed():
            return self.send_json({"error": "unauthorized"}, 401)

        if path == "/api/config" and method == "PUT":
            raw = data.get("raw")
            if raw is None:
                raw = dump_yaml(data.get("config") or {})
            ok, msg = validate(raw)
            if not ok:
                return self.send_json({"error": msg}, 422)
            write_hy_config(p, raw)
            res = {"ok": True, "raw": raw}
            if data.get("restart"):
                code, out = run(["systemctl", "restart", p.data["service"]], 30)
                time.sleep(1.2)
                res["restart"] = {"code": code, "out": out, **service_status(p)}
            return self.send_json(res)

        if path == "/api/preview":
            return self.send_json({"raw": dump_yaml(data.get("config") or {})})

        if path == "/api/service":
            act = data.get("action")
            if act not in ("start", "stop", "restart", "enable", "disable"):
                return self.send_json({"error": "bad action"}, 400)
            code, out = run(["systemctl", act, p.data["service"]], 30)
            time.sleep(0.8)
            return self.send_json({"code": code, "out": out, **service_status(p)})

        if path == "/api/panel":
            for k in ("config_path", "service", "binary", "public_host", "sni", "pin_sha256"):
                if k in data:
                    p.data[k] = str(data[k]).strip()
            if "insecure" in data:
                p.data["insecure"] = bool(data["insecure"])
            p.save()
            return self.send_json({"ok": True, "panel": public_panel(p)})

        if path == "/api/password":
            if not verify_password(str(data.get("old", "")), p.data["password_hash"]):
                return self.send_json({"error": "Старый пароль неверен"}, 403)
            new = str(data.get("new", ""))
            if len(new) < 8:
                return self.send_json({"error": "Минимум 8 символов"}, 422)
            p.data["password_hash"] = hash_password(new)
            p.data["secret"] = secrets.token_hex(32)  # разлогинит все сессии
            p.save()
            return self.send_json({"ok": True}, headers={"Set-Cookie": "hy2s=; Max-Age=0; Path=/"})

        if path == "/api/selfsigned":
            res = gen_selfsigned(p, str(data.get("cn") or "bing.com"))
            if "pin_sha256" in res:
                p.data["pin_sha256"] = res["pin_sha256"]
                p.save()
            return self.send_json(res, 200 if "error" not in res else 500)

        return self.send_json({"error": "not found"}, 404)


def public_panel(p: Panel):
    return {k: p.data.get(k, "") for k in ("config_path", "service", "binary", "public_host", "sni", "pin_sha256", "insecure")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", default=os.environ.get("HY2_PANEL_LISTEN", "127.0.0.1:8787"))
    ap.add_argument("--data", default=os.environ.get("HY2_PANEL_DATA", "/etc/hy2-panel"))
    ap.add_argument("--config", help="путь к config.yaml Hysteria (переопределяет сохранённый)")
    a = ap.parse_args()

    host, _, port = a.listen.rpartition(":")
    srv = ThreadingHTTPServer((host or "127.0.0.1", int(port)), Handler)
    panel = Panel(Path(a.data))
    if a.config:
        panel.data["config_path"] = a.config
        panel.save()
    Handler.panel = panel
    if panel.first_password:
        print("=" * 60)
        print(f" Первый запуск. Пароль администратора: {panel.first_password}")
        print(" (сменить можно в панели: Настройки → Пароль)")
        print("=" * 60, flush=True)
    print(f"Hy2 Panel: http://{a.listen}  config={panel.data['config_path']}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
