"""Smoke-тест API панели: запускает сервер во временной папке и проверяет основное.
Запуск: python3 -m unittest discover -s tests -v   (нужен PyYAML)
"""
import json, os, socket, subprocess, sys, tempfile, time, unittest, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.port = free_port()
        cls.base = f"http://127.0.0.1:{cls.port}"
        cfg = Path(cls.tmp.name) / "hy.yaml"
        cls.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py"), "--listen", f"127.0.0.1:{cls.port}",
             "--data", cls.tmp.name + "/data", "--config", str(cfg)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        cls.password = None
        for line in cls.proc.stdout:
            if "Пароль администратора" in line:
                cls.password = line.split(":", 1)[1].strip()
            if line.startswith("Hy2 Panel:"):
                break
        cls.cookie = None
        cls.cfg = cfg

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate(); cls.proc.wait(5); cls.tmp.cleanup()

    def call(self, path, method="GET", body=None, auth=True, ctype="application/json"):
        req = urllib.request.Request(self.base + path, method=method)
        if body is not None or method != "GET":
            req.data = json.dumps(body or {}).encode()
            req.add_header("Content-Type", ctype)
        if auth and self.cookie:
            req.add_header("Cookie", self.cookie)
        try:
            r = urllib.request.urlopen(req)
        except urllib.error.HTTPError as e:
            r = e
        data = json.loads(r.read() or b"{}")
        return r.status, data, r.headers

    def login(self):
        st, _, h = self.call("/api/login", "POST", {"password": self.password}, auth=False)
        self.assertEqual(st, 200)
        type(self).cookie = h["Set-Cookie"].split(";")[0]

    def test_flow(self):
        self.assertEqual(self.call("/api/config", auth=False)[0], 401)
        self.assertEqual(self.call("/api/login", "POST", {"password": "bad"}, auth=False)[0], 403)
        self.login()
        st, d, _ = self.call("/api/session")
        self.assertTrue(d["authed"]); self.assertTrue(d["version"])
        # CSRF: не JSON — отказ
        self.assertEqual(self.call("/api/config", "PUT", {}, ctype="text/plain")[0], 415)
        # невалидный конфиг
        bad = {"config": {"listen": ":443", "tls": {"cert": "a", "key": "b"}, "auth": {"type": "userpass", "userpass": {}}}}
        self.assertEqual(self.call("/api/config", "PUT", bad)[0], 422)
        # валидный конфиг + ссылка пользователя
        good = {"config": {"listen": ":443", "tls": {"cert": "/c", "key": "/k"},
                           "obfs": {"type": "salamander", "salamander": {"password": "p w"}},
                           "auth": {"type": "userpass", "userpass": {"alice": "s3cr:et"}}}}
        st, d, _ = self.call("/api/config", "PUT", good)
        self.assertEqual(st, 200)
        self.assertIn("alice: s3cr:et", self.cfg.read_text())
        self.call("/api/panel", "POST", {"public_host": "vpn.example.com", "sni": "bing.com"})
        uri = self.call("/api/uri?user=alice")[1]["uri"]
        self.assertTrue(uri.startswith("hysteria2://alice:s3cr%3Aet@vpn.example.com:443/"))
        self.assertIn("obfs-password=p%20w", uri)
        # резервная копия создаётся при повторном сохранении
        self.call("/api/config", "PUT", good)
        self.assertTrue(self.call("/api/backups")[1]["backups"])
        # смена пароля
        self.assertEqual(self.call("/api/password", "POST", {"old": self.password, "new": "short"})[0], 422)


if __name__ == "__main__":
    unittest.main()
