"""Smoke- и security-тесты API панели: запускает сервер во временной папке и проверяет основное.
Запуск: python3 -m unittest discover -s tests -v   (нужен PyYAML)
"""
import io
import json
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import server as hy_server  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.port = free_port()
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.data_dir = Path(cls.tmp.name) / "data"
        cls.cfg = Path(cls.tmp.name) / "hy.yaml"
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        cls.proc = subprocess.Popen(
            [
                sys.executable, str(ROOT / "server.py"),
                "--listen", f"127.0.0.1:{cls.port}",
                "--data", str(cls.data_dir),
                "--config", str(cls.cfg),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        cls.password = None
        cls._log = []
        started = False
        for line in cls.proc.stdout:
            cls._log.append(line)
            if "Пароль администратора" in line:
                cls.password = line.split(":", 1)[1].strip()
            if line.startswith("Hy2 Panel:"):
                started = True
                break
        if not started or not cls.password or cls.proc.poll() is not None:
            cls.proc.kill()
            cls.tmp.cleanup()
            raise RuntimeError("Server failed to start:\n" + "".join(cls._log))

        def _drain():
            for _ in cls.proc.stdout:
                pass

        cls._drain_thread = threading.Thread(target=_drain, daemon=True)
        cls._drain_thread.start()
        cls.cookie = None

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        try:
            cls.proc.wait(5)
        except subprocess.TimeoutExpired:
            cls.proc.kill()
            cls.proc.wait(5)
        if cls.proc.stdout:
            cls.proc.stdout.close()
        cls.tmp.cleanup()

    def call(self, path, method="GET", body=None, auth=True, cookie=None, ctype="application/json", headers=None):
        req = urllib.request.Request(self.base + path, method=method)
        if body is not None or method != "GET":
            req.data = json.dumps(body or {}).encode()
            req.add_header("Content-Type", ctype)
        tok = cookie if cookie is not None else (self.cookie if auth else None)
        if tok:
            req.add_header("Cookie", tok)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            r = self.opener.open(req, timeout=10)
        except urllib.error.HTTPError as e:
            r = e
        raw = r.read() or b"{}"
        return r.status, json.loads(raw), r.headers

    def raw_request(self, method, path, headers, body=b""):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:
            lines = [f"{method} {path} HTTP/1.1", f"Host: 127.0.0.1:{self.port}", "Connection: close"]
            lines.extend(f"{k}: {v}" for k, v in headers.items())
            payload = ("\r\n".join(lines) + "\r\n\r\n").encode() + body
            s.sendall(payload)
            resp = b""
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                resp += chunk
        status_line = resp.split(b"\r\n", 1)[0].decode("ascii", "replace")
        return int(status_line.split(" ")[1])

    def login(self, password=None):
        st, _, h = self.call("/api/login", "POST", {"password": password or self.password}, auth=False)
        self.assertEqual(st, 200)
        ck = h["Set-Cookie"].split(";")[0]
        type(self).cookie = ck
        return ck

    def test_01_auth_csrf_and_body_limits(self):
        self.assertEqual(self.call("/api/config", auth=False)[0], 401)
        self.assertEqual(self.call("/api/login", "POST", {"password": "bad"}, auth=False)[0], 403)
        ck = self.login()
        st, d, hdrs = self.call("/api/session", cookie=ck)
        self.assertEqual(st, 200)
        self.assertTrue(d["authed"])
        self.assertEqual(d["version"], hy_server.VERSION)
        self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(hdrs.get("Referrer-Policy"), "no-referrer")

        # CSRF: не JSON — отказ
        self.assertEqual(self.call("/api/config", "PUT", {}, cookie=ck, ctype="text/plain")[0], 415)
        # Отрицательный Content-Length -> 400
        self.assertEqual(
            self.raw_request("POST", "/api/preview", {"Content-Type": "application/json", "Content-Length": "-1"}),
            400,
        )
        # Слишком большое тело -> 413
        self.assertEqual(
            self.raw_request(
                "POST", "/api/preview",
                {"Content-Type": "application/json", "Content-Length": str(hy_server.MAX_BODY + 1)},
            ),
            413,
        )

        # Logout отзывает токен на сервере
        self.assertEqual(self.call("/api/logout", "POST", {}, cookie=ck)[0], 200)
        self.assertEqual(self.call("/api/config", cookie=ck)[0], 401)

    def test_02_config_validation_and_clean(self):
        self.assertEqual(hy_server.clean({"a": 0, "b": False, "c": "", "d": None, "e": {}, "f": []}), {"a": 0, "b": False})
        self.login()
        invalid_configs = [
            "auth: ['type']\n",
            "listen: ''\ntls: {cert: /c, key: /k}\nauth: {type: password, password: x}\n",
            "tls: {cert: /c, key: /k}\nauth: {type: userpass, userpass: ['bad']}\n",
            "tls: {cert: /c, key: /k}\nauth: {type: http}\n",
            "tls: {cert: /c, key: /k}\nauth: {type: command}\n",
            "tls: {cert: /c, key: /k}\nacme: {domains: [a.com]}\nauth: {type: password, password: x}\n",
            "tls: {cert: /c, key: /k}\nignoreClientBandwidth: true\nbandwidth: {up: 10 mbps}\nauth: {type: password, password: x}\n",
            "tls: {cert: /c, key: /k}\nobfs: {salamander: {password: x}}\nauth: {type: password, password: x}\n",
            "tls: {cert: /c, key: /k}\noutbounds: [{name: bad, type: wireguard}]\nauth: {type: password, password: x}\n",
        ]
        for raw in invalid_configs:
            st, _, _ = self.call("/api/config", "PUT", {"raw": raw})
            self.assertEqual(st, 422, f"Expected 422 for:\n{raw}")

    def test_03_panel_readonly_fields_and_uri(self):
        self.login()
        good = {
            "config": {
                "listen": ":443",
                "tls": {"cert": str(self.cfg.parent / "server.crt"), "key": str(self.cfg.parent / "server.key")},
                "obfs": {"type": "salamander", "salamander": {"password": "p w"}},
                "auth": {"type": "userpass", "userpass": {"alice": "s3cr:et"}},
            }
        }
        st, _, _ = self.call("/api/config", "PUT", good)
        self.assertEqual(st, 200)
        self.assertIn("alice: s3cr:et", self.cfg.read_text("utf-8"))

        # config_path, service, binary не должны меняться через /api/panel
        st, d, _ = self.call(
            "/api/panel", "POST",
            {
                "public_host": "2001:db8::1",
                "sni": "bing.com",
                "pin_sha256": "AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99",
                "insecure": False,
                "config_path": "/etc/passwd",
                "service": "sshd.service",
                "binary": "/bin/sh",
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(d["panel"]["config_path"], str(self.cfg))
        self.assertEqual(d["panel"]["service"], "hysteria-server.service")
        self.assertEqual(d["panel"]["binary"], "hysteria")

        # IPv6 в скобках + pinSHA256 без двоеточий и БЕЗ insecure=1 (совместимо с v2rayNG / Xray-core)
        uri = self.call("/api/uri?user=alice")[1]["uri"]
        self.assertTrue(uri.startswith("hysteria2://alice:s3cr%3Aet@[2001:db8::1]:443/"))
        self.assertIn("obfs-password=p%20w", uri)
        self.assertIn("pinSHA256=aabbccddeeff00112233445566778899", uri)
        self.assertNotIn("insecure=1", uri)
        self.assertNotIn("%3A", uri.split("?", 1)[1])

        # При явном включении insecure=true в настройках панели параметр добавляется вместе с pinSHA256
        self.assertEqual(self.call("/api/panel", "POST", {"insecure": True})[0], 200)
        uri_ins = self.call("/api/uri?user=alice")[1]["uri"]
        self.assertIn("pinSHA256=aabbccddeeff00112233445566778899", uri_ins)
        self.assertIn("insecure=1", uri_ins)

        # Невалидный public_host / sni / pin -> 422
        self.assertEqual(self.call("/api/panel", "POST", {"public_host": "bad/host"})[0], 422)
        self.assertEqual(self.call("/api/panel", "POST", {"sni": "a/CN=b"})[0], 422)
        self.assertEqual(self.call("/api/panel", "POST", {"pin_sha256": "not-a-pin"})[0], 422)

        # Режим password + ACME (без pinSHA256 и insecure)
        self.call("/api/panel", "POST", {"public_host": "vpn.example.com"})
        acme_cfg = {
            "config": {
                "listen": ":8443",
                "acme": {"domains": ["vpn.example.com"]},
                "auth": {"type": "password", "password": "pw:1"},
            }
        }
        self.assertEqual(self.call("/api/config", "PUT", acme_cfg)[0], 200)
        uri_pw = self.call("/api/uri?user=")[1]["uri"]
        self.assertTrue(uri_pw.startswith("hysteria2://pw%3A1@vpn.example.com:8443/"))
        self.assertNotIn("pinSHA256=", uri_pw)
        self.assertNotIn("insecure=1", uri_pw)

    def test_04_backups_and_query_validation(self):
        self.login()
        good = {
            "config": {
                "listen": ":443",
                "tls": {"cert": str(self.cfg.parent / "server.crt"), "key": str(self.cfg.parent / "server.key")},
                "auth": {"type": "userpass", "userpass": {"alice": "s1"}},
            }
        }
        self.assertEqual(self.call("/api/config", "PUT", good)[0], 200)
        self.assertEqual(self.call("/api/config", "PUT", good)[0], 200)
        bdir = self.data_dir / "backups"
        # Создаём старые копии, проверяем ротацию до 30 и уникальность имён за 1 секунду
        for _ in range(32):
            self.assertEqual(self.call("/api/config", "PUT", good)[0], 200)
        backups = self.call("/api/backups")[1]["backups"]
        self.assertEqual(len(backups), 30)
        self.assertTrue(bdir.exists())
        st, d, _ = self.call("/api/backup?name=" + backups[0])
        self.assertEqual(st, 200)
        self.assertIn("alice", d["raw"])

        self.assertEqual(self.call("/api/backup?name=")[0], 400)
        self.assertEqual(self.call("/api/backup?name=..")[0], 400)
        self.assertEqual(self.call("/api/backup?name=../panel.json")[0], 400)
        self.assertEqual(self.call("/api/backup?name=config-20990101-000000.yaml")[0], 404)
        self.assertEqual(self.call("/api/logs?n=abc")[0], 400)

    def test_05_stats_ssrf_blocked(self):
        self.login()
        cfg = {
            "config": {
                "listen": ":443",
                "tls": {"cert": "/c", "key": "/k"},
                "auth": {"type": "password", "password": "pw"},
                "trafficStats": {"listen": "169.254.169.254:80", "secret": "s"},
            }
        }
        self.assertEqual(self.call("/api/config", "PUT", cfg)[0], 200)
        st, d, _ = self.call("/api/stats")
        self.assertEqual(st, 200)
        self.assertIn("локальный адрес", d["traffic"]["error"])

        # Валидация trafficStats.secret: запрещаем не-ASCII (кириллицу), пробелы и переводы строк
        for bad_sec in ("секрет", "bad secret", "line1\nline2"):
            bad_cfg = {
                "config": {
                    "listen": ":443",
                    "tls": {"cert": "/c", "key": "/k"},
                    "auth": {"type": "password", "password": "pw"},
                    "trafficStats": {"listen": "127.0.0.1:9999", "secret": bad_sec},
                }
            }
            st, d, _ = self.call("/api/config", "PUT", bad_cfg)
            self.assertEqual(st, 422, bad_sec)
            self.assertIn("ASCII", d["error"])

        # Обычный ASCII-секрет принимается
        good_cfg = {
            "config": {
                "listen": ":443",
                "tls": {"cert": "/c", "key": "/k"},
                "auth": {"type": "password", "password": "pw"},
                "trafficStats": {"listen": "127.0.0.1:9999", "secret": "s3cr3t-ABC_123"},
            }
        }
        self.assertEqual(self.call("/api/config", "PUT", good_cfg)[0], 200)

        # Старый конфиг на диске с кириллицей в trafficStats.secret -> понятная ошибка, а не latin-1 codec
        self.cfg.write_text(
            "listen: ':443'\ntls:\n  cert: /c\n  key: /k\nauth:\n  type: password\n  password: pw\n"
            "trafficStats:\n  listen: 127.0.0.1:9999\n  secret: секрет\n",
            encoding="utf-8",
        )
        st, d, _ = self.call("/api/stats")
        self.assertEqual(st, 200)
        self.assertIn("не-ASCII", d["traffic"]["error"])
        self.assertNotIn("latin-1", d["traffic"]["error"])
        with tempfile.TemporaryDirectory() as td_kick:
            p_kick = hy_server.Panel(Path(td_kick))
            p_kick.data["config_path"] = str(self.cfg)
            kick_res = hy_server.stats_kick(p_kick, "alice")
            self.assertIn("не-ASCII", kick_res["error"])

    def test_06_selfsigned_validation(self):
        self.login()
        self.assertEqual(self.call("/api/selfsigned", "POST", {"cn": "bad/CN=evil"})[0], 422)
        self.assertEqual(self.call("/api/selfsigned", "POST", {"cn": "bing.com", "cert": "/etc/evil.crt"})[0], 422)
        self.assertEqual(self.call("/api/selfsigned", "POST", {"cn": "bing.com", "key": "/etc/evil.key"})[0], 422)

    def test_07_password_change_and_rate_limit(self):
        ck = self.login()
        self.assertEqual(self.call("/api/password", "POST", {"old": self.password, "new": "short"}, cookie=ck)[0], 422)
        new_pw = "new-secure-password-123"
        self.assertEqual(self.call("/api/password", "POST", {"old": self.password, "new": new_pw}, cookie=ck)[0], 200)
        # Старая cookie больше не действует
        self.assertEqual(self.call("/api/config", cookie=ck)[0], 401)
        # Новый пароль работает
        new_ck = self.login(new_pw)
        self.assertEqual(self.call("/api/session", cookie=new_ck)[0], 200)
        type(self).password = new_pw

        # 5 неверных попыток -> 429
        for _ in range(5):
            st, _, _ = self.call("/api/login", "POST", {"password": "wrong"}, auth=False)
            self.assertEqual(st, 403)
        st, _, _ = self.call("/api/login", "POST", {"password": new_pw}, auth=False)
        self.assertEqual(st, 429)

    def test_08_trust_proxy_secure_cookie_and_xff(self):
        port = free_port()
        tmp = tempfile.TemporaryDirectory()
        proc = subprocess.Popen(
            [
                sys.executable, str(ROOT / "server.py"),
                "--listen", f"127.0.0.1:{port}",
                "--data", tmp.name + "/data",
                "--config", tmp.name + "/hy.yaml",
                "--trust-proxy",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            pw = None
            for line in proc.stdout:
                if "Пароль администратора" in line:
                    pw = line.split(":", 1)[1].strip()
                if line.startswith("Hy2 Panel:"):
                    break
            self.assertTrue(pw)
            threading.Thread(target=lambda: [None for _ in proc.stdout], daemon=True).start()
            base = f"http://127.0.0.1:{port}"

            def req(body, hdrs):
                r = urllib.request.Request(
                    base + "/api/login",
                    data=json.dumps(body).encode(),
                    headers={"Content-Type": "application/json", **hdrs},
                    method="POST",
                )
                try:
                    resp = self.opener.open(r, timeout=5)
                except urllib.error.HTTPError as e:
                    resp = e
                resp.read()
                return resp.status, resp.headers

            # X-Forwarded-Proto: https -> Secure cookie, X-Forwarded-Prefix -> scoped Path
            st, h = req(
                {"password": pw},
                {
                    "X-Forwarded-Proto": "https",
                    "X-Forwarded-For": "198.51.100.1",
                    "X-Forwarded-Prefix": "/secretkey123",
                },
            )
            self.assertEqual(st, 200)
            sc = h.get("Set-Cookie", "")
            self.assertIn("Secure", sc)
            self.assertIn("Path=/secretkey123/", sc)

            # Невалидный X-Forwarded-Prefix игнорируется (Path=/)
            st, h = req(
                {"password": pw},
                {
                    "X-Forwarded-Proto": "https",
                    "X-Forwarded-For": "198.51.100.2",
                    "X-Forwarded-Prefix": "/bad;Domain=evil.com",
                },
            )
            self.assertEqual(st, 200)
            self.assertIn("Path=/;", h.get("Set-Cookie", ""))

            # Подмена левого IP в X-Forwarded-For не обходит rate limit (берётся правый IP от прокси)
            for i in range(5):
                st, _ = req({"password": "wrong"}, {"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.10"})
                self.assertEqual(st, 403)
            st, _ = req({"password": pw}, {"X-Forwarded-For": "10.0.0.99, 203.0.113.10"})
            self.assertEqual(st, 429)
            # Другой реальный клиент (правый IP) не заблокирован
            st, _ = req({"password": pw}, {"X-Forwarded-For": "203.0.113.20"})
            self.assertEqual(st, 200)
        finally:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)
            if proc.stdout:
                proc.stdout.close()
            tmp.cleanup()

    def test_background_update_lock(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            panel = hy_server.Panel(Path(tmp))
            opts = {"available": True, "migrate": True}
            tag = "v" + hy_server.VERSION
            with patch.object(hy_server, "system_options", return_value=opts), patch.object(hy_server, "run", return_value=(0, "")) as run:
                for bad in ("v0.1.0", "main", "v999.0.0"):
                    with self.assertRaises(ValueError):
                        hy_server.start_system_update(panel, True, bad)
                hy_server.start_system_update(panel, True, tag)
                with self.assertRaises(ValueError):
                    hy_server.start_system_update(panel, True, tag)
                self.assertEqual(run.call_count, 1)
                hy_server.save_phase(panel, "success", True, tag)
                state = hy_server.system_state(hy_server.Panel(Path(tmp)))
                self.assertTrue(state["requested_migration"])
                self.assertNotIn("migrate", state)
                self.assertFalse(hy_server.system_busy(panel))

    def test_09_update_helpers_and_api(self):
        # Сравнение версий
        self.assertLess(hy_server._ver_tuple("0.5.1"), hy_server._ver_tuple("0.6.0"))
        self.assertGreater(hy_server._ver_tuple("v0.10.0"), hy_server._ver_tuple("0.6.0"))
        self.assertEqual(hy_server._ver_tuple("bad"), ())

        # DEFAULT_HY_CONFIG проходит validate (при заполненном пользователе)
        cfg = json.loads(json.dumps(hy_server.DEFAULT_HY_CONFIG))
        self.assertEqual(cfg["listen"], ":443")
        self.assertNotIn("sniGuard", cfg["tls"])
        self.assertNotIn("sniff", cfg)
        self.assertNotIn("acl", cfg)
        cfg["auth"]["userpass"]["user1"] = "secret-pass"
        ok, msg = hy_server.validate(hy_server.dump_yaml(cfg))
        self.assertTrue(ok, msg)

        def make_tar(entries):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tf:
                for name, data in entries.items():
                    raw = data.encode("utf-8")
                    ti = tarfile.TarInfo(name=name)
                    ti.size = len(raw)
                    tf.addfile(ti, io.BytesIO(raw))
            return buf.getvalue()

        good_srv = 'VERSION = "0.6.1"\nx = 1\n'
        good_html = '<!DOCTYPE html><html><head><title>Hy2 Panel</title></head><body><script></script></body></html>'
        s, h = hy_server._extract_panel_files(
            make_tar({"repo-abc/server.py": good_srv, "repo-abc/index.html": good_html}),
            expected_version="0.6.1",
        )
        self.assertIn("0.6.1", s)
        self.assertIn("Hy2 Panel", h)

        # Проверка отсева некорректных архивов
        with self.assertRaises(ValueError):
            hy_server._extract_panel_files(make_tar({"repo-abc/server.py": good_srv}))  # нет index.html
        with self.assertRaises(ValueError):
            hy_server._extract_panel_files(
                make_tar({"repo-abc/server.py": "def broken(:\n", "repo-abc/index.html": good_html})
            )
        with self.assertRaises(ValueError):
            hy_server._extract_panel_files(
                make_tar({"repo-abc/server.py": good_srv, "repo-abc/index.html": good_html}),
                expected_version="9.9.9",
            )
        with self.assertRaises(ValueError):
            hy_server._extract_panel_files(
                make_tar({"../server.py": good_srv, "../index.html": good_html})
            )

        # /api/update требует авторизации и JSON Content-Type
        self.assertEqual(self.call("/api/update", auth=False)[0], 401)
        self.assertEqual(self.call("/api/system-update", auth=False)[0], 401)
        self.assertEqual(self.call("/api/system-update", "POST", {}, auth=False)[0], 401)
        self.assertEqual(self.call("/api/system-update", "POST", {}, ctype="text/plain")[0], 415)
        self.assertEqual(self.call("/api/system-update", "POST", {"action": "migrate"})[0], 422)
        self.assertEqual(self.call("/api/system-update", "POST", {"action": "migrate", "confirm": True, "tag": "v0.7.1"})[0], 422)
        self.assertEqual(self.call("/api/system-update")[1]["available"], False)
        files = {"root/server.py": good_srv, "root/index.html": good_html,
                 "root/install.sh": "exit 0", "root/sync_tls.py": "pass"}
        self.assertEqual(len(hy_server._extract_panel_files(make_tar(files), full=True)), 4)
        with self.assertRaises(ValueError):
            hy_server._extract_panel_files(make_tar({**files, "other/install.sh": "exit 1"}), full=True)
        del files["root/install.sh"]
        with self.assertRaises(ValueError):
            hy_server._extract_panel_files(make_tar(files), full=True)
        self.assertEqual(self.call("/api/update", "POST", {}, auth=False, ctype="text/plain")[0], 415)

    def test_10_reset_config_to_defaults(self):
        self.assertEqual(self.call("/api/config/reset", "POST", {}, auth=False)[0], 401)
        self.assertEqual(self.call("/api/config/reset", "POST", {}, auth=False, ctype="text/plain")[0], 415)

        ck = self.cookie or self.login()
        st, _, _ = self.call("/api/panel", "POST", {"sni": "bing.com"}, cookie=ck)
        self.assertEqual(st, 200)

        cert_path = str(self.cfg.parent / "server.crt")
        key_path = str(self.cfg.parent / "server.key")
        custom_cfg = {
            "listen": ":8443",
            "tls": {"cert": cert_path, "key": key_path, "sniGuard": "strict"},
            "obfs": {"type": "salamander", "salamander": {"password": "obfs-pass"}},
            "quic": {"maxIdleTimeout": "20s"},
            "sniff": {"enable": True, "timeout": "2s"},
            "acl": {"inline": ["reject(127.0.0.0/8)"]},
            "outbounds": [{"name": "direct", "type": "direct"}],
            "auth": {"type": "userpass", "userpass": {"alice": "p1", "bob": "p2"}},
            "trafficStats": {"listen": "127.0.0.1:9876", "secret": "ts-sec"},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": custom_cfg}, cookie=ck)[0], 200)

        st, d, _ = self.call("/api/config/reset", "POST", {"restart": False}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertTrue(d["ok"])
        c = d["config"]
        self.assertEqual(c["listen"], ":443")
        self.assertNotIn("sniGuard", c["tls"])
        self.assertEqual(c["tls"]["cert"], cert_path)
        self.assertEqual(c["tls"]["key"], key_path)
        for key in ("acme", "obfs", "quic", "sniff", "acl", "outbounds"):
            self.assertNotIn(key, c)
        self.assertEqual(c["auth"], {"type": "userpass", "userpass": {"alice": "p1", "bob": "p2"}})
        self.assertEqual(c["trafficStats"], {"listen": "127.0.0.1:9876", "secret": "ts-sec"})
        self.assertEqual(c["masquerade"]["proxy"]["url"], "https://www.bing.com")

        backups = self.call("/api/backups", cookie=ck)[1]["backups"]
        self.assertTrue(backups)
        braw = self.call("/api/backup?name=" + backups[0], cookie=ck)[1]["raw"]
        self.assertIn("sniGuard", braw)

        # Сброс из режима acme + auth.type=password создаёт user1 и trafficStats
        pw_cfg = {
            "listen": ":9443",
            "acme": {"domains": ["vpn.example.com"]},
            "auth": {"type": "password", "password": "shared-pass"},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": pw_cfg}, cookie=ck)[0], 200)
        st, d, _ = self.call("/api/config/reset", "POST", {"restart": False}, cookie=ck)
        self.assertEqual(st, 200)
        c = d["config"]
        self.assertNotIn("acme", c)
        self.assertIn("tls", c)
        self.assertEqual(c["auth"]["type"], "userpass")
        self.assertIn("user1", c["auth"]["userpass"])
        self.assertEqual(c["trafficStats"]["listen"], "127.0.0.1:9999")
        self.assertTrue(c["trafficStats"].get("secret"))
        self.assertIn("panel", d)

        if shutil.which("openssl"):
            st_c, cert_d, _ = self.call("/api/selfsigned", "POST", {"cn": "bing.com"}, cookie=ck)
            self.assertEqual(st_c, 200)
            real_pin = cert_d["pin_sha256"]
            # Искажаем pin_sha256 и включаем insecure, проверяем что reset синхронизирует pin и сбрасывает insecure
            self.assertEqual(
                self.call("/api/panel", "POST", {"pin_sha256": "00" * 32, "insecure": True}, cookie=ck)[0],
                200,
            )
            st_r, r_d, _ = self.call("/api/config/reset", "POST", {"restart": False}, cookie=ck)
            self.assertEqual(st_r, 200)
            self.assertEqual(r_d["panel"]["pin_sha256"], real_pin)
            self.assertFalse(r_d["panel"]["insecure"])

    def test_11_self_test_api(self):
        self.assertEqual(self.call("/api/test", "POST", {}, auth=False)[0], 401)
        self.assertEqual(self.call("/api/test", "POST", {}, auth=False, ctype="text/plain")[0], 415)

        ck = self.cookie or self.login()
        secret_pw = "super-secret-hy2-pass-xyz"
        cfg = {
            "listen": ":443",
            "tls": {"cert": str(self.cfg.parent / "server.crt"), "key": str(self.cfg.parent / "server.key")},
            "auth": {"type": "userpass", "userpass": {"user1": secret_pw}},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": cfg}, cookie=ck)[0], 200)
        st, d, _ = self.call("/api/test", "POST", {}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertIsInstance(d.get("ok"), bool)
        self.assertIsInstance(d.get("checks"), list)
        self.assertTrue(d["checks"])
        self.assertIsInstance(d.get("summary"), str)
        self.assertNotIn(secret_pw, json.dumps(d, ensure_ascii=False))

    def test_12_client_config_and_kick(self):
        self.assertEqual(self.call("/api/client-config?user=alice", auth=False)[0], 401)
        ck = self.cookie or self.login()
        self.assertEqual(self.call("/api/client-config?user=alice&format=bad", cookie=ck)[0], 400)

        # Доменный доверенный сертификат (без insecure и pinSHA256 во всех форматах)
        managed = str(self.cfg.parent / "caddy-tls" / "current" / "chain.crt")
        dom_cfg = {
            "listen": ":443",
            "tls": {"cert": managed, "key": str(self.cfg.parent / "caddy-tls" / "current" / "server.key")},
            "auth": {"type": "userpass", "userpass": {"alice": "p:1"}},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": dom_cfg}, cookie=ck)[0], 200)
        self.assertEqual(
            self.call("/api/panel", "POST", {
                "public_host": "panel.example.com",
                "sni": "panel.example.com",
                "pin_sha256": "",
                "insecure": False,
            }, cookie=ck)[0],
            200,
        )
        # При сертификате домена /api/panel отклоняет pin_sha256 и insecure
        self.assertEqual(self.call("/api/panel", "POST", {"insecure": True}, cookie=ck)[0], 422)
        self.assertEqual(self.call("/api/client-config?user=nobody&format=hysteria", cookie=ck)[0], 404)

        import yaml
        st, d_hy, _ = self.call("/api/client-config?user=alice&format=hysteria", cookie=ck)
        self.assertEqual(st, 200)
        self.assertTrue(d_hy["trusted_tls"])
        self.assertEqual(d_hy["filename"], "hy2-alice.yaml")
        hy_obj = yaml.safe_load(d_hy["content"])
        self.assertEqual(hy_obj["server"], "panel.example.com:443")
        self.assertEqual(hy_obj["auth"], "alice:p:1")
        self.assertEqual(hy_obj["tls"], {"sni": "panel.example.com"})

        st, d_xr, _ = self.call("/api/client-config?user=alice&format=xray", cookie=ck)
        self.assertEqual(st, 200)
        xr_obj = json.loads(d_xr["content"])
        ob_xr = xr_obj["outbounds"][0]
        self.assertEqual(ob_xr["protocol"], "hysteria")
        self.assertEqual(ob_xr["streamSettings"]["hysteriaSettings"]["auth"], "alice:p:1")
        self.assertEqual(ob_xr["streamSettings"]["tlsSettings"], {"alpn": ["h3"], "serverName": "panel.example.com"})

        st, d_sb, _ = self.call("/api/client-config?user=alice&format=singbox", cookie=ck)
        self.assertEqual(st, 200)
        sb_obj = json.loads(d_sb["content"])
        ob_sb = sb_obj["outbounds"][0]
        self.assertEqual(ob_sb["type"], "hysteria2")
        self.assertEqual(ob_sb["server"], "panel.example.com")
        self.assertEqual(ob_sb["password"], "alice:p:1")
        self.assertEqual(ob_sb["tls"], {"enabled": True, "server_name": "panel.example.com"})

        # Скачивание файла с Content-Disposition и no-store
        req = urllib.request.Request(
            self.base + "/api/client-config?user=alice&format=hysteria&download=1",
            headers={"Cookie": ck},
        )
        with self.opener.open(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn('attachment; filename="hy2-alice.yaml"', resp.headers.get("Content-Disposition", ""))
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
            self.assertIn(b"panel.example.com:443", resp.read())

        # Самоподписанный сертификат + Salamander obfs (без allowInsecure в Xray)
        ss_cfg = {
            "listen": ":8443",
            "tls": {"cert": str(self.cfg.parent / "server.crt"), "key": str(self.cfg.parent / "server.key")},
            "obfs": {"type": "salamander", "salamander": {"password": "obfs-pw"}},
            "auth": {"type": "userpass", "userpass": {"alice": "p:1"}},
            "trafficStats": {"listen": "169.254.169.254:80", "secret": "s"},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": ss_cfg}, cookie=ck)[0], 200)
        self.assertEqual(
            self.call("/api/panel", "POST", {
                "pin_sha256": "AA:BB:CC:DD:EE:FF:00:11:22:33:44:55:66:77:88:99",
                "insecure": False,
            }, cookie=ck)[0],
            200,
        )
        hy_ss = yaml.safe_load(self.call("/api/client-config?user=alice&format=hysteria", cookie=ck)[1]["content"])
        self.assertEqual(hy_ss["obfs"]["salamander"]["password"], "obfs-pw")
        self.assertEqual(hy_ss["tls"]["pinSHA256"], "aabbccddeeff00112233445566778899")
        xr_ss = json.loads(self.call("/api/client-config?user=alice&format=xray", cookie=ck)[1]["content"])
        self.assertEqual(xr_ss["outbounds"][0]["streamSettings"]["tlsSettings"]["pinnedPeerCertSha256"], "aabbccddeeff00112233445566778899")
        self.assertNotIn("allowInsecure", xr_ss["outbounds"][0]["streamSettings"]["tlsSettings"])
        self.assertEqual(xr_ss["outbounds"][0]["streamSettings"]["finalmask"]["udp"][0]["settings"]["password"], "obfs-pw")
        sb_ss = json.loads(self.call("/api/client-config?user=alice&format=singbox", cookie=ck)[1]["content"])
        self.assertEqual(sb_ss["outbounds"][0]["obfs"]["password"], "obfs-pw")

        # Режим auth.type=password
        pw_cfg = {
            "listen": ":443",
            "acme": {"domains": ["panel.example.com"]},
            "auth": {"type": "password", "password": "shared-pw"},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": pw_cfg}, cookie=ck)[0], 200)
        pw_hy = yaml.safe_load(self.call("/api/client-config?user=&format=hysteria", cookie=ck)[1]["content"])
        self.assertEqual(pw_hy["auth"], "shared-pw")

        # Статус TLS в /api/service
        st, svc, _ = self.call("/api/service", cookie=ck)
        self.assertEqual(st, 200)
        self.assertIn("tls", svc)
        self.assertEqual(svc["tls"]["mode"], "acme")

        # /api/kick: авторизация, Content-Type, пустой user и защита от SSRF
        self.assertEqual(self.call("/api/kick", "POST", {"user": "alice"}, auth=False)[0], 401)
        self.assertEqual(self.call("/api/kick", "POST", {"user": "alice"}, auth=False, ctype="text/plain")[0], 415)
        self.assertEqual(self.call("/api/kick", "POST", {"user": ""}, cookie=ck)[0], 400)
        self.assertEqual(self.call("/api/config", "PUT", {"config": ss_cfg}, cookie=ck)[0], 200)
        st, kd, _ = self.call("/api/kick", "POST", {"user": "alice"}, cookie=ck)
        self.assertEqual(st, 502)
        self.assertIn("локальный адрес", kd["error"])

    def test_13_qr_and_port_hopping(self):
        # Проверка RS(syndrome == 0) и геометрии QR на V1, V4 и V8+
        for payload in (b"hi", b"A" * 60, b"hysteria2://user:pass@panel.example.com:443/?sni=panel.example.com&mport=20000-50000#user" * 2):
            ec_len = 10
            ec = hy_server._rs_encode(payload, ec_len)
            self.assertEqual(len(ec), ec_len)
            codeword = list(payload) + ec
            for i in range(ec_len):
                val = 0
                root = hy_server._GF_EXP[i]
                for coef in codeword:
                    val = hy_server._gf_mul(val, root) ^ coef
                self.assertEqual(val, 0)

        for sample in (
            "hi",
            "hysteria2://alice:pw@example.com:443/?sni=example.com#alice",
            "hysteria2://alice:" + ("x" * 170) + "@panel.example.com:443/?sni=panel.example.com#alice",
        ):
            mat = hy_server._qr_matrix(sample)
            size = len(mat)
            ver = (size - 17) // 4
            self.assertEqual(size, 17 + 4 * ver)
            for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
                for dr in range(7):
                    for dc in range(7):
                        exp = 1 if (dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)) else 0
                        self.assertEqual(mat[top + dr][left + dc], exp)
            self.assertEqual(mat[4 * ver + 9][8], 1)
            for i in range(8, size - 8):
                self.assertEqual(mat[6][i], 1 - (i % 2))
                self.assertEqual(mat[i][6], 1 - (i % 2))

        self.assertEqual(self.call("/api/qr?user=alice", auth=False)[0], 401)
        ck = self.cookie or self.login()

        managed = str(self.cfg.parent / "caddy-tls" / "current" / "chain.crt")
        dom_cfg = {
            "listen": ":443",
            "tls": {"cert": managed, "key": str(self.cfg.parent / "caddy-tls" / "current" / "server.key")},
            "auth": {"type": "userpass", "userpass": {"alice": "p1"}},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": dom_cfg}, cookie=ck)[0], 200)
        self.assertEqual(
            self.call("/api/panel", "POST", {
                "public_host": "panel.example.com",
                "sni": "panel.example.com",
                "pin_sha256": "",
                "insecure": False,
            }, cookie=ck)[0],
            200,
        )
        self.assertEqual(self.call("/api/qr?user=nobody", cookie=ck)[0], 404)
        st, qr, _ = self.call("/api/qr?user=alice", cookie=ck)
        self.assertEqual(st, 200)
        self.assertTrue(qr["svg"].startswith("<svg") and qr["svg"].endswith("</svg>"))
        self.assertGreaterEqual(qr["size"], 21)

        # Валидация port_hopping
        for bad in ("bad", "50000-20000", "70000", "20000-"):
            self.assertEqual(self.call("/api/panel", "POST", {"port_hopping": bad}, cookie=ck)[0], 422, bad)
        self.assertEqual(self.call("/api/panel", "POST", {"port_hopping": "20000-50000"}, cookie=ck)[0], 200)

        uri = self.call("/api/uri?user=alice", cookie=ck)[1]["uri"]
        self.assertIn("mport=20000-50000", uri)
        self.assertNotIn("insecure=", uri)
        self.assertNotIn("pinSHA256=", uri)

        import yaml
        hy = yaml.safe_load(self.call("/api/client-config?user=alice&format=hysteria", cookie=ck)[1]["content"])
        self.assertEqual(hy["server"], "panel.example.com:20000-50000")
        self.assertEqual(hy["transport"]["udp"]["hopInterval"], "30s")

        xr = json.loads(self.call("/api/client-config?user=alice&format=xray", cookie=ck)[1]["content"])
        masks = xr["outbounds"][0]["streamSettings"]["finalmask"]["udp"]
        self.assertTrue(any(m["type"] == "udphop" and m["settings"]["remotePorts"] == "20000-50000" for m in masks))

        sb = json.loads(self.call("/api/client-config?user=alice&format=singbox", cookie=ck)[1]["content"])
        ob_sb = sb["outbounds"][0]
        self.assertEqual(ob_sb["server_ports"], ["20000:50000"])
        self.assertEqual(ob_sb["hop_interval"], "30s")
        self.assertNotIn("server_port", ob_sb)

        # Очистка port_hopping возвращает обычный порт
        self.assertEqual(self.call("/api/panel", "POST", {"port_hopping": ""}, cookie=ck)[0], 200)
        self.assertNotIn("mport=", self.call("/api/uri?user=alice", cookie=ck)[1]["uri"])

    def test_14_logs_units_stats_clear_and_tls_sync(self):
        ck = self.cookie or self.login()

        # Проверка allowlist для /api/logs?unit=...
        expected_units = {
            "hysteria": "hysteria-server.service",
            "tls": "hy2-domain-tls.service",
            "caddy": "caddy.service",
            "panel": "hy2-panel.service",
        }
        for key, svc in expected_units.items():
            st, d, _ = self.call(f"/api/logs?unit={key}&n=10", cookie=ck)
            self.assertEqual(st, 200, key)
            self.assertEqual(d.get("unit"), key)
            self.assertEqual(d.get("service"), svc)
            self.assertIsInstance(d.get("logs"), str)
        for bad in ("sshd.service", "../etc", "unknown"):
            self.assertEqual(self.call(f"/api/logs?unit={bad}", cookie=ck)[0], 400, bad)

        # managed_tls в /api/config
        managed = str(self.cfg.parent / "caddy-tls" / "current" / "chain.crt")
        dom_cfg = {
            "listen": ":443",
            "tls": {"cert": managed, "key": str(self.cfg.parent / "caddy-tls" / "current" / "server.key")},
            "auth": {"type": "userpass", "userpass": {"alice": "p1"}},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": dom_cfg}, cookie=ck)[0], 200)
        cfg_resp = self.call("/api/config", cookie=ck)[1]
        self.assertTrue(cfg_resp["managed_tls"])
        mcp = cfg_resp.get("managed_cert_paths") or {}
        self.assertTrue(str(mcp.get("cert", "")).replace("\\", "/").endswith("caddy-tls/current/chain.crt"))
        self.assertTrue(str(mcp.get("key", "")).replace("\\", "/").endswith("caddy-tls/current/server.key"))

        acme_cfg = {
            "listen": ":443",
            "acme": {"domains": ["panel.example.com"]},
            "auth": {"type": "password", "password": "pw1"},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": acme_cfg}, cookie=ck)[0], 200)
        self.assertFalse(self.call("/api/config", cookie=ck)[1]["managed_tls"])

        ss_cfg = {
            "listen": ":443",
            "tls": {"cert": str(self.cfg.parent / "server.crt"), "key": str(self.cfg.parent / "server.key")},
            "auth": {"type": "userpass", "userpass": {"alice": "p1"}},
            "trafficStats": {"listen": "169.254.169.254:80", "secret": "s"},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": ss_cfg}, cookie=ck)[0], 200)
        self.assertFalse(self.call("/api/config", cookie=ck)[1]["managed_tls"])

        # /api/tls/sync: авторизация, Content-Type и отказ для не-доменного сертификата
        self.assertEqual(self.call("/api/tls/sync", "POST", {}, auth=False)[0], 401)
        self.assertEqual(self.call("/api/tls/sync", "POST", {}, auth=False, ctype="text/plain")[0], 415)
        self.assertEqual(self.call("/api/tls/sync", "POST", {}, cookie=ck)[0], 422)

        # /api/stats/clear: авторизация, Content-Type, SSRF-блок
        self.assertEqual(self.call("/api/stats/clear", "POST", {}, auth=False)[0], 401)
        self.assertEqual(self.call("/api/stats/clear", "POST", {}, auth=False, ctype="text/plain")[0], 415)
        st, cd, _ = self.call("/api/stats/clear", "POST", {}, cookie=ck)
        self.assertEqual(st, 502)
        self.assertIn("локальный адрес", cd["error"])

        # /api/stats/clear против локального mock-сервера trafficStats
        from http.server import BaseHTTPRequestHandler, HTTPServer
        seen = {}

        class MockStats(BaseHTTPRequestHandler):
            def log_message(self, fmt, *a):
                pass

            def do_GET(self):
                seen["path"] = self.path
                seen["auth"] = self.headers.get("Authorization")
                body = json.dumps({"alice": {"tx": 120, "rx": 45}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = HTTPServer(("127.0.0.1", 0), MockStats)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            mock_cfg = {
                "listen": ":443",
                "tls": {"cert": str(self.cfg.parent / "server.crt"), "key": str(self.cfg.parent / "server.key")},
                "auth": {"type": "userpass", "userpass": {"alice": "p1"}},
                "trafficStats": {"listen": f"127.0.0.1:{srv.server_port}", "secret": "mock-secret"},
            }
            self.assertEqual(self.call("/api/config", "PUT", {"config": mock_cfg}, cookie=ck)[0], 200)
            st, res, _ = self.call("/api/stats/clear", "POST", {}, cookie=ck)
            self.assertEqual(st, 200)
            self.assertTrue(res["ok"])
            self.assertEqual(res["traffic"], {"alice": {"tx": 120, "rx": 45}})
            self.assertEqual(seen["path"], "/traffic?clear=1")
            self.assertEqual(seen["auth"], "mock-secret")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_15_csp_nonce_caddy_conflict_and_checksums(self):
        import hashlib
        import re

        # Строгий CSP nonce на GET / (меняется между запросами, без 'unsafe-inline' в script-src)
        nonces = []
        for _ in range(2):
            with self.opener.open(self.base + "/", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                csp = resp.headers.get("Content-Security-Policy") or ""
                body = resp.read().decode("utf-8")
            m = re.search(r"script-src 'self' 'nonce-([^']+)'", csp)
            self.assertIsNotNone(m, csp)
            nonce = m.group(1)
            self.assertIn(f"style-src 'self' 'nonce-{nonce}'", csp)
            self.assertIn(f'<script nonce="{nonce}">', body)
            self.assertIn(f'<style nonce="{nonce}">', body)
            self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
            nonces.append(nonce)
        self.assertNotEqual(nonces[0], nonces[1])

        # Валидация listen-порта и защита от конфликта masquerade.listenHTTP/HTTPS с Caddy
        base_cfg = "tls: {cert: /c, key: /k}\nauth: {type: password, password: pw}\n"
        self.assertFalse(hy_server.validate("listen: ':99999'\n" + base_cfg)[0])
        self.assertFalse(hy_server.validate("listen: ':0'\n" + base_cfg)[0])
        self.assertTrue(hy_server.validate("listen: ':443'\n" + base_cfg)[0])

        masq_80 = "listen: ':443'\nmasquerade: {type: string, listenHTTP: ':80'}\n" + base_cfg
        masq_443 = "listen: ':443'\nmasquerade: {type: string, listenHTTPS: ':443'}\n" + base_cfg
        masq_8080 = "listen: ':443'\nmasquerade: {type: string, listenHTTP: ':8080'}\n" + base_cfg
        self.assertTrue(hy_server.validate(masq_80, caddy_active=False)[0])
        self.assertTrue(hy_server.validate(masq_443, caddy_active=False)[0])
        self.assertFalse(hy_server.validate(masq_80, caddy_active=True)[0])
        self.assertFalse(hy_server.validate(masq_443, caddy_active=True)[0])
        self.assertTrue(hy_server.validate(masq_8080, caddy_active=True)[0])

        # Проверка парсинга и сверки SHA256SUMS
        files = {"server.py": "VERSION = '1.0.0'\n", "index.html": "<title>Hy2 Panel</title>"}
        sums_ok = "".join(
            f"{hashlib.sha256(v.encode('utf-8')).hexdigest()}  {k}\n" for k, v in files.items()
        )
        parsed = hy_server._parse_sha256sums(sums_ok)
        self.assertEqual(set(parsed), {"server.py", "index.html"})
        hy_server._verify_release_checksums(files, sums_ok)

        with self.assertRaises(ValueError):
            hy_server._verify_release_checksums({**files, "server.py": "tampered"}, sums_ok)
        with self.assertRaises(ValueError):
            hy_server._verify_release_checksums({**files, "install.sh": "exit 0"}, sums_ok)
        with self.assertRaises(ValueError):
            hy_server._parse_sha256sums("not-a-valid-sha256-line")

    def test_16_users_meta_toggle_quotas_and_subscription(self):
        import base64
        from datetime import datetime, timezone
        from http.server import BaseHTTPRequestHandler, HTTPServer
        import yaml

        self.assertEqual(self.call("/api/users/meta", auth=False)[0], 401)
        self.assertEqual(self.call("/api/users/meta", "POST", {}, auth=False, ctype="text/plain")[0], 415)
        self.assertEqual(self.call("/api/users/toggle", "POST", {}, auth=False)[0], 401)
        self.assertEqual(self.call("/api/users/toggle", "POST", {}, auth=False, ctype="text/plain")[0], 415)

        ck = self.cookie or self.login()
        managed = str(self.cfg.parent / "caddy-tls" / "current" / "chain.crt")
        dom_cfg = {
            "listen": ":443",
            "tls": {"cert": managed, "key": str(self.cfg.parent / "caddy-tls" / "current" / "server.key")},
            "auth": {"type": "userpass", "userpass": {"alice": "alice-pw", "bob": "bob-pw"}},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": dom_cfg}, cookie=ck)[0], 200)
        self.assertEqual(
            self.call("/api/panel", "POST", {
                "public_host": "panel.example.com",
                "sni": "panel.example.com",
                "pin_sha256": "",
                "insecure": False,
            }, cookie=ck)[0],
            200,
        )

        # Валидация meta
        self.assertEqual(self.call("/api/users/meta", "POST", {"user": "bob", "expires_at": "bad-date"}, cookie=ck)[0], 422)
        self.assertEqual(self.call("/api/users/meta", "POST", {"user": "bob", "quota_gb": -5}, cookie=ck)[0], 422)

        # Создание метаданных и подписки
        st, d, _ = self.call("/api/users/meta", "POST", {
            "user": "bob",
            "note": "phone",
            "quota_gb": 10,
            "expires_at": "2099-01-31",
            "sub_action": "enable",
        }, cookie=ck)
        self.assertEqual(st, 200)
        bob_meta = d["users"]["bob"]
        self.assertEqual(bob_meta["note"], "phone")
        self.assertEqual(bob_meta["quota_gb"], 10.0)
        self.assertEqual(bob_meta["expires_at"], "2099-01-31")
        token = bob_meta["sub_token"]
        self.assertTrue(len(token) >= 24)
        self.assertNotIn("disabled_password", bob_meta)

        # /sub/<token> без авторизации
        def fetch_sub(path):
            try:
                with self.opener.open(self.base + path, timeout=5) as r:
                    return r.status, r.read().decode("utf-8"), r.headers
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode("utf-8"), e.headers

        st, body, hdrs = fetch_sub(f"/sub/{token}")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("Cache-Control"), "no-store")
        self.assertIn("total=10737418240", hdrs.get("Subscription-Userinfo", ""))
        decoded = base64.b64decode(body.strip()).decode("utf-8")
        self.assertIn("panel.example.com:443", decoded)
        self.assertNotIn("insecure=", decoded)
        self.assertNotIn("pinSHA256=", decoded)

        st_u, body_u, _ = fetch_sub(f"/sub/{token}?format=uri")
        self.assertEqual(st_u, 200)
        self.assertTrue(body_u.startswith("hysteria2://bob:bob-pw@panel.example.com:443/"))

        st_h, body_h, _ = fetch_sub(f"/sub/{token}?format=hysteria")
        self.assertEqual(st_h, 200)
        self.assertEqual(yaml.safe_load(body_h)["auth"], "bob:bob-pw")
        self.assertNotIn("insecure", body_h)

        st_x, body_x, _ = fetch_sub(f"/sub/{token}?format=xray")
        self.assertEqual(st_x, 200)
        self.assertEqual(json.loads(body_x)["outbounds"][0]["protocol"], "hysteria")

        st_s, body_s, _ = fetch_sub(f"/sub/{token}?format=singbox")
        self.assertEqual(st_s, 200)
        self.assertEqual(json.loads(body_s)["outbounds"][0]["type"], "hysteria2")

        self.assertEqual(fetch_sub(f"/sub/{token}?format=nope")[0], 400)
        self.assertEqual(fetch_sub("/sub/not-a-valid-token-0000000000000")[0], 404)

        # Отключение bob: пароль скрыт, из config.yaml удалён, подписка отдаёт 404
        st, td, _ = self.call("/api/users/toggle", "POST", {"user": "bob", "disabled": True, "restart": False}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertNotIn("bob", td["config"]["auth"]["userpass"])
        self.assertTrue(td["users"]["bob"]["disabled"])
        self.assertNotIn("disabled_password", td["users"]["bob"])
        self.assertEqual(fetch_sub(f"/sub/{token}")[0], 404)

        # Единственного активного пользователя (alice) можно отключить и снова включить
        st, tlast, _ = self.call("/api/users/toggle", "POST", {"user": "alice", "disabled": True, "restart": False}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertEqual(tlast["config"]["auth"]["userpass"], {})
        self.assertTrue(tlast["users"]["alice"]["disabled"])
        st, tare, _ = self.call("/api/users/toggle", "POST", {"user": "alice", "disabled": False, "restart": False}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertIn("alice", tare["config"]["auth"]["userpass"])
        self.assertFalse(tare["users"]["alice"]["disabled"])

        # Повторное включение bob восстанавливает прежний пароль
        st, te, _ = self.call("/api/users/toggle", "POST", {"user": "bob", "disabled": False, "restart": False}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertEqual(te["config"]["auth"]["userpass"]["bob"], "bob-pw")
        self.assertFalse(te["users"]["bob"]["disabled"])
        self.assertEqual(fetch_sub(f"/sub/{token}")[0], 200)

        # Перевыпуск и отключение токена подписки
        st, rot, _ = self.call("/api/users/meta", "POST", {"user": "bob", "sub_action": "rotate"}, cookie=ck)
        self.assertEqual(st, 200)
        new_token = rot["users"]["bob"]["sub_token"]
        self.assertNotEqual(new_token, token)
        self.assertEqual(fetch_sub(f"/sub/{token}")[0], 404)
        self.assertEqual(fetch_sub(f"/sub/{new_token}")[0], 200)
        self.assertEqual(self.call("/api/users/meta", "POST", {"user": "bob", "sub_action": "disable"}, cookie=ck)[0], 200)
        self.assertEqual(fetch_sub(f"/sub/{new_token}")[0], 404)

        # Unit-проверка enforce_user_limits (квота + истечение срока)
        class MockTraffic(BaseHTTPRequestHandler):
            def log_message(self, fmt, *a):
                pass

            def do_GET(self):
                payload = json.dumps({"bob": {"tx": 2 * 1024**3, "rx": 1024**2}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        srv = HTTPServer(("127.0.0.1", 0), MockTraffic)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as td_dir:
                p_obj = hy_server.Panel(Path(td_dir))
                cfg_path = Path(td_dir) / "cfg.yaml"
                p_obj.data["config_path"] = str(cfg_path)
                cfg_path.write_text(
                    yaml.safe_dump({
                        "listen": ":443",
                        "tls": {"cert": str(Path(td_dir) / "caddy-tls/current/chain.crt"), "key": str(Path(td_dir) / "caddy-tls/current/server.key")},
                        "auth": {"type": "userpass", "userpass": {"alice": "a-pw", "bob": "b-pw", "carol": "c-pw"}},
                        "trafficStats": {"listen": f"127.0.0.1:{srv.server_port}"},
                    }),
                    encoding="utf-8",
                )
                hy_server.update_user_meta(p_obj, "bob", {"quota_gb": 1})
                hy_server.update_user_meta(p_obj, "carol", {"expires_at": "2020-01-01"})
                res = hy_server.enforce_user_limits(
                    p_obj, now_utc=datetime(2026, 12, 27, tzinfo=timezone.utc), restart=False
                )
                self.assertEqual(set(res["disabled"]), {"bob", "carol"})
                after = yaml.safe_load(cfg_path.read_text("utf-8"))
                self.assertEqual(list(after["auth"]["userpass"].keys()), ["alice"])
                self.assertEqual(p_obj.data["users_meta"]["bob"]["disabled_password"], "b-pw")
                self.assertEqual(p_obj.data["users_meta"]["carol"]["disabled_password"], "c-pw")
                # Если последний оставшийся пользователь нарушил срок, он тоже отключается
                hy_server.update_user_meta(p_obj, "alice", {"expires_at": "2020-01-01"})
                res_last = hy_server.enforce_user_limits(
                    p_obj, now_utc=datetime(2026, 12, 27, tzinfo=timezone.utc), restart=False
                )
                self.assertEqual(res_last["disabled"], ["alice"])
                after_last = yaml.safe_load(cfg_path.read_text("utf-8"))
                self.assertEqual(after_last["auth"]["userpass"], {})
                self.assertEqual(p_obj.data["users_meta"]["alice"]["disabled_password"], "a-pw")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_17_backup_export_import_alerts_and_client_compat(self):
        from unittest.mock import patch
        import yaml

        self.assertEqual(self.call("/api/backup/export", "POST", {}, auth=False)[0], 401)
        self.assertEqual(self.call("/api/backup/import", "POST", {}, auth=False, ctype="text/plain")[0], 415)
        self.assertEqual(self.call("/api/alerts", auth=False)[0], 401)
        self.assertEqual(self.call("/api/alerts", "POST", {}, auth=False, ctype="text/plain")[0], 415)

        ck = self.cookie or self.login()
        managed = str(self.cfg.parent / "caddy-tls" / "current" / "chain.crt")
        orig_cfg = {
            "listen": ":443",
            "tls": {"cert": managed, "key": str(self.cfg.parent / "caddy-tls" / "current" / "server.key")},
            "obfs": {"type": "salamander", "salamander": {"password": "obfs-matrix-pw"}},
            "auth": {"type": "userpass", "userpass": {"alice": "a-pass", "bob": "b-pass"}},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": orig_cfg}, cookie=ck)[0], 200)
        self.assertEqual(
            self.call("/api/panel", "POST", {
                "public_host": "panel.example.com",
                "sni": "panel.example.com",
                "port_hopping": "20000-50000",
                "pin_sha256": "",
                "insecure": False,
            }, cookie=ck)[0],
            200,
        )
        self.assertEqual(self.call("/api/users/meta", "POST", {"user": "alice", "note": "backup-note"}, cookie=ck)[0], 200)

        # Матрица совместимости клиентов (hysteria, xray/v2rayNG, singbox) на доверенном TLS + obfs + mport
        for fmt in ("hysteria", "xray", "singbox"):
            st, cc, _ = self.call(f"/api/client-config?user=alice&format={fmt}", cookie=ck)
            self.assertEqual(st, 200, fmt)
            self.assertTrue(cc["trusted_tls"])
            raw = cc["content"]
            for forbidden in ("insecure", "pinSHA256", "allowInsecure", "pinnedPeerCertSha256"):
                self.assertNotIn(forbidden, raw, (fmt, forbidden))
            obj = yaml.safe_load(raw) if fmt == "hysteria" else json.loads(raw)
            if fmt == "hysteria":
                self.assertEqual(obj["tls"], {"sni": "panel.example.com"})
                self.assertEqual(obj["obfs"]["type"], "salamander")
                self.assertEqual(obj["transport"]["udp"]["hopInterval"], "30s")
            elif fmt == "xray":
                stream = obj["outbounds"][0]["streamSettings"]
                self.assertEqual(stream["tlsSettings"], {"alpn": ["h3"], "serverName": "panel.example.com"})
                self.assertEqual({m["type"] for m in stream["finalmask"]["udp"]}, {"salamander", "udphop"})
            else:
                ob = obj["outbounds"][0]
                self.assertEqual(ob["tls"], {"enabled": True, "server_name": "panel.example.com"})
                self.assertEqual(ob["obfs"]["type"], "salamander")
                self.assertEqual(ob["server_ports"], ["20000:50000"])

        # Зашифрованный снимок (экспорт -> валидация ошибок -> импорт)
        if shutil.which("openssl"):
            self.assertEqual(self.call("/api/backup/export", "POST", {"passphrase": "short"}, cookie=ck)[0], 422)
            st, exp, _ = self.call("/api/backup/export", "POST", {"passphrase": "strong-backup-pass"}, cookie=ck)
            self.assertEqual(st, 200)
            self.assertTrue(exp["filename"].endswith(".hy2bak"))
            blob = exp["content"]

            self.assertEqual(
                self.call("/api/backup/import", "POST", {"content": blob, "passphrase": "wrong-backup-pass", "restart": False}, cookie=ck)[0],
                422,
            )
            tampered = json.loads(blob)
            tampered["mac"] = "00" * 32
            self.assertEqual(
                self.call("/api/backup/import", "POST", {"content": json.dumps(tampered), "passphrase": "strong-backup-pass", "restart": False}, cookie=ck)[0],
                422,
            )

            # Изменяем заметку и config, затем восстанавливаем из снимка
            self.call("/api/users/meta", "POST", {"user": "alice", "note": "changed"}, cookie=ck)
            pw_hash_before = json.loads((self.data_dir / "panel.json").read_text("utf-8"))["password_hash"]
            st, imp, _ = self.call(
                "/api/backup/import", "POST",
                {"content": blob, "passphrase": "strong-backup-pass", "restart": False},
                cookie=ck,
            )
            self.assertEqual(st, 200)
            self.assertEqual(imp["users"]["alice"]["note"], "backup-note")
            self.assertEqual(imp["panel"]["port_hopping"], "20000-50000")
            pw_hash_after = json.loads((self.data_dir / "panel.json").read_text("utf-8"))["password_hash"]
            self.assertEqual(pw_hash_before, pw_hash_after)

        # Telegram alerts: валидация, сокрытие токена, clear_token и cooldown дедупликация
        fake_tok = "12345678:ABCDEFGHIJKLMNOPQRSTUVWXYZabcd"
        self.assertEqual(self.call("/api/alerts", "POST", {"bot_token": "bad"}, cookie=ck)[0], 422)
        self.assertEqual(self.call("/api/alerts", "POST", {"chat_id": "bad chat id"}, cookie=ck)[0], 422)
        self.assertEqual(self.call("/api/alerts", "POST", {"enabled": True}, cookie=ck)[0], 422)
        st, al, _ = self.call("/api/alerts", "POST", {
            "enabled": True, "bot_token": fake_tok, "chat_id": "-1001234567", "tls_warn_days": 14,
        }, cookie=ck)
        self.assertEqual(st, 200)
        self.assertTrue(al["alerts"]["has_bot_token"])
        self.assertNotIn(fake_tok, json.dumps(al))
        self.assertNotIn(fake_tok, json.dumps(self.call("/api/alerts", cookie=ck)[1]))
        st, al2, _ = self.call("/api/alerts", "POST", {"clear_token": True}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertFalse(al2["alerts"]["has_bot_token"])
        self.assertFalse(al2["alerts"]["enabled"])

        with tempfile.TemporaryDirectory() as td_dir:
            p_obj = hy_server.Panel(Path(td_dir))
            hy_server.update_alerts(p_obj, {"enabled": True, "bot_token": fake_tok, "chat_id": "-1001234567", "tls_warn_days": 14})
            bad_st = {"active": "failed", "tls": {"mode": "domain", "days_left": 3, "expires_at": "2026-12-30", "timer": "inactive"}}
            ok_st = {"active": "active", "tls": {"mode": "domain", "days_left": 60, "expires_at": "2027-02-25", "timer": "active"}}
            with patch.object(hy_server, "service_status", return_value=bad_st), patch.object(hy_server, "send_telegram_alert") as m_send:
                s1 = hy_server.check_health_alerts(p_obj, now_mono=100.0)
                s2 = hy_server.check_health_alerts(p_obj, now_mono=200.0)
                s3 = hy_server.check_health_alerts(p_obj, now_mono=100.0 + 43201.0)
                self.assertEqual(set(s1), {"svc_down", "tls_expiring", "tls_timer_down"})
                self.assertEqual(s2, [])
                self.assertEqual(set(s3), {"svc_down", "tls_expiring", "tls_timer_down"})
                self.assertEqual(m_send.call_count, 6)
            with patch.object(hy_server, "service_status", return_value=ok_st):
                self.assertEqual(hy_server.check_health_alerts(p_obj, now_mono=50000.0), [])
                self.assertEqual(p_obj._alert_sent, {})

    def test_18_presets_history_system_and_autoreset(self):
        from datetime import datetime, timezone
        from unittest.mock import patch

        self.assertEqual(self.call("/api/stats/history", auth=False)[0], 401)
        self.assertEqual(self.call("/api/system", auth=False)[0], 401)

        ck = self.cookie or self.login()
        managed = str(self.cfg.parent / "caddy-tls" / "current" / "chain.crt")
        dom_cfg = {
            "listen": ":443",
            "tls": {"cert": managed, "key": str(self.cfg.parent / "caddy-tls" / "current" / "server.key")},
            "auth": {"type": "userpass", "userpass": {"alice": "p1", "bob": "p2"}},
            "trafficStats": {"listen": "127.0.0.1:9999", "secret": "ascii-sec"},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": dom_cfg}, cookie=ck)[0], 200)

        # 1. Пресеты базовые / рекомендуемые (v0.6+)
        self.assertEqual(self.call("/api/config/reset", "POST", {"preset": "invalid", "restart": False}, cookie=ck)[0], 422)
        st, r_rec, _ = self.call("/api/config/reset", "POST", {"preset": "recommended", "restart": False}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertEqual(r_rec["preset"], "recommended")
        rec_cfg = r_rec["config"]
        self.assertEqual(rec_cfg["tls"]["sniGuard"], "dns-san")
        self.assertTrue(rec_cfg["sniff"]["enable"])
        self.assertIn("reject(127.0.0.0/8)", rec_cfg["acl"]["inline"])
        self.assertIn("reject(169.254.0.0/16)", rec_cfg["acl"]["inline"])
        self.assertEqual(rec_cfg["auth"]["userpass"], {"alice": "p1", "bob": "p2"})
        self.assertEqual(rec_cfg["tls"]["cert"], managed)

        st, r_bas, _ = self.call("/api/config/reset", "POST", {"preset": "basic", "restart": False}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertEqual(r_bas["preset"], "basic")
        self.assertNotIn("sniGuard", r_bas["config"]["tls"])
        self.assertNotIn("sniff", r_bas["config"])
        self.assertNotIn("acl", r_bas["config"])

        # 2. История трафика и GET /api/stats/history
        self.assertEqual(self.call("/api/stats/history?range=bad", cookie=ck)[0], 400)
        for rng in ("24h", "7d", "30d"):
            st, h, _ = self.call(f"/api/stats/history?range={rng}", cookie=ck)
            self.assertEqual(st, 200)
            self.assertEqual(h["range"], rng)
            self.assertTrue(len(h["points"]) >= 24)

        with tempfile.TemporaryDirectory() as td:
            p = hy_server.Panel(Path(td))
            p.data["config_path"] = str(self.cfg)
            base_ts = 1_766_800_000
            # Первый сэмпл — инициализация базы (без ложного всплеска)
            self.assertTrue(hy_server.record_traffic_sample(p, {"alice": {"tx": 1000, "rx": 500}}, {"alice": 2}, now_ts=base_ts))
            self.assertTrue(hy_server.record_traffic_sample(p, {"alice": {"tx": 1600, "rx": 900}}, {"alice": 1, "bob": 1}, now_ts=base_ts + 60))
            # Имитация перезапуска Hysteria (счётчики обнулились и пошли заново)
            self.assertTrue(hy_server.record_traffic_sample(p, {"alice": {"tx": 200, "rx": 100}}, {"alice": 1}, now_ts=base_ts + 120))
            hist = hy_server.get_traffic_history(p, "24h", now_ts=base_ts + 120)
            self.assertEqual(hist["total_tx"], 800)   # 600 + 200
            self.assertEqual(hist["total_rx"], 500)   # 400 + 100
            self.assertEqual(hist["peak_online"], 2)

            # 3. Постоянный учёт трафика без квоты + месячный автосброс
            with patch.object(hy_server, "stats_call", return_value={"alice": {"tx": 500, "rx": 300}, "bob": {"tx": 100, "rx": 50}}):
                hy_server.enforce_user_limits(p, now_utc=datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc), restart=False)
            meta = hy_server.public_users_meta(p)
            self.assertEqual(meta["alice"]["used_bytes"], 800)
            self.assertEqual(meta["bob"]["used_bytes"], 150)

            hy_server.update_user_meta(p, "alice", {"quota_reset_day": 15})
            with patch.object(hy_server, "stats_call", return_value={"alice": {"tx": 0, "rx": 0}}):
                hy_server.enforce_user_limits(p, now_utc=datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc), restart=False)
            self.assertEqual(hy_server.public_users_meta(p)["alice"]["used_bytes"], 800)
            # 15-го числа счётчик сбрасывается (один раз за месяц)
            with patch.object(hy_server, "stats_call", return_value={"alice": {"tx": 0, "rx": 0}}):
                hy_server.enforce_user_limits(p, now_utc=datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc), restart=False)
            self.assertEqual(hy_server.public_users_meta(p)["alice"]["used_bytes"], 0)
            with patch.object(hy_server, "stats_call", return_value={"alice": {"tx": 250, "rx": 50}}):
                hy_server.enforce_user_limits(p, now_utc=datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc), restart=False)
            self.assertEqual(hy_server.public_users_meta(p)["alice"]["used_bytes"], 300)

        # 4. Валидация quota_reset_day через API
        self.assertEqual(self.call("/api/users/meta", "POST", {"user": "alice", "quota_reset_day": -1}, cookie=ck)[0], 422)
        self.assertEqual(self.call("/api/users/meta", "POST", {"user": "alice", "quota_reset_day": 29}, cookie=ck)[0], 422)
        st, dm, _ = self.call("/api/users/meta", "POST", {"user": "alice", "quota_reset_day": 15}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertEqual(dm["users"]["alice"]["quota_reset_day"], 15)

        # 5. GET /api/system
        st, sys_d, _ = self.call("/api/system", cookie=ck)
        self.assertEqual(st, 200)
        for k in ("cpu_cores", "load_1", "ram_total_mb", "ram_used_mb", "ram_pct", "uptime_sec", "caddy", "tls_timer"):
            self.assertIn(k, sys_d)

    def test_19_port_hopping_status_api(self):
        from unittest.mock import patch

        self.assertEqual(self.call("/api/port-hopping/status", auth=False)[0], 401)
        ck = self.cookie or self.login()
        cfg = {
            "listen": ":8443",
            "tls": {"cert": "/c", "key": "/k"},
            "auth": {"type": "password", "password": "pw"},
        }
        self.assertEqual(self.call("/api/config", "PUT", {"config": cfg}, cookie=ck)[0], 200)
        self.assertEqual(self.call("/api/panel", "POST", {"port_hopping": "20000-30000"}, cookie=ck)[0], 200)
        st, d, _ = self.call("/api/port-hopping/status", cookie=ck)
        self.assertEqual(st, 200)
        self.assertEqual(d["configured_range"], "20000-30000")
        self.assertEqual(d["target_port"], 8443)
        self.assertEqual(d["apply_cmd"], "sudo ./tools/port-hopping.sh apply 20000-30000 8443")
        self.assertEqual(d["clear_cmd"], "sudo ./tools/port-hopping.sh clear")

        with tempfile.TemporaryDirectory() as td:
            p = hy_server.Panel(Path(td))
            p.data["config_path"] = str(self.cfg)
            p.data["port_hopping"] = "20000-30000"
            with patch.object(hy_server, "run", return_value=(0, "table inet hy2_port_hop { chain prerouting { type nat hook prerouting priority dstnat; udp dport 20000-30000 redirect to :8443 } }")):
                r_nft = hy_server.port_hopping_status(p)
                self.assertTrue(r_nft["active"])
                self.assertEqual(r_nft["backend"], "nftables")
            with patch.object(hy_server, "run", side_effect=[(1, ""), (0, "-A HY2_PORT_HOP -p udp -m udp --dport 20000:30000 -j REDIRECT --to-ports 8443"), (0, "")]):
                r_ipt = hy_server.port_hopping_status(p)
                self.assertTrue(r_ipt["active"])
                self.assertEqual(r_ipt["backend"], "iptables")
            with patch.object(hy_server, "run", return_value=(127, "not found")):
                r_none = hy_server.port_hopping_status(p)
                self.assertFalse(r_none["active"])
                self.assertEqual(r_none["backend"], "none")

    def test_20_totp_2fa_and_audit_log(self):
        import time as _time
        from datetime import datetime, timezone
        from unittest.mock import patch
        import yaml

        # RFC 6238 official test vector (SHA1, 6 digits): secret "12345678901234567890" at t=59
        self.assertEqual(hy_server._totp_code("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 59 // 30), "287082")
        self.assertTrue(hy_server._verify_totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", "287082", now_ts=59))
        self.assertFalse(hy_server._verify_totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", "000000", now_ts=59))

        # Изолированный экземпляр сервера (без rate-limit из test_07)
        port = free_port()
        with tempfile.TemporaryDirectory() as td_srv:
            base = f"http://127.0.0.1:{port}"
            proc = subprocess.Popen(
                [
                    sys.executable, str(ROOT / "server.py"),
                    "--listen", f"127.0.0.1:{port}",
                    "--data", td_srv + "/data",
                    "--config", td_srv + "/hy.yaml",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            try:
                pw = None
                for line in proc.stdout:
                    if "Пароль администратора" in line:
                        pw = line.split(":", 1)[1].strip()
                    if line.startswith("Hy2 Panel:"):
                        break
                self.assertTrue(pw)

                def call2(path, method="GET", body=None, cookie=None, ctype="application/json"):
                    headers = {}
                    data = None
                    if body is not None:
                        data = json.dumps(body).encode("utf-8")
                        headers["Content-Type"] = ctype
                    elif method != "GET":
                        data = b"{}"
                        headers["Content-Type"] = ctype
                    if cookie:
                        headers["Cookie"] = cookie
                    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
                    try:
                        with self.opener.open(req, timeout=10) as resp:
                            return resp.status, json.loads(resp.read().decode("utf-8") or "{}"), resp.headers
                    except urllib.error.HTTPError as e:
                        return e.code, json.loads(e.read().decode("utf-8") or "{}"), e.headers

                # Авторизация и Content-Type на всех новых эндпоинтах
                for ep in ("/api/2fa", "/api/audit"):
                    self.assertEqual(call2(ep)[0], 401, ep)
                for ep in ("/api/2fa/setup", "/api/2fa/enable", "/api/2fa/disable"):
                    self.assertEqual(call2(ep, "POST", {})[0], 401, ep)
                    self.assertEqual(call2(ep, "POST", {}, ctype="text/plain")[0], 415, ep)

                st_l, _, hdrs_l = call2("/api/login", "POST", {"password": pw})
                self.assertEqual(st_l, 200)
                ck = hdrs_l.get("Set-Cookie", "").split(";", 1)[0]
                self.assertEqual(call2("/api/2fa", cookie=ck)[1], {"enabled": False})
                self.assertEqual(call2("/api/audit?limit=bad", cookie=ck)[0], 400)

                # Настройка 2FA (до подтверждения не включена)
                st, su, _ = call2("/api/2fa/setup", "POST", {}, cookie=ck)
                self.assertEqual(st, 200)
                totp_sec = su["secret"]
                self.assertTrue(len(totp_sec) >= 26)
                self.assertTrue(su["uri"].startswith("otpauth://totp/"))
                self.assertTrue(su["qr_svg"].startswith("<svg") and su["qr_svg"].endswith("</svg>"))
                self.assertFalse(call2("/api/2fa", cookie=ck)[1]["enabled"])

                # Ошибка с неверным кодом
                self.assertEqual(call2("/api/2fa/enable", "POST", {"code": "000000"}, cookie=ck)[0], 422)

                # Включение с корректным кодом
                valid_code = hy_server._totp_code(totp_sec, int(_time.time() // 30))
                st, en, _ = call2("/api/2fa/enable", "POST", {"code": valid_code}, cookie=ck)
                self.assertEqual(st, 200)
                self.assertTrue(en["enabled"])

                # Секрет 2FA не раскрывается через API
                self.assertEqual(call2("/api/2fa", cookie=ck)[1], {"enabled": True})
                cfg_d = call2("/api/config", cookie=ck)[1]
                self.assertNotIn("totp_secret", cfg_d["panel"])
                self.assertNotIn(totp_sec, json.dumps(cfg_d))

                # Сценарий входа при включённой 2FA
                st_np, d_np, _ = call2("/api/login", "POST", {"password": pw})
                self.assertEqual(st_np, 401)
                self.assertTrue(d_np.get("totp_required"))

                st_bt, d_bt, _ = call2("/api/login", "POST", {"password": pw, "totp": "000000"})
                self.assertEqual(st_bt, 403)
                self.assertTrue(d_bt.get("totp_required"))

                st_ok, d_ok, hdrs_ok = call2("/api/login", "POST", {"password": pw, "totp": valid_code})
                self.assertEqual(st_ok, 200)
                self.assertTrue(d_ok.get("ok"))
                self.assertIn("hy2s=", hdrs_ok.get("Set-Cookie", ""))

                # Отключение 2FA требует верного пароля И кода
                self.assertEqual(call2("/api/2fa/disable", "POST", {"password": "wrong", "code": valid_code}, cookie=ck)[0], 403)
                self.assertEqual(call2("/api/2fa/disable", "POST", {"password": pw, "code": "000000"}, cookie=ck)[0], 403)
                st_dis, dis_d, _ = call2("/api/2fa/disable", "POST", {"password": pw, "code": valid_code}, cookie=ck)
                self.assertEqual(st_dis, 200)
                self.assertFalse(dis_d["enabled"])
                self.assertEqual(call2("/api/2fa", cookie=ck)[1], {"enabled": False})

                # Журнал аудита не содержит секретов
                st_a, aud, _ = call2("/api/audit?limit=50", cookie=ck)
                self.assertEqual(st_a, 200)
                actions = {row["action"] for row in aud["items"]}
                for exp in ("login_ok", "login_fail", "2fa_enable", "2fa_disable"):
                    self.assertIn(exp, actions)
                aud_dump = json.dumps(aud, ensure_ascii=False)
                self.assertNotIn(pw, aud_dump)
                self.assertNotIn(totp_sec, aud_dump)

                # Новые флаги Telegram alerts
                al = call2("/api/alerts", cookie=ck)[1]
                self.assertTrue(al["notify_login_lock"])
                self.assertTrue(al["notify_quota"])
                st_al, al_u, _ = call2("/api/alerts", "POST", {"notify_login_lock": False, "notify_quota": True}, cookie=ck)
                self.assertEqual(st_al, 200)
                self.assertFalse(al_u["alerts"]["notify_login_lock"])
                self.assertTrue(al_u["alerts"]["notify_quota"])
            finally:
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(5)
                if proc.stdout:
                    proc.stdout.close()

        # Аудит автоотключения по квоте/сроку
        with tempfile.TemporaryDirectory() as td_dir:
            p_obj = hy_server.Panel(Path(td_dir))
            cfg_path = Path(td_dir) / "cfg.yaml"
            p_obj.data["config_path"] = str(cfg_path)
            cfg_path.write_text(
                yaml.safe_dump({
                    "listen": ":443",
                    "tls": {"cert": "/c", "key": "/k"},
                    "auth": {"type": "userpass", "userpass": {"alice": "a-pw", "expuser": "e-pw"}},
                }),
                encoding="utf-8",
            )
            hy_server.update_user_meta(p_obj, "expuser", {"expires_at": "2020-01-01"})
            with patch.object(hy_server, "stats_call", return_value={}):
                res = hy_server.enforce_user_limits(
                    p_obj, now_utc=datetime(2026, 12, 27, tzinfo=timezone.utc), restart=False
                )
            self.assertEqual(res["disabled"], ["expuser"])
            items = hy_server.get_audit_log(p_obj, 10)
            self.assertTrue(any(i["action"] == "quota_disable" and "expuser" in i["detail"] for i in items))

    def test_21_empty_userpass_delete_and_stop(self):
        from datetime import datetime, timezone
        from unittest.mock import patch
        import yaml

        empty_cfg = {
            "listen": ":443",
            "tls": {"cert": "/c", "key": "/k"},
            "auth": {"type": "userpass", "userpass": {}},
        }
        dumped = hy_server.dump_yaml(empty_cfg)
        self.assertEqual(yaml.safe_load(dumped)["auth"]["userpass"], {})
        ok, msg = hy_server.validate(dumped)
        self.assertTrue(ok, msg)

        ck = self.cookie or self.login()
        st, d, _ = self.call("/api/config", "PUT", {"config": empty_cfg, "restart": False}, cookie=ck)
        self.assertEqual(st, 200)
        self.assertEqual(yaml.safe_load(d["raw"])["auth"]["userpass"], {})
        for act in ("start", "restart"):
            st_s, ds, _ = self.call("/api/service", "POST", {"action": act}, cookie=ck)
            self.assertEqual(st_s, 422, act)
            self.assertIn("без активных пользователей", ds["error"])

        # Проверяем в in-process HTTP-сервере, что _apply_config вызывает stop при пустом userpass и restart при возврате
        with tempfile.TemporaryDirectory() as td_dir:
            p_obj = hy_server.Panel(Path(td_dir))
            cfg_path = Path(td_dir) / "hy.yaml"
            p_obj.data["config_path"] = str(cfg_path)
            p_obj.data["service"] = "hysteria-server.service"
            tok = p_obj.make_token()

            class LocalHandler(hy_server.Handler):
                panel = p_obj

            srv = hy_server.PanelHTTPServer(("127.0.0.1", 0), LocalHandler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            calls = []

            def fake_run(cmd, timeout=20):
                if cmd[:2] == ["systemctl", "is-active"]:
                    active = fake_status(p_obj)["active"]
                    return (0 if active == "active" else 3), active
                calls.append(cmd)
                return 0, ""

            def fake_status(_panel):
                active = "inactive" if any(c[:2] == ["systemctl", "stop"] for c in calls[-1:]) else "active"
                return {"service": "hysteria-server.service", "active": active, "enabled": "enabled"}

            def req(path, method, payload):
                r = urllib.request.Request(
                    f"http://127.0.0.1:{srv.server_port}{path}",
                    data=json.dumps(payload).encode(),
                    headers={"Content-Type": "application/json", "Cookie": f"hy2s={tok}"},
                    method=method,
                )
                try:
                    resp = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r, timeout=10)
                except urllib.error.HTTPError as e:
                    resp = e
                return resp.status, json.loads(resp.read() or b"{}")

            try:
                with patch.object(hy_server, "run", side_effect=fake_run), \
                     patch.object(hy_server, "service_status", side_effect=fake_status), \
                     patch.object(hy_server, "caddy_managed_active", return_value=False):
                    st_e, resp_e = req("/api/config", "PUT", {"config": empty_cfg, "restart": True})
                    self.assertEqual(st_e, 200)
                    self.assertTrue(resp_e["restart"].get("stopped_empty"))
                    self.assertEqual(resp_e["restart"]["active"], "inactive")
                    self.assertTrue(any(c[:2] == ["systemctl", "stop"] for c in calls))
                    self.assertFalse(any(c[:2] == ["systemctl", "restart"] for c in calls))

                    calls.clear()
                    non_empty = {
                        "listen": ":443",
                        "tls": {"cert": "/c", "key": "/k"},
                        "auth": {"type": "userpass", "userpass": {"alice": "a-pw"}},
                    }
                    st_r, resp_r = req("/api/config", "PUT", {"config": non_empty, "restart": True})
                    self.assertEqual(st_r, 200)
                    self.assertEqual(resp_r["restart"]["active"], "active")
                    self.assertTrue(any(c[:2] == ["systemctl", "restart"] for c in calls))

                # enforce_user_limits при отключении единственного пользователя тоже вызывает stop
                calls.clear()
                hy_server.update_user_meta(p_obj, "alice", {"expires_at": "2020-01-01"})
                with patch.object(hy_server, "run", side_effect=fake_run), \
                     patch.object(hy_server, "service_status", side_effect=fake_status), \
                     patch.object(hy_server, "stats_call", return_value={}):
                    res_lim = hy_server.enforce_user_limits(
                        p_obj, now_utc=datetime(2026, 12, 27, tzinfo=timezone.utc), restart=True
                    )
                self.assertEqual(res_lim["disabled"], ["alice"])
                self.assertTrue(any(c[:2] == ["systemctl", "stop"] for c in calls))
                self.assertFalse(any(c[:2] == ["systemctl", "restart"] for c in calls))
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
