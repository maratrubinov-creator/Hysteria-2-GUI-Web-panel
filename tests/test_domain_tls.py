import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

import yaml
import server
import sync_tls

DOMAIN = "panel.example.org"


class DomainTLS(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.data = self.base / "data"
        self.cfg = self.base / "config.yaml"

    def test_existing_users_and_reset(self):
        p = server.Panel(self.data)
        p.data.update(config_path=str(self.cfg), pin_sha256="ab"*32, insecure=True)
        p.save()
        old = {"tls": {"cert": str(self.base / "server.crt"), "key": str(self.base / "server.key")},
               "listen": ":8443", "auth": {"type": "userpass", "userpass": {"alice": "p@ss", "bob": "123"}},
               "trafficStats": {"listen": "127.0.0.1:9999", "secret": "example"}, "sniff": {"enable": False}}
        self.cfg.write_text(yaml.safe_dump(old), encoding="utf-8")
        sync_tls.migrate(self.data, self.base, DOMAIN)
        updated = server.Panel(self.data)
        self.assertEqual(p.data["password_hash"], updated.data["password_hash"])
        cfg = yaml.safe_load(self.cfg.read_text("utf-8"))
        self.assertEqual({**old, "tls": cfg["tls"]}, cfg)
        self.assertEqual(yaml.safe_load(next((self.data / "backups").glob("*.yaml")).read_text("utf-8")), old)
        uri = urlsplit(server.build_uri(updated, "alice"))
        self.assertEqual((uri.hostname, uri.port), (DOMAIN, 8443))
        self.assertEqual(parse_qs(uri.query), {"sni": [DOMAIN]})
        reset = server.build_default_hy_config(updated)
        self.assertEqual(reset["tls"], cfg["tls"])
        server.sync_panel_cert_pin(updated, reset["tls"]["cert"])
        self.assertFalse(updated.data["pin_sha256"])
        self.assertFalse(updated.data["insecure"])
        with self.assertRaises(ValueError):
            server.gen_selfsigned(updated, DOMAIN)
        with self.assertRaises(ValueError):
            sync_tls.migrate(self.data, self.base, DOMAIN)

    def test_installer_yaml(self):
        script = (Path(__file__).resolve().parents[1] / "install.sh").read_text("utf-8")
        code = script.split('>"$tmp/config.yaml" <<\'PY\'\n')[1].split("\nPY\n")[0]
        for mode in ("0", "1"):
            raw = subprocess.check_output([sys.executable, "-c", code, "/etc/hysteria", "443", DOMAIN, "9999", mode])
            cfg = yaml.safe_load(raw)
            self.assertTrue(server.validate(raw.decode())[0])
            self.assertEqual(cfg["listen"], ":443")
            self.assertEqual("caddy-tls/current" in cfg["tls"]["cert"], mode == "1")

    def test_domain_and_key_verification(self):
        conf = self.base / "test.cnf"
        conf.write_text("[req]\ndistinguished_name=dn\n[dn]\n", encoding="ascii")
        cert, key = self.base / "chain.crt", self.base / "server.key"
        for path in (self.base / "other.key", key):
            subprocess.run(["openssl", "req", "-config", str(conf), "-x509", "-nodes", "-newkey", "rsa:2048",
                            "-keyout", str(path), "-out", str(cert), "-subj", "/CN="+DOMAIN,
                            "-addext", "subjectAltName=DNS:"+DOMAIN, "-days", "1"],
                           check=True, stderr=subprocess.PIPE)
        with self.assertRaises(subprocess.CalledProcessError):
            sync_tls.verify(cert, key, DOMAIN)
        with patch.dict(os.environ, SSL_CERT_FILE=str(cert)):
            sync_tls.verify(cert, key, DOMAIN)
            with self.assertRaises(subprocess.CalledProcessError):
                sync_tls.verify(cert, key, "wrong.example.org")
            with self.assertRaises(ssl.SSLError):
                sync_tls.verify(cert, self.base / "other.key", DOMAIN)

    @unittest.skipUnless(os.name == "posix", "Linux symlink and ownership")
    def test_rotation(self):
        root = self.base / "tls"
        with patch("sync_tls.verify"), patch("sync_tls.os.chown"), patch("sync_tls.os.geteuid", return_value=os.getuid()):
            for version in (b"one", b"one", b"two", b"three"):
                sync_tls.publish(root, os.getgid(), DOMAIN, version, b"key")
                self.assertEqual((root / "current/chain.crt").read_bytes(), version)
                self.assertEqual((root / "current/server.key").stat().st_mode & 0o777, 0o640)
            with patch("sync_tls.verify", side_effect=ssl.SSLError), self.assertRaises(ssl.SSLError):
                sync_tls.publish(root, os.getgid(), DOMAIN, b"bad", b"secret")
            self.assertEqual((root / "current/chain.crt").read_bytes(), b"three")
