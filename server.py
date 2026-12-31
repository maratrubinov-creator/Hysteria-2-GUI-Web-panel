#!/usr/bin/env python3
"""Hy2 Panel — лёгкая веб-панель для Hysteria 2 (сервер).

Зависимости: python3 >= 3.8, PyYAML.
Запуск:  python3 server.py [--listen 127.0.0.1:8787] [--data /etc/hy2-panel]
"""
import argparse
import base64
import copy
import hashlib
import hmac
import http.client
import io
import ipaddress
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import grp
    import pwd
except ImportError:  # Windows
    grp = None
    pwd = None

import yaml

HERE = Path(__file__).resolve().parent
VERSION = "1.8.0"
SESSION_TTL = 12 * 3600
MAX_BODY = 2_000_000
LOCK_FAIL_TTL = 900
LOCK_FAIL_MAX_IPS = 256
UPDATE_REPO = "maratrubinov-creator/Hysteria-2-GUI-Web-panel"
UPDATE_CACHE_TTL = 300
MAX_TARBALL = 10_000_000

UNIT_RE = re.compile(r"^[A-Za-z0-9_.@-]+$")
CN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
HOST_RE = re.compile(r"^[A-Za-z0-9.\[\]:-]+$")
PIN_RE = re.compile(r"^[0-9A-Fa-f:]{16,128}$")
BACKUP_RE = re.compile(r"^config-\d{8}-\d{6}(?:-\d+)?\.yaml$")
PREFIX_RE = re.compile(r"^/[A-Za-z0-9_-]{1,128}$")
TAG_RE = re.compile(r"^v[0-9]+(?:\.[0-9]+)+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SUB_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
CHAT_ID_RE = re.compile(r"^(?:-?\d{1,20}|@[A-Za-z0-9_]{5,64})$")
BOT_TOKEN_RE = re.compile(r"^\d{6,16}:[A-Za-z0-9_-]{20,64}$")

DEFAULT_PANEL = {
    "config_path": "/etc/hysteria/config.yaml",
    "service": "hysteria-server.service",
    "binary": "hysteria",
    "public_host": "",
    "port_hopping": "",
    "password_hash": "",
    "secret": "",
    "users_meta": {},
    "totp_secret": "",
    "alerts": {
        "enabled": False,
        "bot_token": "",
        "chat_id": "",
        "tls_warn_days": 14,
        "notify_login_lock": True,
        "notify_quota": True,
    },
}

DEFAULT_HY_CONFIG = {
    "listen": ":443",
    "tls": {"cert": "/etc/hysteria/server.crt", "key": "/etc/hysteria/server.key"},
    "auth": {"type": "userpass", "userpass": {}},
    "masquerade": {"type": "proxy", "proxy": {"url": "https://www.bing.com", "rewriteHost": True}},
}


class _TooLargeError(Exception):
    pass


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirects disabled", headers, fp)


def _valid_unit(svc: str) -> bool:
    return bool(svc) and not svc.startswith("-") and bool(UNIT_RE.match(svc))


def _valid_cn_or_ip(value: str) -> bool:
    if not value:
        return False
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return bool(CN_RE.match(value))


def _valid_public_host(value: str) -> bool:
    if not value or not HOST_RE.match(value):
        return False
    stripped = value.strip("[]")
    try:
        ipaddress.ip_address(stripped)
        return True
    except ValueError:
        return bool(CN_RE.match(value))


def _valid_port_hopping(value: str) -> bool:
    if not isinstance(value, str):
        return False
    s = value.strip()
    if not s:
        return True
    parts = s.split(",")
    if len(parts) > 16:
        return False
    for part in parts:
        p = part.strip()
        if not p:
            return False
        if "-" in p:
            m = re.match(r"^(\d{1,5})-(\d{1,5})$", p)
            if not m:
                return False
            a, b = int(m.group(1)), int(m.group(2))
            if not (1 <= a < b <= 65535):
                return False
        else:
            if not re.match(r"^\d{1,5}$", p):
                return False
            if not (1 <= int(p) <= 65535):
                return False
    return True


def _sync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _atomic_write(path: Path, content: str, mode: int, group: str = None, durable=False):
    """Атомарная запись файла с созданием в режиме 0600 (без окна TOCTOU)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            if durable:
                f.flush()
                os.fsync(f.fileno())
        try:
            os.chmod(tmp_name, mode)
        except OSError:
            pass
        if group:
            share_with_hysteria(tmp_name, group=group)
        os.replace(tmp_name, path)
        if durable:
            _sync_dir(path.parent)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# ───────────────────────── хранилище настроек панели ─────────────────────────
class Panel:
    def __init__(self, data_dir: Path):
        self.dir = data_dir
        self.file = data_dir / "panel.json"
        self.journal = data_dir / "config-transaction.json"
        self._lock = threading.RLock()
        self._config_lock = threading.RLock()
        self._config_cache = None
        self.stats = StatsPoller()
        self._test_lock = threading.Lock()
        self.lock_fail = {}  # ip -> (count, until, last_seen)
        self.revoked = {}  # nonce -> exp
        self.secure_cookie = False
        self.trust_proxy = False
        self._update_cache = (0.0, None)
        self._alert_sent = {}
        self._pending_totp = ""
        self.panel_service = "hy2-panel.service"
        self.data = copy.deepcopy(DEFAULT_PANEL)
        self.first_password = None
        self.load()

    def load(self):
        with self._lock:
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
            if not isinstance(self.data.get("users_meta"), dict):
                self.data["users_meta"] = {}
                changed = True
            if not isinstance(self.data.get("alerts"), dict):
                self.data["alerts"] = {
                    "enabled": False,
                    "bot_token": "",
                    "chat_id": "",
                    "tls_warn_days": 14,
                    "notify_login_lock": True,
                    "notify_quota": True,
                }
                changed = True
            if changed:
                self.save()

    def save(self):
        with self._lock:
            _atomic_write(self.file, json.dumps(self.data, separators=(",", ":"), ensure_ascii=False),
                          0o600, durable=self.journal.exists())

    def _prune_revoked(self, now: float):
        expired = [k for k, exp in self.revoked.items() if exp <= now]
        for k in expired:
            self.revoked.pop(k, None)

    def _parse_token(self, token: str):
        exp_s, nonce, sig = token.split(".")
        good = hmac.new(self.data["secret"].encode(), f"{exp_s}.{nonce}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good):
            return None
        return int(exp_s), nonce

    # --- сессии: HMAC-подписанный токен "exp.nonce.sig"
    def make_token(self):
        with self._lock:
            exp = str(int(time.time()) + SESSION_TTL)
            body = exp + "." + secrets.token_hex(8)
            sig = hmac.new(self.data["secret"].encode(), body.encode(), hashlib.sha256).hexdigest()
            return body + "." + sig

    def check_token(self, token):
        try:
            with self._lock:
                parsed = self._parse_token(token)
                if not parsed:
                    return False
                exp, nonce = parsed
                now = time.time()
                self._prune_revoked(now)
                return exp > now and nonce not in self.revoked
        except Exception:
            return False

    def revoke_token(self, token):
        try:
            with self._lock:
                parsed = self._parse_token(token)
                if not parsed:
                    return
                exp, nonce = parsed
                now = time.time()
                self._prune_revoked(now)
                if exp > now:
                    self.revoked[nonce] = exp
        except Exception:
            pass

    def prune_lock_fail(self, now: float):
        stale = [ip for ip, (_, until, last) in self.lock_fail.items() if now - last > LOCK_FAIL_TTL and until <= now]
        for ip in stale:
            self.lock_fail.pop(ip, None)
        if len(self.lock_fail) > LOCK_FAIL_MAX_IPS:
            ordered = sorted(self.lock_fail.items(), key=lambda kv: kv[1][2])
            for ip, _ in ordered[: len(self.lock_fail) - LOCK_FAIL_MAX_IPS]:
                self.lock_fail.pop(ip, None)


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


def _config_snapshot(panel: Panel):
    """Read-only view. Keep cached YAML private to the configuration and statistics readers."""
    path = Path(panel.data["config_path"])
    if not path.exists():
        return DEFAULT_HY_CONFIG, yaml.safe_dump(DEFAULT_HY_CONFIG, sort_keys=False, allow_unicode=True), False
    raw = path.read_text("utf-8")
    cached = panel._config_cache
    if cached is None or cached[0] != raw:
        cached = (raw, yaml.safe_load(raw) or {})
        panel._config_cache = cached
    return cached[1], raw, True


def read_hy_config(panel: Panel):
    cfg, raw, exists = _config_snapshot(panel)
    return copy.deepcopy(cfg), raw, exists


def config_revision(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def active_names(cfg):
    auth = cfg.get("auth") or {}
    return set(auth.get("userpass") or {}) if auth.get("type") == "userpass" else set()


def _invocation(panel):
    svc = panel.data["service"]
    if not _valid_unit(svc):
        return None
    code, value = run(["systemctl", "show", "-p", "InvocationID", "--value", "--", svc], 3)
    if not code and re.fullmatch(r"[a-fA-F0-9]{32}", value) and value != "0" * 32:
        return value.lower()
    return None


def _track_invocation(panel, invocation):
    if not invocation or panel.data.get("_invocation") == invocation:
        return
    with panel._lock:
        if panel.data.get("_invocation"):
            _new_traffic_epoch(panel)
        panel.data["_invocation"] = invocation
        panel.save()


def _new_traffic_epoch(panel):
    # A new Hysteria process has independent counters even if its first sample is larger.
    panel.data.pop("_invocation", None)
    panel.data["traffic_epoch"] = secrets.token_hex(12)
    for entry in panel.data["users_meta"].values():
        if isinstance(entry, dict):
            entry.pop("last_live_bytes", None)
            entry.pop("baseline_pending", None)


def _pending_config(panel, raw):
    pending = panel.data.get("_pending_config")
    if (pending and raw is not None and pending["revision"] == config_revision(raw)
            and pending["path"] == panel.data["config_path"] and pending["service"] == panel.data["service"]):
        return pending


def _was_active(panel):
    _, state = run(["systemctl", "is-active", "--", panel.data["service"]], 4)
    if state not in ("active", "inactive", "failed"):
        raise OSError("Не удалось определить исходное состояние Hysteria")
    return state == "active"


def recover_config(panel):
    """Run before serving requests. Never overwrite an unrelated file or external edit."""
    if not panel.journal.exists():
        return
    tx = json.loads(panel.journal.read_text("utf-8"))
    if panel.data.get("_config_commit") != tx["id"]:
        path = Path(panel.data["config_path"])
        svc = panel.data["service"]
        if str(path) != tx["path"] or svc != tx["service"] or not _valid_unit(svc):
            raise RuntimeError("Путь или служба изменены. Проверьте незавершённую запись конфигурации")
        current = path.read_text("utf-8") if path.exists() else None
        old = tx["previous"]
        if current != old:
            if current is None or config_revision(current) not in tx["revisions"]:
                raise RuntimeError("Внешнее изменение YAML. Автоматическая перезапись отменена")
            if old is None:
                path.unlink()
                _sync_dir(path.parent)
            else:
                _atomic_write(path, old, 0o640, group=service_group(panel), durable=True)
        if tx["restart"]:
            start = tx["active"] and old is not None and not _is_empty_userpass_raw(old)
            action = "restart" if start else "stop"
            command = ["systemctl", action, "--", svc]
            code, _ = run(command, 30)
            if code and start and run(["systemctl", "show", "-p", "Result", "--value", "--", svc], 4)[1] == "start-limit-hit":
                # Respect systemd's start limit. Keep the journal if the single retry fails.
                print("config recovery: start-limit-hit", file=sys.stderr, flush=True)
                time.sleep(11)
                code, _ = run(command, 30)
            if not code and start:
                time.sleep(1.2)
            if code or _was_active(panel) != start:
                raise RuntimeError("Не удалось восстановить состояние Hysteria")
            _new_traffic_epoch(panel)
            panel.save()
        append_audit(panel, "config_recovered")
    panel.journal.unlink()
    _sync_dir(panel.dir)


def apply_service_config(panel, raw, restart, commit=None):
    """Caller holds _config_lock. Keep the pre-draft state until a confirmed transition."""
    path = Path(panel.data["config_path"])
    svc = panel.data["service"]
    if restart and not _valid_unit(svc):
        return {"error": "Некорректное имя службы"}
    previous = path.read_text("utf-8") if path.exists() else None
    pending = _pending_config(panel, previous)
    if panel.journal.exists():
        return {"error": "Осталась незавершённая запись. Перезапустите панель для восстановления"}
    tx = {"id": secrets.token_hex(16), "service": svc, "path": str(path), "previous": previous,
          "restart": restart, "revisions": [config_revision(raw)]}
    if pending and restart:
        tx["revisions"].append(config_revision(pending["raw"]))
    try:
        tx["active"] = restart and _was_active(panel)
        _atomic_write(panel.journal, json.dumps(tx), 0o600, durable=True)
        write_hy_config(panel, raw)
    except OSError:
        if (path.read_text("utf-8") if path.exists() else None) == previous:
            panel.journal.unlink(missing_ok=True)
        return {"error": "Не удалось записать конфигурацию или резервную копию"}

    def transition(stop):
        code, out = run(["systemctl", "stop" if stop else "restart", "--", svc], 30)
        time.sleep(0.5 if stop else 1.2)
        status = service_status(panel)
        ok = code == 0 and status.get("active") == ("inactive" if stop else "active")
        return ok, {**status, "code": code, "out": out, "stopped_empty": stop and ok}

    ok, status = transition(_is_empty_userpass_raw(raw)) if restart else (True, None)
    if ok:
        with panel._lock:
            before = copy.deepcopy(panel.data)
            try:
                panel.data.pop("_pending_config", None)
                if restart:
                    _new_traffic_epoch(panel)
                elif previous is not None:
                    draft = pending or {"raw": previous, "path": str(path), "service": svc, "users": {}}
                    draft["revision"] = config_revision(raw)
                    changed = active_names(yaml.safe_load(previous) or {}) ^ active_names(yaml.safe_load(raw) or {})
                    for name in changed:
                        draft["users"].setdefault(name, copy.deepcopy(before["users_meta"].get(name)))
                    panel.data["_pending_config"] = draft
                if commit:
                    commit()
                panel.data["_config_commit"] = tx["id"]
                panel.save()
            except OSError:
                panel.data = before
            else:
                try:
                    panel.journal.unlink()
                except OSError:
                    print("config journal cleanup pending", file=sys.stderr)
                return {"restart": status} if restart else {}

    original = pending["raw"] if pending and restart else previous
    recovered = False
    try:
        if original is None:
            path.unlink(missing_ok=True)
            _sync_dir(path.parent)
        else:
            _atomic_write(path, original, 0o640, group=service_group(panel), durable=True)
            recovered = not restart or transition(not tx["active"] or _is_empty_userpass_raw(original))[0]
            if restart:
                with panel._lock:
                    if pending:
                        for name, old in pending["users"].items():
                            if old is None:
                                panel.data["users_meta"].pop(name, None)
                            else:
                                panel.data["users_meta"][name] = old
                        panel.data.pop("_pending_config", None)
                    if recovered:
                        _new_traffic_epoch(panel)
                    panel.data["_config_commit"] = tx["id"]
                    panel.save()
        panel.journal.unlink()
    except OSError:
        recovered = False
    message = "Ошибка применения. " + ("Прежняя конфигурация восстановлена." if recovered
                                      else "Проверьте конфигурацию и состояние службы.")
    return {"error": message, "rolled_back": recovered, "restart": status}



def _read_cert_info(cert_path: str) -> dict:
    """Читает SHA-256 отпечаток и опционально SNI (DNS SAN/CN) из PEM-сертификата."""
    if not _is_nonempty_str(cert_path):
        return {}
    path = Path(cert_path.strip())
    if not path.is_file():
        return {}
    code, out = run(["openssl", "x509", "-noout", "-fingerprint", "-sha256", "-in", str(path)], 10)
    if code != 0 or "=" not in out:
        return {}
    pin = out.split("=", 1)[-1].strip()
    if not PIN_RE.match(pin):
        return {}
    info = {"pin_sha256": pin}
    code2, out2 = run(["openssl", "x509", "-noout", "-ext", "subjectAltName", "-subject", "-in", str(path)], 10)
    if code2 == 0 and out2:
        m_san = re.search(r"DNS:([A-Za-z0-9.-]+)", out2)
        m_cn = re.search(r"CN\s*=\s*([A-Za-z0-9.-]+)", out2)
        cand = (m_san.group(1) if m_san else (m_cn.group(1) if m_cn else "")).strip()
        if cand and _valid_cn_or_ip(cand):
            info["sni"] = cand
    return info


def managed_cert(panel, cert):
    return Path(cert or "") == Path(panel.data["config_path"]).parent / "caddy-tls/current/chain.crt"


def sync_panel_cert_pin(panel: Panel, cert_path: str, *, save=True) -> dict:
    """Синхронизирует pin_sha256/insecure (и пустой sni) в panel.json с файлом сертификата."""
    if managed_cert(panel, cert_path):
        with panel._lock:
            panel.data.update(pin_sha256="", insecure=False)
            if save:
                panel.save()
        return {}
    info = _read_cert_info(cert_path)
    if info.get("pin_sha256"):
        with panel._lock:
            panel.data["pin_sha256"] = info["pin_sha256"]
            panel.data["insecure"] = False
            if not (panel.data.get("sni") or "").strip() and info.get("sni"):
                panel.data["sni"] = info["sni"]
            if save:
                panel.save()
    return info


def build_default_hy_config(panel: Panel, preset: str = "basic") -> dict:
    """Формирует базовый ('basic') или рекомендуемый ('recommended', защита v0.6+) конфиг Hysteria 2."""
    p_name = str(preset or "basic").strip().lower()
    if p_name not in ("basic", "recommended"):
        raise ValueError("Неизвестный пресет (допустимо: basic, recommended)")
    cur, _, _ = read_hy_config(panel)
    if not isinstance(cur, dict):
        cur = {}
    cfg_dir = Path(panel.data["config_path"]).parent
    tls = cur.get("tls") if isinstance(cur.get("tls"), dict) else {}
    cert = tls["cert"].strip() if _is_nonempty_str(tls.get("cert")) else str(cfg_dir / "server.crt")
    key = tls["key"].strip() if _is_nonempty_str(tls.get("key")) else str(cfg_dir / "server.key")

    auth = cur.get("auth") if isinstance(cur.get("auth"), dict) else {}
    up = auth.get("userpass") if auth.get("type") == "userpass" and isinstance(auth.get("userpass"), dict) else {}
    users = {u.strip(): pw for u, pw in up.items() if _is_nonempty_str(u) and isinstance(pw, str) and pw}
    if not users and auth.get("type") != "userpass":
        users = {"user1": secrets.token_urlsafe(15)}

    sni = (panel.data.get("sni") or "").strip() or "bing.com"
    try:
        ipaddress.ip_address(sni)
        masq_host = "www.bing.com"
    except ValueError:
        masq_host = sni if (sni.startswith("www.") or sni.count(".") >= 2) else f"www.{sni}"

    if managed_cert(panel, cert):
        masq_host = sni

    ts = cur.get("trafficStats") if isinstance(cur.get("trafficStats"), dict) else {}
    if _is_nonempty_str(ts.get("listen")):
        traffic_stats = {"listen": ts["listen"].strip()}
        if _is_nonempty_str(ts.get("secret")):
            traffic_stats["secret"] = ts["secret"]
    else:
        traffic_stats = {"listen": "127.0.0.1:9999", "secret": secrets.token_urlsafe(15)}

    tls_cfg = {"cert": cert, "key": key}
    out = {
        "listen": ":443",
        "tls": tls_cfg,
        "auth": {"type": "userpass", "userpass": users},
        "masquerade": {"type": "proxy", "proxy": {"url": f"https://{masq_host}", "rewriteHost": True}},
        "trafficStats": traffic_stats,
    }
    if p_name == "recommended":
        tls_cfg["sniGuard"] = "dns-san"
        out["sniff"] = {"enable": True, "timeout": "2s", "rewriteDomain": False}
        out["acl"] = {
            "inline": [
                "reject(127.0.0.0/8)",
                "reject(::1/128)",
                "reject(169.254.0.0/16)",
                "reject(fe80::/10)",
                "direct(all)",
            ]
        }
    return out


def clean(obj):
    """Убирает пустые значения из конфига, сохраняя 0 и False."""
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


def _is_empty_userpass_cfg(cfg) -> bool:
    if not isinstance(cfg, dict):
        return False
    auth = cfg.get("auth")
    if not isinstance(auth, dict) or auth.get("type") != "userpass":
        return False
    up = auth.get("userpass")
    return not isinstance(up, dict) or len(up) == 0


def _is_empty_userpass_raw(raw: str) -> bool:
    try:
        return _is_empty_userpass_cfg(yaml.safe_load(raw))
    except yaml.YAMLError:
        return False


def dump_yaml(cfg) -> str:
    cleaned = clean(cfg)
    if isinstance(cleaned, dict):
        auth = cleaned.get("auth")
        if isinstance(auth, dict) and auth.get("type") == "userpass" and "userpass" not in auth:
            auth["userpass"] = {}
    return yaml.safe_dump(cleaned, sort_keys=False, allow_unicode=True, default_flow_style=False)


def _is_nonempty_str(val) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _valid_ascii_header(val: str) -> bool:
    return isinstance(val, str) and all(0x21 <= ord(ch) <= 0x7E for ch in val)


def _listen_port(val: str):
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s or ":" not in s:
        return None
    port_s = s.rsplit(":", 1)[-1]
    if not port_s.isdigit():
        return None
    p = int(port_s)
    return p if 1 <= p <= 65535 else None


def caddy_managed_active() -> bool:
    """Проверяет, управляет ли Caddy портами TCP 80/443 на этом сервере."""
    cf = Path("/etc/caddy/Caddyfile")
    try:
        return cf.is_file() and "# Managed by hy2-panel" in cf.read_text("utf-8").splitlines()
    except OSError:
        return False


def validate(raw: str, caddy_active: bool = False):
    """Проверка: валидный YAML и структурная корректность параметров Hysteria 2."""
    try:
        obj = yaml.safe_load(raw)
    except yaml.YAMLError as e:
        return False, f"YAML: {e}"
    if not isinstance(obj, dict):
        return False, "Корень конфига должен быть словарём"
    if "listen" in obj:
        if not _is_nonempty_str(obj["listen"]) or _listen_port(obj["listen"]) is None:
            return False, "listen должен содержать порт 1–65535, например ':443'"
    if caddy_active and isinstance(obj.get("masquerade"), dict):
        masq = obj["masquerade"]
        for field_name in ("listenHTTP", "listenHTTPS"):
            val = masq.get(field_name)
            if _is_nonempty_str(val) and _listen_port(val) in (80, 443):
                return False, "Порты TCP 80 и 443 заняты Caddy — очистите masquerade.listenHTTP и masquerade.listenHTTPS"
    a = obj.get("auth")
    if not isinstance(a, dict) or not _is_nonempty_str(a.get("type")):
        return False, "Не задан auth.type"
    atype = a["type"]
    if atype not in ("password", "userpass", "http", "command"):
        return False, f"Неизвестный auth.type: {atype}"
    if atype == "password" and not _is_nonempty_str(a.get("password")):
        return False, "auth.type=password, но password пуст"
    if atype == "userpass":
        up = a.get("userpass")
        if up is not None and not isinstance(up, dict):
            return False, "auth.userpass должен быть словарём"
        for u, pw in (up or {}).items():
            if not isinstance(u, str) or not u.strip() or not isinstance(pw, str) or not pw:
                return False, "Все имена и пароли в auth.userpass должны быть непустыми строками"
    if atype == "http":
        http_cfg = a.get("http")
        if not isinstance(http_cfg, dict) or not _is_nonempty_str(http_cfg.get("url")):
            return False, "auth.type=http, но auth.http.url не задан"
    if atype == "command" and not _is_nonempty_str(a.get("command")):
        return False, "auth.type=command, но auth.command не задан"

    has_tls = "tls" in obj and obj["tls"] is not None
    has_acme = "acme" in obj and obj["acme"] is not None
    if not has_tls and not has_acme:
        return False, "Нужен либо tls (cert/key), либо acme"
    if has_tls and has_acme:
        return False, "Нельзя задавать одновременно tls и acme"
    if has_tls:
        tls = obj["tls"]
        if not isinstance(tls, dict) or not _is_nonempty_str(tls.get("cert")) or not _is_nonempty_str(tls.get("key")):
            return False, "В tls должны быть заданы непустые cert и key"
    if has_acme:
        acme = obj["acme"]
        domains = acme.get("domains") if isinstance(acme, dict) else None
        if not isinstance(domains, list) or not domains or not all(_is_nonempty_str(d) for d in domains):
            return False, "В acme должен быть непустой список domains"

    if obj.get("ignoreClientBandwidth") and obj.get("bandwidth"):
        return False, "Нельзя использовать ignoreClientBandwidth вместе с bandwidth"

    if "obfs" in obj and obj["obfs"] is not None:
        obfs = obj["obfs"]
        if not isinstance(obfs, dict):
            return False, "obfs должен быть словарём"
        if obfs:
            if obfs.get("type") != "salamander":
                return False, "obfs.type должен быть salamander"
            sal = obfs.get("salamander")
            if not isinstance(sal, dict) or not _is_nonempty_str(sal.get("password")):
                return False, "obfs.type=salamander, но password пуст"

    if "trafficStats" in obj and obj["trafficStats"] is not None:
        ts = obj["trafficStats"]
        if not isinstance(ts, dict):
            return False, "trafficStats должен быть словарём"
        sec = ts.get("secret")
        if sec is not None and sec != "":
            if not isinstance(sec, str) or not _valid_ascii_header(sec):
                return False, "trafficStats.secret должен содержать только ASCII-символы (латиница, цифры и знаки без пробелов)"

    if "outbounds" in obj and obj["outbounds"] is not None:
        obs = obj["outbounds"]
        if not isinstance(obs, list):
            return False, "outbounds должен быть списком"
        for item in obs:
            if not isinstance(item, dict) or not _is_nonempty_str(item.get("name")):
                return False, "Каждый outbound должен иметь непустое поле name"
            if item.get("type") not in ("direct", "socks5", "http"):
                return False, f"Неверный type у outbound '{item.get('name')}'"

    return True, "ok"


def service_group(panel: Panel) -> str:
    """Определяет группу службы Hysteria через systemd, с откатом к 'hysteria'."""
    svc = panel.data.get("service", "")
    if _valid_unit(svc):
        code, out = run(["systemctl", "show", "-p", "Group", "--value", "--", svc])
        if code == 0 and out.strip():
            return out.strip().splitlines()[0].strip()
        code, user = run(["systemctl", "show", "-p", "User", "--value", "--", svc])
        if code == 0 and user.strip() and pwd is not None and grp is not None:
            try:
                pw = pwd.getpwnam(user.strip().splitlines()[0].strip())
                return grp.getgrgid(pw.pw_gid).gr_name
            except (KeyError, OSError):
                pass
    return "hysteria"


def share_with_hysteria(path, group=None):
    """Служба hysteria-server работает от пользователя hysteria: даём ей группу на файл (если он есть)."""
    try:
        shutil.chown(str(path), group=group or "hysteria")
    except (LookupError, PermissionError, OSError, AttributeError):
        pass


def write_hy_config(panel: Panel, raw: str):
    with panel._lock:
        path = Path(panel.data["config_path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            bdir = panel.dir / "backups"
            bdir.mkdir(exist_ok=True)
            try:
                os.chmod(bdir, 0o700)
            except OSError:
                pass
            base = f"config-{time.strftime('%Y%m%d-%H%M%S')}"
            idx = 0
            backup_path = bdir / f"{base}-{idx:03d}.yaml"
            while backup_path.exists():
                idx += 1
                backup_path = bdir / f"{base}-{idx:03d}.yaml"
            _atomic_write(backup_path, path.read_text("utf-8"), 0o600)
            for old in sorted(bdir.glob("config-*.yaml"))[:-30]:
                old.unlink(missing_ok=True)
        _atomic_write(path, raw, 0o640, group=service_group(panel), durable=True)


_OPENSSL_MONTHS = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}
_OPENSSL_DATE_RE = re.compile(r"^([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{2}):(\d{2}):(\d{2})\s+(\d{4})(?:\s+GMT)?$")


def _parse_openssl_date(text: str):
    m = _OPENSSL_DATE_RE.match((text or "").strip())
    if not m:
        return None
    month = _OPENSSL_MONTHS.get(m.group(1))
    if not month:
        return None
    try:
        return datetime(
            int(m.group(6)), month, int(m.group(2)),
            int(m.group(3)), int(m.group(4)), int(m.group(5)),
            tzinfo=timezone.utc,
        )
    except ValueError:
        return None


def cert_status(panel: Panel) -> dict:
    """Возвращает режим TLS, срок действия сертификата и состояние таймера синхронизации."""
    cfg, _, _ = read_hy_config(panel)
    if not isinstance(cfg, dict):
        cfg = {}
    if cfg.get("acme"):
        return {"mode": "acme", "expires_at": "", "days_left": None, "timer": ""}
    cert = str((cfg.get("tls") or {}).get("cert") or "").strip()
    is_domain = managed_cert(panel, cert)
    mode = "domain" if is_domain else "selfsigned"
    expires_at = ""
    days_left = None
    if cert and Path(cert).is_file():
        code, out = run(["openssl", "x509", "-noout", "-enddate", "-in", cert], 10)
        if code == 0 and "notAfter=" in out:
            dt = _parse_openssl_date(out.split("notAfter=", 1)[1].splitlines()[0])
            if dt is not None:
                expires_at = dt.strftime("%Y-%m-%d")
                days_left = int((dt - datetime.now(timezone.utc)).total_seconds() // 86400)
    timer_state = ""
    if is_domain:
        _, timer_state = run(["systemctl", "is-active", "--", "hy2-domain-tls.timer"])
    return {"mode": mode, "expires_at": expires_at, "days_left": days_left, "timer": timer_state}


def log_unit(panel: Panel, key: str):
    """Разрешённый список systemd-служб для просмотра логов."""
    k = (key or "hysteria").strip().lower()
    mapping = {
        "hysteria": panel.data.get("service", ""),
        "tls": "hy2-domain-tls.service",
        "caddy": "caddy.service",
        "panel": panel.panel_service,
    }
    return mapping.get(k)


def service_status(panel: Panel):
    svc = panel.data["service"]
    if not _valid_unit(svc):
        return {"active": "unknown", "enabled": "unknown", "version": "", "service": svc, "error": "bad service name", "tls": cert_status(panel)}
    _, active = run(["systemctl", "is-active", "--", svc])
    _, enabled = run(["systemctl", "is-enabled", "--", svc])
    _, ver = run([panel.data["binary"], "version"])
    version = next((l.split(":", 1)[1].strip() for l in ver.splitlines() if l.lower().startswith("version")), ver[:80])
    return {"active": active, "enabled": enabled, "version": version, "service": svc, "tls": cert_status(panel)}


def _parse_loopback_listen(listen: str):
    """Разрешает только loopback-адрес host:port для trafficStats (защита от SSRF)."""
    if not isinstance(listen, str):
        return None
    s = listen.strip()
    if not s or any(ch in s for ch in ("/", "?", "#", "@", " ", "\t", "\r", "\n")):
        return None
    if s.startswith("["):
        m = re.match(r"^\[([^\]]+)\]:(\d{1,5})$", s)
        if not m:
            return None
        host_s, port_s = m.group(1), m.group(2)
    else:
        if s.count(":") != 1:
            return None
        host_s, port_s = s.rsplit(":", 1)
    try:
        port = int(port_s)
    except ValueError:
        return None
    if not (1 <= port <= 65535):
        return None
    if host_s in ("", "0.0.0.0", "localhost"):
        return f"127.0.0.1:{port}"
    if host_s == "::":
        return f"[::1]:{port}"
    try:
        ip = ipaddress.ip_address(host_s)
    except ValueError:
        return None
    if not ip.is_loopback:
        return None
    return f"[{ip}]:{port}" if ip.version == 6 else f"{ip}:{port}"


def _valid_stats(data, online):
    if not isinstance(data, dict):
        return False

    def counter(value):
        return type(value) is int and value >= 0

    if online:
        return all(counter(value) for value in data.values())
    return all(isinstance(row, dict) and ("tx" in row or "rx" in row)
               and counter(row.get("tx", 0)) and counter(row.get("rx", 0))
               for row in data.values())


def _stats_request(ts, path, body=None):
    if not isinstance(ts, dict):
        return {"error": "Некорректная конфигурация trafficStats"}
    listen = ts.get("listen")
    if not listen:
        return {"error": "trafficStats.listen не задан — включите его в разделе «Статистика»"}
    host = _parse_loopback_listen(str(listen))
    if not host:
        return {"error": "trafficStats.listen должен указывать на локальный адрес (127.0.0.1 или ::1)"}
    req = urllib.request.Request(f"http://{host}{path}", data=body)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if ts.get("secret"):
        sec = str(ts["secret"])
        if not _valid_ascii_header(sec):
            return {"error": "trafficStats.secret содержит недопустимые не-ASCII символы — откройте раздел «Статистика» и нажмите «Сгенерировать»"}
        req.add_header("Authorization", sec)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())
    try:
        with opener.open(req, timeout=4) as r:
            if body is not None:
                return {"ok": True}
            data = json.loads(r.read().decode())
            if not _valid_stats(data, path == "/online"):
                return {"error": "Некорректный ответ API статистики"}
            return data
    except (OSError, ValueError, http.client.HTTPException, RecursionError) as exc:
        return {"error": f"API статистики недоступен: {type(exc).__name__}"}


def stats_call(panel: Panel, path: str):
    cfg, _, _ = read_hy_config(panel)
    return _stats_request(cfg.get("trafficStats") or {}, path)


def stats_kick(panel: Panel, user: str) -> dict:
    if not _is_nonempty_str(user):
        return {"error": "Укажите пользователя"}
    return _kick_users(panel, [user.strip()])


def _kick_users(panel, users):
    cfg, _, _ = read_hy_config(panel)
    return _stats_request(cfg.get("trafficStats") or {}, "/kick", json.dumps(users).encode("utf-8"))


class StatsPoller:
    """Share only in-flight reads. Never combine resets or kicks with polling."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="hy2-stats")
        self._pending = {}
        self.generation = 0

    def invalidate(self):
        with self._lock:
            self.generation += 1

    def _begin(self, panel):
        with self._lock:
            cfg, raw, _ = _config_snapshot(panel)
            key = (self.generation, config_revision(raw))
            ts = cfg.get("trafficStats") or {}
            jobs = {}
            for name in ("traffic", "online"):
                previous, job = self._pending.get(name, (None, None))
                if job is None or job.done():
                    job = self._pool.submit(_stats_request, ts, "/" + name)
                    self._pending[name] = (key, job)
                elif previous != key:
                    # Do not reuse stale data or queue more work behind a stalled request.
                    continue
                jobs[name] = job
            return key, jobs

    def read(self, panel):
        key, jobs = self._begin(panel)
        done, _ = wait(jobs.values(), timeout=4.5)
        result = {}
        for name in ("traffic", "online"):
            job = jobs.get(name)
            if job not in done:
                result[name] = {"error": "Нет свежего ответа API статистики"}
                continue
            try:
                result[name] = job.result()
            except Exception as exc:
                result[name] = {"error": f"Ошибка API статистики: {type(exc).__name__}"}
        if key[0] != self.generation:
            result = {name: {"error": "Статистика изменилась"} for name in result}
        return key, result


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
    host = (panel.data.get("public_host") or "YOUR_HOST").strip()
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        if ip.version == 6:
            host = f"[{ip}]"
    except ValueError:
        pass
    listen = str(cfg.get("listen", ":443"))
    port_raw = listen.rsplit(":", 1)[-1]
    port = port_raw if port_raw.isdigit() and 1 <= int(port_raw) <= 65535 else "443"
    q = {}
    obfs = cfg.get("obfs") or {}
    if obfs.get("type") == "salamander":
        q["obfs"] = "salamander"
        q["obfs-password"] = (obfs.get("salamander") or {}).get("password", "")
    if panel.data.get("sni"):
        q["sni"] = panel.data["sni"]
    mport = (panel.data.get("port_hopping") or "").strip()
    if mport:
        q["mport"] = mport
    if not cfg.get("acme") and not managed_cert(panel, (cfg.get("tls") or {}).get("cert")):
        pin = (panel.data.get("pin_sha256") or "").strip().replace(":", "").lower()
        if pin:
            q["pinSHA256"] = pin
        if panel.data.get("insecure"):
            q["insecure"] = "1"
    qs = urllib.parse.urlencode(q, quote_via=urllib.parse.quote)
    name = urllib.parse.quote(user or "hy2", safe="")
    return f"hysteria2://{cred}@{host}:{port}/" + (f"?{qs}" if qs else "") + f"#{name}"


def build_client_config(panel: Panel, user: str, fmt: str = "hysteria"):
    """Формирует клиентский файл конфигурации (Hysteria 2 YAML, Xray/v2rayN JSON или sing-box JSON)."""
    fmt = (fmt or "hysteria").strip().lower()
    if fmt not in ("hysteria", "xray", "singbox"):
        raise ValueError("Неподдерживаемый формат: ожидается hysteria, xray или singbox")
    cfg, _, _ = read_hy_config(panel)
    a = cfg.get("auth") or {}
    if a.get("type") == "userpass":
        pw = (a.get("userpass") or {}).get(user)
        if pw is None:
            return None
        auth_str = f"{user}:{pw}"
        label = str(user)
    elif a.get("type") == "password":
        auth_str = str(a.get("password", ""))
        label = "hy2"
    else:
        return None

    host_raw = (panel.data.get("public_host") or "YOUR_HOST").strip()
    host_clean = host_raw.strip("[]")
    host_bracketed = host_clean
    is_ip = False
    try:
        ip = ipaddress.ip_address(host_clean)
        is_ip = True
        if ip.version == 6:
            host_bracketed = f"[{ip}]"
    except ValueError:
        pass

    listen = str(cfg.get("listen", ":443"))
    port_raw = listen.rsplit(":", 1)[-1]
    port = int(port_raw) if port_raw.isdigit() and 1 <= int(port_raw) <= 65535 else 443

    sni = (panel.data.get("sni") or "").strip()
    if not sni and host_clean and host_clean != "YOUR_HOST" and not is_ip:
        sni = host_clean

    trusted_tls = bool(cfg.get("acme") or managed_cert(panel, (cfg.get("tls") or {}).get("cert")))
    pin = ""
    insecure = False
    if not trusted_tls:
        pin = (panel.data.get("pin_sha256") or "").strip().replace(":", "").lower()
        insecure = bool(panel.data.get("insecure"))

    obfs = cfg.get("obfs") or {}
    obfs_pw = (obfs.get("salamander") or {}).get("password", "") if obfs.get("type") == "salamander" else ""
    mport = (panel.data.get("port_hopping") or "").strip()
    safe_u = re.sub(r"[^A-Za-z0-9._-]+", "_", label).strip("._-") or "user"

    if fmt == "hysteria":
        doc = {
            "server": f"{host_bracketed}:{mport or port}",
            "auth": auth_str,
        }
        if obfs_pw:
            doc["obfs"] = {"type": "salamander", "salamander": {"password": obfs_pw}}
        if mport:
            doc["transport"] = {"type": "udp", "udp": {"hopInterval": "30s"}}
        tls_doc = {}
        if sni:
            tls_doc["sni"] = sni
        if not trusted_tls:
            if pin:
                tls_doc["pinSHA256"] = pin
            if insecure:
                tls_doc["insecure"] = True
        if tls_doc:
            doc["tls"] = tls_doc
        doc["socks5"] = {"listen": "127.0.0.1:1080"}
        doc["http"] = {"listen": "127.0.0.1:8080"}
        return {
            "filename": f"hy2-{safe_u}.yaml",
            "format": fmt,
            "content_type": "text/yaml; charset=utf-8",
            "content": yaml.safe_dump(doc, sort_keys=False, allow_unicode=True),
            "trusted_tls": trusted_tls,
        }

    if fmt == "xray":
        tls_settings = {"alpn": ["h3"]}
        if sni:
            tls_settings["serverName"] = sni
        if not trusted_tls and pin:
            tls_settings["pinnedPeerCertSha256"] = pin
        stream = {
            "network": "hysteria",
            "hysteriaSettings": {"version": 2, "auth": auth_str},
            "security": "tls",
            "tlsSettings": tls_settings,
        }
        udp_masks = []
        if obfs_pw:
            udp_masks.append({"type": "salamander", "settings": {"password": obfs_pw}})
        if mport:
            udp_masks.append({
                "type": "udphop",
                "settings": {"mode": "intervallocal,intervalremote", "interval": "30", "remotePorts": mport},
            })
        if udp_masks:
            stream["finalmask"] = {"udp": udp_masks}
        doc = {
            "log": {"loglevel": "warning"},
            "inbounds": [
                {"tag": "socks", "listen": "127.0.0.1", "port": 10808, "protocol": "socks", "settings": {"udp": True}},
                {"tag": "http", "listen": "127.0.0.1", "port": 10809, "protocol": "http"},
            ],
            "outbounds": [
                {
                    "tag": "proxy",
                    "protocol": "hysteria",
                    "settings": {"version": 2, "address": host_clean, "port": port},
                    "streamSettings": stream,
                },
                {"tag": "direct", "protocol": "freedom"},
            ],
        }
        return {
            "filename": f"hy2-{safe_u}-xray.json",
            "format": fmt,
            "content_type": "application/json; charset=utf-8",
            "content": json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
            "trusted_tls": trusted_tls,
        }

    # sing-box
    tls_doc = {"enabled": True}
    if sni:
        tls_doc["server_name"] = sni
    if not trusted_tls and insecure:
        tls_doc["insecure"] = True
    outbound = {
        "type": "hysteria2",
        "tag": "proxy",
        "server": host_clean,
        "password": auth_str,
        "tls": tls_doc,
    }
    if mport:
        outbound["server_ports"] = [
            part.strip().replace("-", ":") if "-" in part else f"{part.strip()}:{part.strip()}"
            for part in mport.split(",")
        ]
        outbound["hop_interval"] = "30s"
    else:
        outbound["server_port"] = port
    if obfs_pw:
        outbound["obfs"] = {"type": "salamander", "password": obfs_pw}
    doc = {
        "log": {"level": "warn"},
        "inbounds": [
            {"type": "mixed", "tag": "mixed-in", "listen": "127.0.0.1", "listen_port": 2080},
        ],
        "outbounds": [
            outbound,
            {"type": "direct", "tag": "direct"},
        ],
    }
    return {
        "filename": f"hy2-{safe_u}-singbox.json",
        "format": fmt,
        "content_type": "application/json; charset=utf-8",
        "content": json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
        "trusted_tls": trusted_tls,
    }


# ───────────────────────── генератор QR (ISO/IEC 18004, EC-L, V1–V12) ─────────────────────────
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_gv = 1
for _gi in range(255):
    _GF_EXP[_gi] = _gv
    _GF_LOG[_gv] = _gi
    _gv <<= 1
    if _gv & 0x100:
        _gv ^= 0x11D
for _gi in range(255, 512):
    _GF_EXP[_gi] = _GF_EXP[_gi - 255]

_QR_SPEC_L = (
    # (ver, total_data_bytes, ec_per_block, g1_blocks, g1_data, g2_blocks, g2_data, align_coords)
    (1, 19, 7, 1, 19, 0, 0, ()),
    (2, 34, 10, 1, 34, 0, 0, (6, 18)),
    (3, 55, 15, 1, 55, 0, 0, (6, 22)),
    (4, 80, 20, 1, 80, 0, 0, (6, 26)),
    (5, 108, 26, 1, 108, 0, 0, (6, 30)),
    (6, 136, 18, 2, 68, 0, 0, (6, 34)),
    (7, 156, 20, 2, 78, 0, 0, (6, 22, 38)),
    (8, 194, 24, 2, 97, 0, 0, (6, 24, 42)),
    (9, 232, 30, 2, 116, 0, 0, (6, 26, 46)),
    (10, 274, 18, 2, 68, 2, 69, (6, 28, 50)),
    (11, 324, 20, 4, 81, 0, 0, (6, 30, 54)),
    (12, 370, 24, 2, 92, 2, 93, (6, 32, 58)),
)

_QR_MASKS = (
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
)


def _gf_mul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_encode(data: bytes, ec_len: int) -> list:
    gen = [1]
    for i in range(ec_len):
        nxt = [0] * (len(gen) + 1)
        root = _GF_EXP[i]
        for j, coef in enumerate(gen):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        gen = nxt
    buf = list(data) + [0] * ec_len
    for i in range(len(data)):
        factor = buf[i]
        if factor:
            for j in range(1, len(gen)):
                buf[i + j] ^= _gf_mul(gen[j], factor)
    return buf[len(data):]


def _qr_bch(val: int, bits: int, poly: int) -> int:
    d = val << bits
    top = poly.bit_length() - 1
    while d.bit_length() - 1 >= top:
        d ^= poly << (d.bit_length() - 1 - top)
    return (val << bits) | d


def _qr_penalty(mat: list) -> int:
    size = len(mat)
    score = 0
    for r in range(size):
        run_len = 1
        row = mat[r]
        for c in range(1, size):
            if row[c] == row[c - 1]:
                run_len += 1
            else:
                if run_len >= 5:
                    score += run_len - 2
                run_len = 1
        if run_len >= 5:
            score += run_len - 2
    for c in range(size):
        run_len = 1
        for r in range(1, size):
            if mat[r][c] == mat[r - 1][c]:
                run_len += 1
            else:
                if run_len >= 5:
                    score += run_len - 2
                run_len = 1
        if run_len >= 5:
            score += run_len - 2
    for r in range(size - 1):
        for c in range(size - 1):
            v = mat[r][c]
            if v == mat[r][c + 1] == mat[r + 1][c] == mat[r + 1][c + 1]:
                score += 3
    pat1 = (1, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0)
    pat2 = (0, 0, 0, 0, 1, 0, 1, 1, 1, 0, 1)
    for r in range(size):
        row = mat[r]
        for c in range(size - 10):
            seg = tuple(row[c:c + 11])
            if seg == pat1 or seg == pat2:
                score += 40
    for c in range(size):
        for r in range(size - 10):
            seg = tuple(mat[r + k][c] for k in range(11))
            if seg == pat1 or seg == pat2:
                score += 40
    dark = sum(sum(row) for row in mat)
    pct = dark * 100 // (size * size)
    score += min(abs(pct - 50) // 5, abs(pct + 1 - 50) // 5) * 10
    return score


def _qr_matrix(text: str) -> list:
    payload = text.encode("utf-8")
    spec = None
    for s in _QR_SPEC_L:
        cc_bits = 8 if s[0] <= 9 else 16
        cap_bytes = (s[1] * 8 - 4 - cc_bits) // 8
        if len(payload) <= cap_bytes:
            spec = s
            break
    if spec is None:
        raise ValueError("Ссылка слишком длинная для QR-кода (максимум 367 байт)")

    ver, total_data, ec_len, g1_b, g1_d, g2_b, g2_d, align_coords = spec
    cc_bits = 8 if ver <= 9 else 16
    bits = [0, 1, 0, 0]  # byte mode
    bits.extend((len(payload) >> i) & 1 for i in range(cc_bits - 1, -1, -1))
    for b in payload:
        bits.extend((b >> i) & 1 for i in range(7, -1, -1))
    max_bits = total_data * 8
    bits.extend([0] * min(4, max_bits - len(bits)))
    while len(bits) % 8:
        bits.append(0)
    data_bytes = bytearray()
    for i in range(0, len(bits), 8):
        val = 0
        for bit in bits[i:i + 8]:
            val = (val << 1) | bit
        data_bytes.append(val)
    pad = (0xEC, 0x11)
    pi = 0
    while len(data_bytes) < total_data:
        data_bytes.append(pad[pi & 1])
        pi += 1

    blocks = []
    pos = 0
    for _ in range(g1_b):
        b = bytes(data_bytes[pos:pos + g1_d])
        blocks.append((b, _rs_encode(b, ec_len)))
        pos += g1_d
    for _ in range(g2_b):
        b = bytes(data_bytes[pos:pos + g2_d])
        blocks.append((b, _rs_encode(b, ec_len)))
        pos += g2_d

    interleaved = []
    max_d = max(len(b[0]) for b in blocks)
    for i in range(max_d):
        for d_blk, _ in blocks:
            if i < len(d_blk):
                interleaved.append(d_blk[i])
    for i in range(ec_len):
        for _, e_blk in blocks:
            interleaved.append(e_blk[i])

    size = 17 + 4 * ver
    base = [[0] * size for _ in range(size)]
    reserved = [[False] * size for _ in range(size)]

    def put_fn(r: int, c: int, v: int):
        base[r][c] = v
        reserved[r][c] = True

    def put_finder(top: int, left: int):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    dark = in_outer and (
                        dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)
                    )
                    put_fn(r, c, 1 if dark else 0)

    put_finder(0, 0)
    put_finder(0, size - 7)
    put_finder(size - 7, 0)

    for i in range(8, size - 8):
        put_fn(6, i, 1 - (i % 2))
        put_fn(i, 6, 1 - (i % 2))

    put_fn(4 * ver + 9, 8, 1)

    for ar in align_coords:
        for ac in align_coords:
            if (ar < 9 and ac < 9) or (ar < 9 and ac >= size - 8) or (ar >= size - 8 and ac < 9):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) in (0, 2)
                    put_fn(ar + dr, ac + dc, 1 if dark else 0)

    # Reserve format info cells
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][size - 1 - i] = True
    for i in range(7):
        reserved[size - 1 - i][8] = True

    # Version info for V7+
    if ver >= 7:
        vinfo = _qr_bch(ver, 12, 0x1F25)
        for i in range(18):
            bit = (vinfo >> i) & 1
            a = size - 11 + (i % 3)
            b = i // 3
            put_fn(a, b, bit)
            put_fn(b, a, bit)

    # Place data bits
    data_bits = []
    for byte in interleaved:
        for i in range(7, -1, -1):
            data_bits.append((byte >> i) & 1)
    bi = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[r][c]:
                    base[r][c] = data_bits[bi] if bi < len(data_bits) else 0
                    bi += 1
        col -= 2
        upward = not upward

    best_mat = None
    best_score = None
    for mask_id, mfn in enumerate(_QR_MASKS):
        cand = [row[:] for row in base]
        for r in range(size):
            for c in range(size):
                if not reserved[r][c] and mfn(r, c):
                    cand[r][c] ^= 1
        finfo = _qr_bch((0b01 << 3) | mask_id, 10, 0x537) ^ 0x5412
        # Copy 1 (top-left)
        tl_coords = (
            (0, 8), (1, 8), (2, 8), (3, 8), (4, 8), (5, 8), (7, 8), (8, 8),
            (8, 7), (8, 5), (8, 4), (8, 3), (8, 2), (8, 1), (8, 0),
        )
        for i, (r, c) in enumerate(tl_coords):
            cand[r][c] = (finfo >> i) & 1
        # Copy 2 (top-right & bottom-left)
        for i in range(8):
            cand[8][size - 1 - i] = (finfo >> i) & 1
        for i in range(7):
            cand[size - 7 + i][8] = (finfo >> (8 + i)) & 1
        sc = _qr_penalty(cand)
        if best_score is None or sc < best_score:
            best_score = sc
            best_mat = cand
    return best_mat


def _qr_svg(text: str, border: int = 4) -> tuple:
    mat = _qr_matrix(text)
    size = len(mat)
    total = size + border * 2
    parts = []
    for r, row in enumerate(mat):
        y = r + border
        c = 0
        while c < size:
            if row[c]:
                start = c
                while c < size and row[c]:
                    c += 1
                parts.append(f"M{start + border},{y}h{c - start}v1h-{c - start}z")
            else:
                c += 1
    d = "".join(parts)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" shape-rendering="crispEdges">'
        f'<rect width="{total}" height="{total}" fill="#fff"/>'
        f'<path fill="#000" d="{d}"/></svg>'
    )
    return svg, size


def gen_selfsigned(panel: Panel, cn: str, cert_path: str = None, key_path: str = None):
    cn = (cn or "").strip()
    if not _valid_cn_or_ip(cn):
        raise ValueError("Некорректный CN (ожидается домен или IP-адрес)")
    try:
        ipaddress.ip_address(cn)
        san = f"IP:{cn}"
    except ValueError:
        san = f"DNS:{cn}"

    cfg, _, _ = read_hy_config(panel)
    tls = cfg.get("tls") or {}
    cfg_dir = Path(panel.data["config_path"]).resolve().parent
    cert = Path((cert_path or "").strip() or tls.get("cert") or str(cfg_dir / "server.crt")).resolve()
    key = Path((key_path or "").strip() or tls.get("key") or str(cfg_dir / "server.key")).resolve()

    if any((cfg_dir / "caddy-tls") in p.parents for p in (cert, key)):
        raise ValueError("Сертификатом домена управляет Caddy")
    if cfg_dir not in cert.parents or cfg_dir not in key.parents:
        raise ValueError("Путь сертификата и ключа должен находиться в каталоге конфигурации")

    with panel._lock:
        with tempfile.TemporaryDirectory(prefix="hy2-cert-") as td:
            try:
                os.chmod(td, 0o700)
            except OSError:
                pass
            tmp_key = Path(td) / "server.key"
            tmp_cert = Path(td) / "server.crt"
            code, out = run(
                [
                    "openssl", "req", "-x509", "-nodes", "-newkey", "ec",
                    "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-keyout", str(tmp_key), "-out", str(tmp_cert),
                    "-subj", f"/CN={cn}",
                    "-addext", f"subjectAltName={san}",
                    "-days", "3650",
                ],
                30,
            )
            if code:
                return {"error": out}
            code, fp = run(["openssl", "x509", "-noout", "-fingerprint", "-sha256", "-in", str(tmp_cert)])
            if code:
                return {"error": fp}
            pin = fp.split("=", 1)[-1].strip()
            _atomic_write(key, tmp_key.read_text("utf-8"), 0o640, group=service_group(panel))
            _atomic_write(cert, tmp_cert.read_text("utf-8"), 0o644)
    return {"cert": str(cert), "key": str(key), "pin_sha256": pin}


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_hy_connection(panel: Panel) -> dict:
    """Проверяет конфиг, совпадение pinSHA256, службу и локальный вход hysteria client без вывода секретов."""
    if not panel._test_lock.acquire(blocking=False):
        return {"ok": False, "busy": True, "error": "Проверка уже выполняется"}
    checks = []
    pin_match = None
    latency_ms = None
    try:
        cfg, raw, exists = read_hy_config(panel)
        if not exists or not isinstance(cfg, dict):
            checks.append({"name": "Конфиг", "ok": False, "detail": "Файл config.yaml ещё не создан"})
            return {"ok": False, "pin_match": None, "latency_ms": None, "checks": checks, "summary": checks[-1]["detail"]}
        valid, vmsg = validate(raw)
        checks.append({
            "name": "Конфиг",
            "ok": valid,
            "detail": "config.yaml корректен" if valid else f"Ошибка config.yaml: {vmsg}",
        })
        if not valid:
            return {"ok": False, "pin_match": None, "latency_ms": None, "checks": checks, "summary": checks[-1]["detail"]}

        managed = managed_cert(panel, (cfg.get("tls") or {}).get("cert"))
        if managed:
            cert_path = cfg["tls"]["cert"]
            domain = panel.data.get("sni") or ""
            ok = bool(domain) and run(["openssl", "verify", "-purpose", "sslserver", "-verify_hostname",
                                       domain, "-untrusted", cert_path, cert_path], 10)[0] == 0
            checks.append({"name": "Сертификат домена", "ok": ok,
                           "detail": "Цепочка и имя проверены" if ok else "Проверьте SNI и hy2-domain-tls.service"})
        elif not cfg.get("acme"):
            cert_path = str((cfg.get("tls") or {}).get("cert") or "").strip()
            cert_info = _read_cert_info(cert_path)
            if cert_info.get("pin_sha256"):
                cert_hex = cert_info["pin_sha256"].replace(":", "").lower()
                panel_hex = (panel.data.get("pin_sha256") or "").strip().replace(":", "").lower()
                if not panel_hex:
                    pin_match = False
                    checks.append({
                        "name": "Сертификат и pinSHA256",
                        "ok": False,
                        "detail": "pinSHA256 не задан в настройках панели (нажмите «Сбросить к изначальным»)",
                    })
                elif panel_hex == cert_hex:
                    pin_match = True
                    checks.append({
                        "name": "Сертификат и pinSHA256",
                        "ok": True,
                        "detail": "Отпечаток pinSHA256 совпадает с файлом сертификата",
                    })
                else:
                    pin_match = False
                    checks.append({
                        "name": "Сертификат и pinSHA256",
                        "ok": False,
                        "detail": "Отпечаток pinSHA256 в панели не совпадает с сертификатом на сервере (нажмите «Сбросить к изначальным»)",
                    })
            else:
                exists_cert = bool(cert_path) and Path(cert_path).is_file()
                checks.append({
                    "name": "Сертификат и pinSHA256",
                    "ok": exists_cert,
                    "detail": (
                        "Файл сертификата найден (openssl недоступен для сверки)"
                        if exists_cert
                        else "Файл сертификата не найден"
                    ),
                })

        public_host = (panel.data.get("public_host") or "").strip()
        checks.append({
            "name": "Адрес сервера",
            "ok": bool(public_host),
            "detail": (
                "Адрес сервера задан"
                if public_host
                else "Не указан «Адрес сервера» в Настройках панели (в ссылках будет YOUR_HOST)"
            ),
        })

        st = service_status(panel)
        svc_active = st.get("active") == "active"
        checks.append({
            "name": "Служба Hysteria",
            "ok": svc_active,
            "detail": f"{st.get('service')} ({st.get('active')})",
        })

        auth = cfg.get("auth") or {}
        atype = auth.get("type")
        if not svc_active:
            detail = (
                "Нет активных пользователей — служба Hysteria остановлена (добавьте пользователя)"
                if _is_empty_userpass_cfg(cfg)
                else "Служба Hysteria не запущена — тест подключения пропущен"
            )
            checks.append({
                "name": "Локальное подключение",
                "ok": False,
                "detail": detail,
            })
        elif _is_empty_userpass_cfg(cfg):
            checks.append({
                "name": "Локальное подключение",
                "ok": False,
                "detail": "Нет активных пользователей в auth.userpass",
            })
        elif atype not in ("userpass", "password"):
            checks.append({
                "name": "Локальное подключение",
                "ok": True,
                "detail": f"Пропущено для auth.type={atype}",
            })
        else:
            auth_str = ""
            if atype == "userpass":
                up = auth.get("userpass") or {}
                if isinstance(up, dict) and up:
                    first_u, first_pw = next(iter(up.items()))
                    auth_str = f"{first_u}:{first_pw}"
            elif atype == "password":
                auth_str = str(auth.get("password") or "")

            listen = str(cfg.get("listen", ":443"))
            port_raw = listen.rsplit(":", 1)[-1]
            port = port_raw if port_raw.isdigit() and 1 <= int(port_raw) <= 65535 else "443"
            sni = (panel.data.get("sni") or "").strip()
            if managed:
                tls_cfg = {"sni": sni, "insecure": False}
            elif cfg.get("acme"):
                domains = cfg["acme"].get("domains") or []
                tls_cfg = {"sni": sni or (domains[0] if domains else "localhost")}
            else:
                pin_hex = (panel.data.get("pin_sha256") or "").strip().replace(":", "").lower()
                tls_cfg = {
                    "sni": sni or "bing.com",
                    "insecure": bool(pin_hex or panel.data.get("insecure")),
                }
                if pin_hex:
                    tls_cfg["pinSHA256"] = pin_hex

            cli_cfg = {
                "server": f"127.0.0.1:{port}",
                "auth": auth_str,
                "tls": tls_cfg,
                "socks5": {"listen": f"127.0.0.1:{_free_loopback_port()}"},
            }
            obfs = cfg.get("obfs") or {}
            if obfs.get("type") == "salamander" and (obfs.get("salamander") or {}).get("password"):
                cli_cfg["obfs"] = {
                    "type": "salamander",
                    "salamander": {"password": obfs["salamander"]["password"]},
                }

            binary = panel.data.get("binary") or "hysteria"
            connected = False
            low_out = ""
            t0 = time.monotonic()
            proc = None
            with tempfile.TemporaryDirectory(prefix="hy2-test-") as td:
                try:
                    os.chmod(td, 0o700)
                except OSError:
                    pass
                cfg_file = Path(td) / "client.yaml"
                _atomic_write(cfg_file, yaml.safe_dump(cli_cfg, sort_keys=False), 0o600)
                lines = []
                done_ev = threading.Event()
                try:
                    proc = subprocess.Popen(
                        [binary, "client", "-c", str(cfg_file)],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                    )

                    def _reader():
                        try:
                            for line in proc.stdout:
                                lines.append(line)
                                if "connected to server" in line.lower():
                                    done_ev.set()
                        except Exception:
                            pass
                        finally:
                            done_ev.set()

                    rt = threading.Thread(target=_reader, daemon=True)
                    rt.start()
                    deadline = time.monotonic() + 4.5
                    while time.monotonic() < deadline:
                        if done_ev.is_set():
                            break
                        if proc.poll() is not None:
                            rt.join(timeout=0.5)
                            break
                        time.sleep(0.1)
                    connected = any("connected to server" in ln.lower() for ln in lines)
                    if connected:
                        latency_ms = int((time.monotonic() - t0) * 1000)
                    low_out = "\n".join(lines).lower()
                except FileNotFoundError:
                    low_out = "command not found"
                except OSError:
                    low_out = "os error"
                finally:
                    if proc is not None:
                        try:
                            proc.terminate()
                            proc.wait(3)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(3)
                        except OSError:
                            pass
                        if proc.stdout:
                            try:
                                proc.stdout.close()
                            except OSError:
                                pass

            if connected:
                checks.append({
                    "name": "Локальное подключение",
                    "ok": True,
                    "detail": f"Успешное подключение к 127.0.0.1:{port} ({latency_ms} мс)",
                })
            elif "command not found" in low_out:
                checks.append({
                    "name": "Локальное подключение",
                    "ok": False,
                    "detail": "Бинарник hysteria не найден",
                })
            elif any(k in low_out for k in ("authentication", "status code", "status 200", "status 404", "unexpected status")):
                checks.append({
                    "name": "Локальное подключение",
                    "ok": False,
                    "detail": "Сервер отклонил авторизацию (пароль в config.yaml не совпадает с запущенной службой — нажмите «Сохранить и применить» или «Рестарт»)",
                })
            elif any(k in low_out for k in ("pin", "certificate", "x509", "tls")):
                checks.append({
                    "name": "Локальное подключение",
                    "ok": False,
                    "detail": "Проверьте сертификат домена и SNI" if managed else "Ошибка TLS / pinSHA256 (проверьте отпечаток)",
                })
            elif any(k in low_out for k in ("timeout", "deadline", "no recent network", "connection refused")):
                checks.append({
                    "name": "Локальное подключение",
                    "ok": False,
                    "detail": "Таймаут подключения к локальному UDP-порту",
                })
            else:
                checks.append({
                    "name": "Локальное подключение",
                    "ok": False,
                    "detail": "Не удалось подключиться (проверьте «Логи»)",
                })

        ok = all(c["ok"] for c in checks)
        if ok:
            summary = f"Подключение Hysteria 2 работает ({latency_ms} мс)" if latency_ms is not None else "Проверки пройдены"
        else:
            first_fail = next((c["detail"] for c in checks if not c["ok"]), "Проверка не пройдена")
            summary = first_fail
        return {
            "ok": ok,
            "pin_match": pin_match,
            "latency_ms": latency_ms,
            "checks": checks,
            "summary": summary,
        }
    finally:
        panel._test_lock.release()


# ───────────────────────── обновление панели ─────────────────────────
def _ver_tuple(v: str):
    if not isinstance(v, str):
        return ()
    s = v.strip().lstrip("vV")
    if not re.match(r"^[0-9]+(?:\.[0-9]+)+$", s):
        return ()
    return tuple(int(p) for p in s.split("."))


def _extract_panel_files(tar_bytes: bytes, expected_version: str = None, full=False):
    """Безопасно извлекает и проверяет server.py и index.html из архива релиза."""
    wanted = {"server.py", "index.html"}
    if full:
        wanted.update({"install.sh", "sync_tls.py"})
    found = {}
    root = None
    try:
        with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
            for member in tf.getmembers():
                parts = member.name.replace("\\", "/").split("/")
                if len(parts) != 2 or parts[0] in ("", ".", "..") or parts[1] not in wanted:
                    continue
                if parts[1] in found or (root and root != parts[0]):
                    raise ValueError("Повторяющийся файл или смешанные каталоги")
                root = parts[0]
                if not member.isfile() or member.size <= 0 or member.size > MAX_BODY:
                    raise ValueError(f"Недопустимый файл в архиве: {member.name}")
                fh = tf.extractfile(member)
                if fh is None:
                    raise ValueError(f"Не удалось прочитать {member.name}")
                raw = fh.read(MAX_BODY + 1)
                if len(raw) > MAX_BODY:
                    raise ValueError(f"Файл слишком большой: {member.name}")
                found[parts[1]] = raw.decode("utf-8")
    except (tarfile.TarError, OSError, UnicodeDecodeError) as e:
        raise ValueError(f"Ошибка распаковки архива: {e}")

    if "server.py" not in found or "index.html" not in found:
        raise ValueError("В архиве отсутствуют server.py или index.html")
    server_src = found["server.py"]
    html_src = found["index.html"]
    try:
        compile(server_src, "server.py", "exec")
    except SyntaxError as e:
        raise ValueError(f"Синтаксическая ошибка в новом server.py: {e}")
    if "<title>Hy2 Panel</title>" not in html_src or "<script>" not in html_src:
        raise ValueError("Некорректный index.html в архиве обновления")
    m = re.search(r'^VERSION\s*=\s*"([0-9]+(?:\.[0-9]+)+)"\s*$', server_src, re.M)
    if not m:
        raise ValueError("Не найдена версия VERSION в новом server.py")
    if expected_version:
        want = expected_version.strip().lstrip("vV")
        if m.group(1) != want:
            raise ValueError(f"Версия в архиве ({m.group(1)}) не совпадает с релизом ({want})")
    if full:
        if set(found) != wanted:
            raise ValueError("Неполный комплект обновления")
        compile(found["sync_tls.py"], "sync_tls.py", "exec")
        return found
    return server_src, html_src


def check_update(panel: Panel, force: bool = False):
    now = time.time()
    can_apply = os.access(str(HERE), os.W_OK)
    with panel._lock:
        ts, cached = panel._update_cache
        if not force and cached and now - ts < UPDATE_CACHE_TTL:
            return {**cached, "can_apply": can_apply}
    url = f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Hy2Panel/{VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode("utf-8") or "{}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"current": VERSION, "error": f"Не удалось проверить обновления: {e}", "can_apply": can_apply}

    tag = str(data.get("tag_name") or "").strip()
    latest = tag.lstrip("vV")
    if not TAG_RE.match(tag) or not _ver_tuple(latest):
        return {"current": VERSION, "error": "Получен некорректный тег релиза", "can_apply": can_apply}
    result = {
        "current": VERSION,
        "latest": latest,
        "tag": tag,
        "update_available": _ver_tuple(latest) > _ver_tuple(VERSION),
        "url": str(data.get("html_url") or ""),
        "published_at": str(data.get("published_at") or ""),
        "notes": str(data.get("body") or "")[:4000],
        "can_apply": can_apply,
    }
    with panel._lock:
        panel._update_cache = (now, result)
    return result


def _schedule_panel_restart(panel: Panel, backup_dir: Path):
    svc = panel.panel_service
    if not _valid_unit(svc):
        return
    q_svc = shlex.quote(svc)
    q_here = shlex.quote(str(HERE))
    q_bak = shlex.quote(str(backup_dir))
    script = (
        f"sleep 0.6; "
        f"systemctl restart -- {q_svc} || true; "
        f"for _ in $(seq 1 10); do "
        f"  systemctl is-active --quiet -- {q_svc} && exit 0; "
        f"  sleep 1; "
        f"done; "
        f"cp -a -- {q_bak}/server.py {q_here}/server.py 2>/dev/null || true; "
        f"cp -a -- {q_bak}/index.html {q_here}/index.html 2>/dev/null || true; "
        f"systemctl restart -- {q_svc} || true"
    )
    unit_name = f"hy2-panel-updater-{int(time.time())}"
    code, _ = run(["systemd-run", "--quiet", "--no-block", f"--unit={unit_name}", "/bin/bash", "-c", script], 10)
    if code != 0:
        run(["systemctl", "restart", "--no-block", "--", svc], 10)


SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?([A-Za-z0-9_.-]+)$")


def _parse_sha256sums(text: str) -> dict:
    """Разбирает файл SHA256SUMS в словарь {filename: sha256_hex_lower}."""
    sums = {}
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = SHA256_LINE_RE.match(line)
        if not m:
            raise ValueError(f"Некорректная строка в SHA256SUMS: {line[:80]}")
        sums[m.group(2)] = m.group(1).lower()
    return sums


def _verify_release_checksums(files: dict, sums_text: str):
    """Сверяет SHA-256 каждого извлечённого файла релиза с SHA256SUMS."""
    sums = _parse_sha256sums(sums_text)
    for name, content in files.items():
        expected = sums.get(name)
        if not expected:
            raise ValueError(f"В SHA256SUMS отсутствует контрольная сумма для {name}")
        actual = hashlib.sha256(content.encode("utf-8")).hexdigest().lower()
        if not hmac.compare_digest(actual, expected):
            raise ValueError(f"Несовпадение SHA-256 для {name}")


def fetch_release_checksums(tag: str):
    """Все поддерживаемые обновления требуют контрольные суммы."""
    if not TAG_RE.fullmatch(tag):
        raise ValueError("Некорректная версия")
    url = f"https://github.com/{UPDATE_REPO}/releases/download/{tag}/SHA256SUMS"
    req = urllib.request.Request(url, headers={"User-Agent": f"Hy2Panel/{VERSION}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read(65537)
            if len(raw) > 65536:
                raise ValueError("Файл SHA256SUMS слишком большой")
            return raw.decode("utf-8")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ValueError("В выпуске отсутствует SHA256SUMS") from e
        raise RuntimeError(f"Не удалось скачать SHA256SUMS: HTTP {e.code}")
    except (urllib.error.URLError, OSError, UnicodeDecodeError) as e:
        raise RuntimeError(f"Не удалось скачать SHA256SUMS: {e}")


def download_release(tag):
    if not TAG_RE.fullmatch(tag):
        raise ValueError("Некорректная версия")
    tar_url = f"https://api.github.com/repos/{UPDATE_REPO}/tarball/{tag}"
    req = urllib.request.Request(
        tar_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Hy2Panel/{VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            chunks = []
            total = 0
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_TARBALL:
                    raise ValueError("Архив обновления превышает допустимый размер")
                chunks.append(chunk)
            tar_bytes = b"".join(chunks)
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError(f"Не удалось скачать обновление: {e}")

    return tar_bytes


SYSTEM_UNIT = "hy2-panel-maintenance.service"
SYSTEM_DATA = Path("/etc/hy2-panel")
SYSTEM_MUTEX = threading.Lock()


def system_options(panel):
    if (HERE != Path("/opt/hy2-panel") or panel.dir != SYSTEM_DATA
            or panel.panel_service != "hy2-panel.service"
            or panel.data.get("service") != "hysteria-server.service"
            or panel.data.get("config_path") != "/etc/hysteria/config.yaml"
            or not hasattr(os, "geteuid") or os.geteuid() != 0
            or not shutil.which("systemd-run")):
        return {"available": False}
    try:
        caddy = Path("/etc/caddy/Caddyfile").read_text("utf-8").splitlines()
        cfg, _, exists = read_hy_config(panel)
        if not exists or "# Managed by hy2-panel" not in caddy or "# hy2-panel-tls: acme" not in caddy:
            return {"available": False}
        tls = cfg.get("tls") or {}
        mode = (tls.get("cert"), tls.get("key"))
        legacy = mode == ("/etc/hysteria/server.crt", "/etc/hysteria/server.key")
        managed = mode == ("/etc/hysteria/caddy-tls/current/chain.crt", "/etc/hysteria/caddy-tls/current/server.key")
        timer = Path("/etc/systemd/system/hy2-domain-tls.timer").is_file()
        if cfg.get("acme") or not ((legacy and not timer) or (managed and timer)):
            return {"available": False}
        eligible = cfg.get("auth", {}).get("type") in ("userpass", "password")
        return {"available": eligible, "managed": managed, "migrate": eligible and legacy}
    except (OSError, ValueError, AttributeError, yaml.YAMLError):
        return {"available": False}


def system_state(panel):
    running = ("starting", "downloading", "installing")
    try:
        state = json.loads((panel.dir / "system-update.json").read_text("utf-8"))
        if not isinstance(state, dict) or not isinstance(state.get("phase"), str):
            raise ValueError
        if state["phase"] not in running:
            if state["phase"] not in ("idle", "success", "interrupted", "launch_failed", "download_failed",
                                      "preflight_failed", "rollback_failed", "rolled_back"):
                raise ValueError
            return state
        if not isinstance(state.get("time"), (float, int)) or not 0 < state["time"] <= time.time() + 30:
            raise ValueError
        if time.time() - state["time"] <= 30:
            return state
    except FileNotFoundError:
        return {"phase": "idle"}
    except ValueError:
        # A damaged status file does not prove that the updater has stopped.
        state = {"phase": "installing", "reason": "invalid_state"}
    if run(["systemctl", "is-active", "--quiet", SYSTEM_UNIT], 4)[0] in (3, 4):
        return {"phase": "interrupted"}
    return state


def save_phase(panel, phase, migrate, tag, reason=None):
    state = dict(phase=phase, time=time.time(), requested_migration=migrate, tag=tag)
    if reason:
        state["reason"] = reason
    _atomic_write(panel.dir / "system-update.json", json.dumps(state), 0o600)
    return state


def system_busy(panel):
    return system_state(panel)["phase"] in ("starting", "downloading", "installing")


def start_system_update(panel, migrate, tag):
    with SYSTEM_MUTEX:
        if system_busy(panel):
            raise ValueError("Уже выполняется обновление")
        opts = system_options(panel)
        if not opts["available"] or (migrate and not opts["migrate"]):
            raise ValueError("Проверьте режим TLS и штатные пути установки")
        if tag != "v" + VERSION:
            if migrate or not TAG_RE.fullmatch(tag) or _ver_tuple(tag[1:]) <= _ver_tuple(VERSION):
                raise ValueError("Недопустимая версия")
            if check_update(panel, force=True).get("tag") != tag:
                raise ValueError("Проверьте последнюю версию ещё раз")
        state = save_phase(panel, "starting", migrate, tag)
        # Separate unit survives restarting hy2-panel. Never run shell supplied by an HTTP client.
        cmd = ["systemd-run", "--quiet", "--collect", "--unit=" + SYSTEM_UNIT,
               "--property=UMask=0077", "--property=Type=exec",
               "/usr/bin/python3", "-I", "-B", "-c",
               "import sys; sys.path.insert(0, '/opt/hy2-panel'); import server; server.system_worker()"]
        if run(cmd, 15)[0]:
            save_phase(panel, "launch_failed", migrate, tag)
            raise ValueError("Не удалось запустить отдельную службу обновления")
        return state


def system_worker():
    panel = Panel(SYSTEM_DATA)
    job = system_state(panel)
    tag, migrate = job["tag"], job["requested_migration"]
    def mark(phase):
        save_phase(panel, phase, migrate, tag)
    try:
        mark("downloading")
        if not TAG_RE.fullmatch(tag):
            raise ValueError("Invalid version")
        bundle = _extract_panel_files(download_release(tag), tag, full=True)
        sums = fetch_release_checksums(tag)
        _verify_release_checksums(bundle, sums)
        if tag == "v" + VERSION:
            for name in ("server.py", "index.html"):
                if bundle[name] != (HERE / name).read_text("utf-8"):
                    raise ValueError("Local files differ from release")
        with tempfile.TemporaryDirectory(prefix="hy2-release-", dir=panel.dir) as tmp:
            for name, content in bundle.items():
                _atomic_write(Path(tmp) / name, content, 0o600)
            if run(["/bin/bash", "-n", tmp + "/install.sh"])[0]:
                raise ValueError("Invalid installer")
            mark("installing")
            cmd = ["/bin/bash", tmp + "/install.sh"] + (["--domain-tls"] if migrate else [])
            proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, env={**os.environ, "HY2_WEB_UPDATE": "1"})
            if proc.returncode:
                log = proc.stderr.decode("utf-8", "replace")
                if "Откат неполный" in log:
                    mark("rollback_failed")
                elif "Восстанавливаю файлы и службы" in log:
                    # Only persist known categories. Installer output can contain private paths and URLs.
                    reasons = {
                        "Ошибка конфигурации Caddy": "caddy_config",
                        "Caddy не запустился": "caddy_start",
                        "Нет проверенной пары": "certificate",
                        "Не удалось подтвердить локальное TLS-подключение": "handshake",
                        "Hysteria не запустилась": "hysteria_start",
                        "Таймер сертификата не запустился": "timer",
                    }
                    reason = next((code for msg, code in reasons.items() if msg in log), None)
                    save_phase(panel, "rolled_back", migrate, tag, reason)
                else:
                    mark("preflight_failed")
                return
        mark("success")
    except Exception:
        mark("download_failed" if system_state(panel)["phase"] == "downloading" else "interrupted")


def apply_update(panel: Panel, tag: str = None, force: bool = False):
    if not os.access(str(HERE), os.W_OK):
        raise ValueError("Каталог панели недоступен для записи")
    if tag:
        tag = tag.strip()
        if not TAG_RE.match(tag):
            raise ValueError("Некорректный тег релиза")
        latest = tag.lstrip("vV")
    else:
        info = check_update(panel, force=True)
        if "error" in info:
            raise RuntimeError(info["error"])
        tag = info["tag"]
        latest = info["latest"]

    if not force and _ver_tuple(latest) <= _ver_tuple(VERSION):
        raise ValueError(f"Уже установлена актуальная версия ({VERSION})")

    tar_bytes = download_release(tag)
    new_server, new_html = _extract_panel_files(tar_bytes, expected_version=latest)
    sums = fetch_release_checksums(tag)
    _verify_release_checksums({"server.py": new_server, "index.html": new_html}, sums)

    with panel._lock:
        bdir = panel.dir / "update-backup"
        bdir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(bdir, 0o700)
        except OSError:
            pass
        for fname in ("server.py", "index.html"):
            cur = HERE / fname
            if cur.is_file():
                _atomic_write(bdir / fname, cur.read_text("utf-8"), 0o600)
        _atomic_write(HERE / "server.py", new_server, 0o644)
        _atomic_write(HERE / "index.html", new_html, 0o644)
        panel._update_cache = (0.0, None)

    timer = threading.Timer(0.3, _schedule_panel_restart, args=(panel, bdir))
    timer.daemon = True
    timer.start()
    return {"ok": True, "updated_to": latest, "tag": tag, "restarting": True}


# ───────────────────────── HTTP ─────────────────────────
class PanelHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False


class Handler(BaseHTTPRequestHandler):
    panel: Panel = None
    server_version = "Hy2Panel"
    timeout = 15

    def log_message(self, fmt, *a):
        # Never include paths, queries, request lines or credentials in stderr.
        sys.stderr.write("panel HTTP event\n")

    def log_request(self, code="-", size="-"):
        sys.stderr.write("panel HTTP %s %s\n" % (self.command, code))

    # --- утилиты
    def _security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")

    def _cookie_attrs(self):
        peer_local = self.client_address[0] in ("127.0.0.1", "::1")
        xff_proto = self.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
        secure = self.panel.secure_cookie or (
            self.panel.trust_proxy and peer_local and xff_proto == "https"
        )
        cookie_path = "/"
        if self.panel.trust_proxy and peer_local:
            prefix = (self.headers.get("X-Forwarded-Prefix") or "").strip().rstrip("/")
            if prefix and PREFIX_RE.match(prefix):
                cookie_path = prefix + "/"
        return f"; HttpOnly; SameSite=Strict; Path={cookie_path}" + ("; Secure" if secure else "")

    def _client_ip(self):
        peer = self.client_address[0]
        if self.panel.trust_proxy and peer in ("127.0.0.1", "::1"):
            xff = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            if xff:
                return xff
        return peer

    def send_json(self, obj, status=200, headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._security_headers()
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        raw_len = self.headers.get("Content-Length") or "0"
        n = int(raw_len)
        if n < 0:
            raise ValueError("negative content-length")
        if n > MAX_BODY:
            raise _TooLargeError("too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def _session_token(self):
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return c["hy2s"].value if "hy2s" in c else None

    def authed(self):
        tok = self._session_token()
        return bool(tok) and self.panel.check_token(tok)

    # --- маршруты
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path in ("/", "/index.html"):
            nonce = secrets.token_urlsafe(16)
            html = (HERE / "index.html").read_text("utf-8")
            html = html.replace("<style>", f'<style nonce="{nonce}">', 1)
            html = html.replace("<script>", f'<script nonce="{nonce}">', 1)
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                f"default-src 'self'; script-src 'self' 'nonce-{nonce}'; style-src 'self' 'nonce-{nonce}'; "
                "style-src-attr 'unsafe-inline'; img-src 'self' data:; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
            )
            self._security_headers()
            self.end_headers()
            self.wfile.write(data)
            return
        if u.path.startswith("/sub/"):
            token = u.path[len("/sub/"):].strip("/")
            user, meta = find_user_by_sub_token(self.panel, token)
            if not user or meta.get("disabled") or user not in active_names(read_hy_config(self.panel)[0]):
                body = b"not found\n"
                self.send_response(404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self._security_headers()
                self.end_headers()
                self.wfile.write(body)
                return
            uri = build_uri(self.panel, user)
            if not uri:
                body = b"not found\n"
                self.send_response(404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self._security_headers()
                self.end_headers()
                self.wfile.write(body)
                return
            q_sub = urllib.parse.parse_qs(u.query)
            fmt = q_sub.get("format", ["base64"])[0].strip().lower()
            if fmt == "base64":
                content = base64.b64encode((uri + "\n").encode("utf-8")).decode("ascii")
                ctype = "text/plain; charset=utf-8"
            elif fmt == "uri":
                content = uri + "\n"
                ctype = "text/plain; charset=utf-8"
            elif fmt in ("hysteria", "xray", "singbox"):
                res_cfg = build_client_config(self.panel, user, fmt)
                content = res_cfg["content"]
                ctype = res_cfg["content_type"]
            else:
                body = b"bad format\n"
                self.send_response(400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self._security_headers()
                self.end_headers()
                self.wfile.write(body)
                return
            body = content.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if float(meta.get("quota_gb") or 0) > 0 or meta.get("expires_at") or int(meta.get("used_bytes") or 0) > 0:
                self.send_header("Subscription-Userinfo", _sub_userinfo_header(meta))
            self._security_headers()
            self.end_headers()
            self.wfile.write(body)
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
            cfg_dir = Path(p.data["config_path"]).parent
            return self.send_json({
                "config": cfg,
                "revision": config_revision(raw),
                "raw": raw,
                "exists": exists,
                "panel": public_panel(p),
                "managed_tls": managed_cert(p, (cfg.get("tls") or {}).get("cert")),
                "managed_cert_paths": {
                    "cert": str(cfg_dir / "caddy-tls/current/chain.crt"),
                    "key": str(cfg_dir / "caddy-tls/current/server.key"),
                },
            })
        if u.path == "/api/service":
            return self.send_json(service_status(p))
        if u.path == "/api/logs":
            try:
                n = max(10, min(int(q.get("n", ["200"])[0]), 2000))
            except ValueError:
                return self.send_json({"error": "bad n"}, 400)
            unit_key = q.get("unit", ["hysteria"])[0].strip() or "hysteria"
            svc = log_unit(p, unit_key)
            if not svc or not _valid_unit(svc):
                return self.send_json({"error": "bad unit"}, 400)
            _, out = run(["journalctl", "-u", svc, "-n", str(n), "--no-pager", "-o", "short-iso"], 15)
            return self.send_json({"logs": out, "unit": unit_key, "service": svc})
        if u.path == "/api/stats":
            _, snapshot = p.stats.read(p)
            return self.send_json(snapshot)
        if u.path == "/api/stats/history":
            rng = q.get("range", ["24h"])[0].strip().lower() or "24h"
            try:
                return self.send_json(get_traffic_history(p, rng))
            except ValueError as e:
                return self.send_json({"error": str(e)}, 400)
        if u.path == "/api/system":
            return self.send_json(system_health(p))
        if u.path == "/api/port-hopping/status":
            return self.send_json(port_hopping_status(p))
        if u.path == "/api/uri":
            uri = build_uri(p, q.get("user", [""])[0])
            return self.send_json({"uri": uri})
        if u.path == "/api/users/meta":
            return self.send_json({"users": public_users_meta(p)})
        if u.path == "/api/alerts":
            return self.send_json(public_alerts(p))
        if u.path == "/api/2fa":
            with p._lock:
                enabled = bool(str(p.data.get("totp_secret") or "").strip())
            return self.send_json({"enabled": enabled})
        if u.path == "/api/audit":
            try:
                limit = max(1, min(int(q.get("limit", ["50"])[0]), _AUDIT_MAX))
            except ValueError:
                return self.send_json({"error": "bad limit"}, 400)
            return self.send_json({"items": get_audit_log(p, limit)})
        if u.path == "/api/qr":
            uri = build_uri(p, q.get("user", [""])[0])
            if not uri:
                return self.send_json({"error": "Пользователь не найден в сохранённом конфиге"}, 404)
            try:
                svg, size = _qr_svg(uri)
            except ValueError as e:
                return self.send_json({"error": str(e)}, 422)
            return self.send_json({"svg": svg, "size": size})
        if u.path == "/api/client-config":
            user = q.get("user", [""])[0]
            fmt = q.get("format", ["hysteria"])[0]
            try:
                res = build_client_config(p, user, fmt)
            except ValueError as e:
                return self.send_json({"error": str(e)}, 400)
            if res is None:
                return self.send_json({"error": "Пользователь не найден в сохранённом конфиге"}, 404)
            if q.get("download", ["0"])[0] == "1":
                body = res["content"].encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", res["content_type"])
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Disposition", f'attachment; filename="{res["filename"]}"')
                self.send_header("Cache-Control", "no-store")
                self._security_headers()
                self.end_headers()
                self.wfile.write(body)
                return
            return self.send_json(res)
        if u.path == "/api/backups":
            bdir = p.dir / "backups"
            names = sorted((x.name for x in bdir.glob("config-*.yaml")), reverse=True) if bdir.exists() else []
            return self.send_json({"backups": names})
        if u.path == "/api/backup":
            raw_name = q.get("name", [""])[0]
            if not raw_name or not BACKUP_RE.match(raw_name):
                return self.send_json({"error": "bad backup name"}, 400)
            f = p.dir / "backups" / raw_name
            if not f.is_file():
                return self.send_json({"error": "not found"}, 404)
            return self.send_json({"raw": f.read_text("utf-8")})
        if u.path == "/api/system-update":
            return self.send_json({**system_options(p), **system_state(p)})
        if u.path == "/api/update":
            force = q.get("force", ["0"])[0] == "1"
            return self.send_json(check_update(p, force=force))
        return self.send_json({"error": "not found"}, 404)

    def _apply_config(self, raw: str, restart: bool, extra=None, on_success=None, prune=False, rename=None, after_commit=None):
        p = self.panel
        ok, msg = validate(raw, caddy_active=caddy_managed_active())
        if not ok:
            return self.send_json({"error": msg}, 422)
        before = active_names(read_hy_config(p)[0]) if prune else set()
        after = active_names(yaml.safe_load(raw)) if prune else set()
        if rename is not None:
            if (not isinstance(rename, dict) or not isinstance(rename.get("from"), str)
                    or not isinstance(rename.get("to"), str) or rename["from"] not in before - after
                    or rename["to"] not in after - before):
                return self.send_json({"error": "Некорректное переименование"}, 422)
        if prune and any((p.data["users_meta"].get(name) or {}).get("disabled") for name in after - before):
            return self.send_json({"error": "Имя занято отключённым пользователем"}, 409)
        res = {"ok": True, "raw": raw, "revision": config_revision(raw), **(extra or {})}

        def commit():
            if prune:
                meta = p.data["users_meta"]
                for name in after - before:
                    meta.pop(name, None)
                if rename and rename["from"] in meta:
                    meta[rename["to"]] = meta[rename["from"]]
                for name in before - after:
                    meta.pop(name, None)
                res["users"] = public_users_meta(p)
            if on_success:
                on_success(res)

        result = apply_service_config(p, raw, restart, commit)
        if "error" in result:
            return self.send_json(result, 500)
        if after_commit:
            after_commit()
        return self.send_json({**res, **result})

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
        except _TooLargeError:
            return self.send_json({"error": "payload too large"}, 413)
        except Exception:
            return self.send_json({"error": "bad json"}, 400)
        if not isinstance(data, dict):
            return self.send_json({"error": "expected json object"}, 400)

        if path == "/api/login":
            ip = self._client_ip()
            now = time.time()
            with p._lock:
                p.prune_lock_fail(now)
                cnt, until, _ = p.lock_fail.get(ip, (0, 0, now))
                if until > now:
                    return self.send_json({"error": "Слишком много попыток, подождите минуту"}, 429)
            if verify_password(str(data.get("password", "")), p.data["password_hash"]):
                with p._lock:
                    totp_sec = str(p.data.get("totp_secret") or "").strip()
                if totp_sec:
                    totp_code = str(data.get("totp") or "").strip()
                    if not totp_code:
                        return self.send_json({"error": "Требуется код 2FA", "totp_required": True}, 401)
                    if not _verify_totp(totp_sec, totp_code):
                        locked_now = False
                        with p._lock:
                            cnt, until, _ = p.lock_fail.get(ip, (0, 0, now))
                            cnt += 1
                            locked_now = cnt == 5
                            p.lock_fail[ip] = (cnt, now + 60 if cnt >= 5 else 0, now)
                        if locked_now:
                            append_audit(p, "login_locked", ip, "5 failed attempts (2FA)")
                            _notify_event_async(
                                p,
                                "notify_login_lock",
                                f"Hy2 Panel: вход временно заблокирован (5 неудачных попыток, IP {ip})",
                                cooldown=300.0,
                            )
                        else:
                            append_audit(p, "login_fail", ip, "bad 2FA code")
                        time.sleep(0.6)
                        return self.send_json({"error": "Неверный код 2FA", "totp_required": True}, 403)
                with p._lock:
                    p.lock_fail.pop(ip, None)
                append_audit(p, "login_ok", ip)
                cookie = f"hy2s={p.make_token()}{self._cookie_attrs()}; Max-Age={SESSION_TTL}"
                return self.send_json({"ok": True}, headers={"Set-Cookie": cookie})
            locked_now = False
            with p._lock:
                cnt, until, _ = p.lock_fail.get(ip, (0, 0, now))
                cnt += 1
                locked_now = cnt == 5
                p.lock_fail[ip] = (cnt, now + 60 if cnt >= 5 else 0, now)
            if locked_now:
                append_audit(p, "login_locked", ip, "5 failed attempts")
                _notify_event_async(
                    p,
                    "notify_login_lock",
                    f"Hy2 Panel: вход временно заблокирован (5 неудачных попыток, IP {ip})",
                    cooldown=300.0,
                )
            else:
                append_audit(p, "login_fail", ip, "bad password")
            time.sleep(0.6)
            return self.send_json({"error": "Неверный пароль"}, 403)

        if path == "/api/logout":
            tok = self._session_token()
            if tok:
                p.revoke_token(tok)
                append_audit(p, "logout", self._client_ip())
            return self.send_json({"ok": True}, headers={"Set-Cookie": f"hy2s={self._cookie_attrs()}; Max-Age=0"})

        if not self.authed():
            return self.send_json({"error": "unauthorized"}, 401)

        if path in {"/api/config", "/api/config/reset", "/api/users/toggle", "/api/users/meta",
                    "/api/stats/clear", "/api/backup/import", "/api/backup/export", "/api/system-update",
                    "/api/service", "/api/tls/sync", "/api/panel"}:
            with p._config_lock:
                if "revision" in data and data["revision"] != config_revision(read_hy_config(p)[1]):
                    return self.send_json({"error": "Конфигурация изменилась. Обновите страницу."}, 409)
                try:
                    return self._authenticated(path, method, data, p)
                finally:
                    if path in {"/api/config", "/api/config/reset", "/api/users/toggle", "/api/stats/clear",
                                "/api/backup/import", "/api/system-update", "/api/service"} or data.get("reset_usage"):
                        p.stats.invalidate()
        return self._authenticated(path, method, data, p)

    def _authenticated(self, path, method, data, p):
        if path == "/api/system-update" and method == "POST":
            if data.get("action") not in ("update", "migrate") or data.get("confirm") is not True:
                return self.send_json({"error": "Подтвердите действие"}, 422)
            try:
                state = start_system_update(p, data["action"] == "migrate", str(data.get("tag", "")))
                append_audit(p, "system_update", self._client_ip(), f"{data.get('action')} {data.get('tag', '')}".strip())
                return self.send_json(state, 202)
            except ValueError as exc:
                return self.send_json({"error": str(exc)}, 422)
        if system_busy(p):
            return self.send_json({"error": "Дождитесь завершения обновления"}, 409)
        if path == "/api/config" and method == "PUT":
            raw = data.get("raw")
            if raw is None:
                raw = dump_yaml(data.get("config") or {})
            elif not isinstance(raw, str):
                return self.send_json({"error": "raw должен быть строкой"}, 400)
            do_restart = bool(data.get("restart"))
            ip = self._client_ip()
            return self._apply_config(
                raw,
                do_restart,
                prune=True, rename=data.get("rename"),
                after_commit=lambda: append_audit(p, "config_save", ip, "restart" if do_restart else "no-restart"),
            )

        if path == "/api/config/reset" and method == "POST":
            preset = str(data.get("preset") or "basic").strip().lower()
            try:
                new_cfg = build_default_hy_config(p, preset=preset)
            except ValueError as e:
                return self.send_json({"error": str(e)}, 422)
            raw = dump_yaml(new_cfg)
            ip = self._client_ip()

            def _sync_after_reset(res):
                sync_panel_cert_pin(p, (new_cfg.get("tls") or {}).get("cert", ""), save=False)
                res["panel"] = public_panel(p)

            return self._apply_config(
                raw,
                bool(data.get("restart")),
                extra={"config": new_cfg, "preset": preset},
                on_success=_sync_after_reset,
                after_commit=lambda: append_audit(p, "config_reset", ip, f"preset={preset}"),
            )

        if path == "/api/test" and method == "POST":
            res = test_hy_connection(p)
            return self.send_json(res, 409 if res.get("busy") else 200)

        if path == "/api/kick" and method == "POST":
            user = str(data.get("user") or "").strip()
            if not user:
                return self.send_json({"error": "Укажите пользователя"}, 400)
            res = stats_kick(p, user)
            if res.get("ok"):
                append_audit(p, "user_kick", self._client_ip(), user)
            return self.send_json(res, 200 if res.get("ok") else 502)

        if path == "/api/users/meta" and method == "POST":
            try:
                users = update_user_meta(p, str(data.get("user") or ""), data)
                return self.send_json({"ok": True, "users": users})
            except ValueError as e:
                return self.send_json({"error": str(e)}, 422)

        if path == "/api/users/toggle" and method == "POST":
            target_u = str(data.get("user") or "").strip()
            want_dis = bool(data.get("disabled"))
            ip = self._client_ip()
            try:
                new_cfg, raw, commit_cb = prepare_user_toggle(p, target_u, want_dis)
            except ValueError as e:
                return self.send_json({"error": str(e)}, 422)
            restart = True if "restart" not in data else bool(data.get("restart"))

            def after_toggle():
                if want_dis:
                    stats_kick(p, target_u)
                append_audit(p, "user_disable" if want_dis else "user_enable", ip, target_u)

            return self._apply_config(raw, restart, extra={"config": new_cfg}, on_success=commit_cb,
                                      after_commit=after_toggle)

        if path == "/api/alerts" and method == "POST":
            try:
                return self.send_json({"ok": True, "alerts": update_alerts(p, data)})
            except ValueError as e:
                return self.send_json({"error": str(e)}, 422)

        if path == "/api/alerts/test" and method == "POST":
            try:
                send_telegram_alert(p, f"Hy2 Panel: тестовое уведомление (v{VERSION})")
                return self.send_json({"ok": True})
            except ValueError as e:
                return self.send_json({"error": str(e)}, 422)
            except RuntimeError as e:
                return self.send_json({"error": str(e)}, 502)

        if path == "/api/backup/export" and method == "POST":
            try:
                bak = export_encrypted_backup(p, str(data.get("passphrase") or ""))
                append_audit(p, "backup_export", self._client_ip())
                return self.send_json(bak)
            except ValueError as e:
                return self.send_json({"error": str(e)}, 422)
            except RuntimeError as e:
                return self.send_json({"error": str(e)}, 500)

        if path == "/api/backup/import" and method == "POST":
            ip = self._client_ip()
            try:
                payload = decrypt_backup_envelope(
                    str(data.get("content") or ""), str(data.get("passphrase") or "")
                )
            except ValueError as e:
                return self.send_json({"error": str(e)}, 422)
            except RuntimeError as e:
                return self.send_json({"error": str(e)}, 500)
            raw = payload["config_yaml"]
            pm = payload.get("panel") if isinstance(payload.get("panel"), dict) else {}

            def _restore_meta(res):
                with p._lock:
                    for k in ("public_host", "port_hopping", "sni"):
                        if k in pm and isinstance(pm[k], str):
                            v = pm[k].strip()
                            if k == "public_host" and v and not _valid_public_host(v):
                                continue
                            if k == "port_hopping" and v and not _valid_port_hopping(v):
                                continue
                            if k == "sni" and v and not _valid_cn_or_ip(v):
                                continue
                            p.data[k] = v
                    if isinstance(pm.get("users_meta"), dict):
                        p.data["users_meta"] = pm["users_meta"]
                    parsed = yaml.safe_load(raw) or {}
                    if managed_cert(p, (parsed.get("tls") or {}).get("cert")):
                        p.data["pin_sha256"] = ""
                        p.data["insecure"] = False
                    elif not parsed.get("acme") and "pin_sha256" in pm:
                        pin = str(pm["pin_sha256"]).replace(":", "")
                        if not pin or re.fullmatch(r"[a-fA-F0-9]{64}", pin):
                            p.data["pin_sha256"] = pin
                        p.data["insecure"] = pm.get("insecure") is True
                res["panel"] = public_panel(p)
                res["users"] = public_users_meta(p)

            restart = True if "restart" not in data else bool(data.get("restart"))
            return self._apply_config(raw, restart, on_success=_restore_meta,
                                      after_commit=lambda: append_audit(p, "backup_import", ip))

        if path == "/api/stats/clear" and method == "POST":
            names = active_names(_config_snapshot(p)[0])
            _track_invocation(p, _invocation(p))
            res = stats_call(p, "/traffic?clear=1")
            if isinstance(res, dict) and "error" in res:
                return self.send_json(res, 502)
            if not _valid_stats(res, False):
                return self.send_json({"error": "Некорректный ответ API статистики"}, 502)
            if _count_usage(p, names, datetime.now(timezone.utc), res, cleared=True):
                p.save()
            record_traffic_sample(p, tr=res, on={}, cleared=True)
            return self.send_json({"ok": True, "traffic": res})

        if path == "/api/tls/sync" and method == "POST":
            cfg, _, _ = read_hy_config(p)
            if not managed_cert(p, (cfg.get("tls") or {}).get("cert")):
                return self.send_json({"error": "Синхронизация доступна только при использовании сертификата домена"}, 422)
            code, out = run(["systemctl", "start", "--", "hy2-domain-tls.service"], 30)
            return self.send_json({"ok": code == 0, "code": code, "out": out, **service_status(p)}, 200 if code == 0 else 500)

        if path == "/api/preview":
            return self.send_json({"raw": dump_yaml(data.get("config") or {})})

        if path == "/api/service":
            act = data.get("action")
            if act not in ("start", "stop", "restart", "enable", "disable"):
                return self.send_json({"error": "bad action"}, 400)
            svc = p.data["service"]
            if not _valid_unit(svc):
                return self.send_json({"error": "bad service name"}, 400)
            if act in ("start", "restart"):
                cfg, disk_raw, exists = read_hy_config(p)
                if exists and _is_empty_userpass_cfg(cfg):
                    return self.send_json(
                        {"error": "Нельзя запустить Hysteria 2 без активных пользователей — добавьте хотя бы одного пользователя"},
                        422,
                    )
            starting = act == "start" and service_status(p).get("active") != "active"
            if (act == "restart" or starting) and exists and _pending_config(p, disk_raw):
                result = apply_service_config(p, disk_raw, True)
                if "error" in result:
                    return self.send_json(result, 502)
                return self.send_json(result["restart"])
            code, out = run(["systemctl", act, "--", svc], 30)
            time.sleep(0.8)
            status = service_status(p)
            expected = {"start": "active", "restart": "active", "stop": "inactive"}.get(act)
            if code or (expected and status.get("active") != expected):
                return self.send_json({"error": out or "Служба не перешла в ожидаемое состояние",
                                       "code": code, "out": out, **status}, 502)
            if act == "restart" or starting:
                with p._lock:
                    _new_traffic_epoch(p)
                    try:
                        p.save()
                    except OSError:
                        return self.send_json({"error": "Служба запущена, не удалось сохранить состояние счётчиков"}, 500)
            return self.send_json({"code": code, "out": out, **status})

        if path == "/api/panel":
            updates = {}
            if "public_host" in data:
                v = str(data["public_host"]).strip()
                if v and not _valid_public_host(v):
                    return self.send_json({"error": "Некорректный адрес сервера (public_host)"}, 422)
                updates["public_host"] = v
            if "port_hopping" in data:
                v = str(data["port_hopping"]).strip()
                if v and not _valid_port_hopping(v):
                    return self.send_json({"error": "Некорректный диапазон портов (например 20000-50000)"}, 422)
                updates["port_hopping"] = v
            if "sni" in data:
                v = str(data["sni"]).strip()
                if v and not _valid_cn_or_ip(v):
                    return self.send_json({"error": "Некорректный SNI"}, 422)
                updates["sni"] = v
            if "pin_sha256" in data:
                v = str(data["pin_sha256"]).strip()
                if v and not PIN_RE.match(v):
                    return self.send_json({"error": "Некорректный формат pinSHA256"}, 422)
                updates["pin_sha256"] = v
            if "insecure" in data:
                updates["insecure"] = bool(data["insecure"])
            cfg, _, _ = read_hy_config(p)
            if managed_cert(p, (cfg.get("tls") or {}).get("cert")) and (updates.get("insecure") or updates.get("pin_sha256")):
                return self.send_json({"error": "Для сертификата домена оставьте pinSHA256 пустым и insecure выключенным"}, 422)
            with p._lock:
                p.data.update(updates)
                p.save()
            return self.send_json({"ok": True, "panel": public_panel(p)})

        if path == "/api/password":
            if not verify_password(str(data.get("old", "")), p.data["password_hash"]):
                return self.send_json({"error": "Старый пароль неверен"}, 403)
            new = str(data.get("new", ""))
            if len(new) < 8:
                return self.send_json({"error": "Минимум 8 символов"}, 422)
            with p._lock:
                p.data["password_hash"] = hash_password(new)
                p.data["secret"] = secrets.token_hex(32)  # разлогинит все сессии
                p.revoked.clear()
                p.save()
            append_audit(p, "password_change", self._client_ip())
            return self.send_json({"ok": True}, headers={"Set-Cookie": f"hy2s={self._cookie_attrs()}; Max-Age=0"})

        if path == "/api/2fa/setup" and method == "POST":
            with p._lock:
                if str(p.data.get("totp_secret") or "").strip():
                    return self.send_json({"error": "2FA уже включена — сначала отключите текущую"}, 422)
                secret = _generate_totp_secret()
                p._pending_totp = secret
            uri = _totp_uri(secret, "admin", "Hy2 Panel")
            try:
                svg, _ = _qr_svg(uri)
            except ValueError as e:
                return self.send_json({"error": str(e)}, 500)
            return self.send_json({"secret": secret, "uri": uri, "qr_svg": svg})

        if path == "/api/2fa/enable" and method == "POST":
            code = str(data.get("code") or "").strip()
            with p._lock:
                pending = str(p._pending_totp or "").strip()
            if not pending:
                return self.send_json({"error": "Сначала запустите настройку 2FA"}, 422)
            if not _verify_totp(pending, code):
                return self.send_json({"error": "Неверный код подтверждения 2FA"}, 422)
            with p._lock:
                p.data["totp_secret"] = pending
                p._pending_totp = ""
                p.save()
            append_audit(p, "2fa_enable", self._client_ip())
            return self.send_json({"ok": True, "enabled": True})

        if path == "/api/2fa/disable" and method == "POST":
            with p._lock:
                totp_sec = str(p.data.get("totp_secret") or "").strip()
            if not totp_sec:
                return self.send_json({"error": "2FA не включена"}, 422)
            if not verify_password(str(data.get("password") or ""), p.data["password_hash"]):
                return self.send_json({"error": "Неверный пароль"}, 403)
            if not _verify_totp(totp_sec, str(data.get("code") or "")):
                return self.send_json({"error": "Неверный код 2FA"}, 403)
            with p._lock:
                p.data["totp_secret"] = ""
                p._pending_totp = ""
                p.save()
            append_audit(p, "2fa_disable", self._client_ip())
            return self.send_json({"ok": True, "enabled": False})

        if path == "/api/selfsigned":
            try:
                res = gen_selfsigned(
                    p,
                    str(data.get("cn") or "bing.com"),
                    cert_path=str(data.get("cert") or ""),
                    key_path=str(data.get("key") or ""),
                )
            except ValueError as e:
                return self.send_json({"error": str(e)}, 422)
            if "pin_sha256" in res:
                with p._lock:
                    p.data["pin_sha256"] = res["pin_sha256"]
                    p.data["insecure"] = False
                    p.save()
            return self.send_json(res, 200 if "error" not in res else 500)

        if path == "/api/update":
            try:
                with SYSTEM_MUTEX:
                    if system_busy(p):
                        raise ValueError("Дождитесь завершения обновления")
                    res = apply_update(p, tag=str(data.get("tag") or "").strip() or None)
                append_audit(p, "panel_update", self._client_ip(), str(res.get("tag") or ""))
                return self.send_json(res)
            except ValueError as e:
                return self.send_json({"error": str(e)}, 422)
            except RuntimeError as e:
                return self.send_json({"error": str(e)}, 502)

        return self.send_json({"error": "not found"}, 404)


def _valid_date(s: str) -> bool:
    if not isinstance(s, str) or not DATE_RE.match(s):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _user_meta_entry(panel: Panel, user: str) -> dict:
    um = panel.data.setdefault("users_meta", {})
    entry = um.get(user)
    if not isinstance(entry, dict):
        entry = {}
        um[user] = entry
    return entry


def public_users_meta(panel: Panel, now_utc: datetime = None) -> dict:
    """Возвращает метаданные пользователей без disabled_password."""
    today = (now_utc or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
    out = {}
    with panel._lock:
        um = panel.data.get("users_meta") or {}
        if not isinstance(um, dict):
            return out
        for u, m in um.items():
            if not isinstance(m, dict):
                continue
            quota_gb = float(m.get("quota_gb") or 0)
            used_bytes = int(m.get("used_bytes") or 0)
            expires_at = str(m.get("expires_at") or "")
            out[str(u)] = {
                "note": str(m.get("note") or ""),
                "disabled": bool(m.get("disabled")),
                "quota_gb": quota_gb,
                "used_bytes": used_bytes,
                "quota_reset_day": int(m.get("quota_reset_day") or 0),
                "expires_at": expires_at,
                "sub_token": str(m.get("sub_token") or ""),
                "expired": bool(expires_at and _valid_date(expires_at) and expires_at < today),
                "quota_exceeded": bool(quota_gb > 0 and used_bytes >= int(quota_gb * (1024 ** 3))),
            }
    return out


def update_user_meta(panel: Panel, user: str, payload: dict) -> dict:
    if not _is_nonempty_str(user) or len(user.strip()) > 128:
        raise ValueError("Некорректное имя пользователя")
    u = user.strip()
    if payload.get("reset_usage") is True and payload.get("delete") is not True:
        live = stats_call(panel, "/traffic")
    with panel._lock:
        um = panel.data.setdefault("users_meta", {})
        if payload.get("delete") is True:
            um.pop(u, None)
            panel.save()
            return public_users_meta(panel)
        entry = dict(um.get(u) or {})
        if "note" in payload:
            note = str(payload["note"] or "").strip()
            if len(note) > 200:
                raise ValueError("Заметка не должна превышать 200 символов")
            entry["note"] = note
        if "quota_gb" in payload:
            raw_q = payload["quota_gb"]
            try:
                q = float(0 if raw_q in ("", None) else raw_q)
            except (TypeError, ValueError):
                raise ValueError("Лимит трафика должен быть числом")
            if not 0 <= q <= 1_000_000:
                raise ValueError("Лимит трафика должен быть от 0 до 1 000 000 ГБ")
            entry["quota_gb"] = round(q, 3)
        if "quota_reset_day" in payload:
            raw_d = payload["quota_reset_day"]
            try:
                rd = int(0 if raw_d in ("", None) else raw_d)
            except (TypeError, ValueError):
                raise ValueError("День автосброса должен быть целым числом от 0 до 28")
            if not (0 <= rd <= 28):
                raise ValueError("День автосброса должен быть от 0 до 28")
            entry["quota_reset_day"] = rd
        if "expires_at" in payload:
            exp = str(payload["expires_at"] or "").strip()
            if exp and not _valid_date(exp):
                raise ValueError("Срок действия должен быть в формате ГГГГ-ММ-ДД")
            entry["expires_at"] = exp
        if payload.get("reset_usage") is True:
            entry["used_bytes"] = 0
            if _valid_stats(live, False):
                entry.pop("baseline_pending", None)
                row = live.get(u) or {}
                entry["last_live_bytes"] = int(row.get("tx") or 0) + int(row.get("rx") or 0)
            else:
                entry["baseline_pending"] = True
        sub_action = str(payload.get("sub_action") or "").strip().lower()
        if sub_action:
            if sub_action not in ("enable", "rotate", "disable"):
                raise ValueError("Неизвестное действие для подписки")
            if sub_action == "disable":
                entry["sub_token"] = ""
            elif sub_action == "rotate" or not entry.get("sub_token"):
                entry["sub_token"] = secrets.token_urlsafe(24)
        um[u] = entry
        panel.save()
    return public_users_meta(panel)


def find_user_by_sub_token(panel: Panel, token: str):
    if not isinstance(token, str) or not SUB_TOKEN_RE.fullmatch(token):
        return None, None
    with panel._lock:
        um = panel.data.get("users_meta") or {}
        if not isinstance(um, dict):
            return None, None
        for u, m in um.items():
            if not isinstance(m, dict):
                continue
            stored = str(m.get("sub_token") or "")
            if stored and hmac.compare_digest(stored, token):
                return str(u), dict(m)
    return None, None


def _sub_userinfo_header(meta: dict) -> str:
    used = int(meta.get("used_bytes") or 0)
    quota_gb = float(meta.get("quota_gb") or 0)
    total = int(quota_gb * (1024 ** 3)) if quota_gb > 0 else 0
    exp_s = str(meta.get("expires_at") or "")
    exp_ts = 0
    if exp_s and _valid_date(exp_s):
        dt = datetime.strptime(exp_s, "%Y-%m-%d").replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
        exp_ts = int(dt.timestamp())
    return f"upload=0; download={used}; total={total}; expire={exp_ts}"


def prepare_user_toggle(panel: Panel, user: str, disabled: bool):
    """Готовит новый YAML и callback фиксации users_meta для включения/отключения пользователя."""
    if not _is_nonempty_str(user):
        raise ValueError("Укажите пользователя")
    u = user.strip()
    cfg, _, exists = read_hy_config(panel)
    if not exists or not isinstance(cfg, dict):
        raise ValueError("Файл config.yaml ещё не создан")
    auth = cfg.get("auth") if isinstance(cfg.get("auth"), dict) else {}
    if auth.get("type") != "userpass":
        raise ValueError("Отключение пользователей доступно только для auth.type=userpass")
    up = dict(auth.get("userpass") or {})
    with panel._lock:
        meta = dict((panel.data.get("users_meta") or {}).get(u) or {})
    if disabled:
        if u not in up:
            raise ValueError("Пользователь не найден среди активных")
        saved_pw = str(up.pop(u))

        def _commit_disable(res):
            with panel._lock:
                entry = _user_meta_entry(panel, u)
                entry["disabled"] = True
                entry["disabled_password"] = saved_pw

            res["users"] = public_users_meta(panel)

        cfg["auth"]["userpass"] = up
        return cfg, dump_yaml(cfg), _commit_disable

    pw = str(meta.get("disabled_password") or "") or secrets.token_urlsafe(15)
    if u in up:
        raise ValueError("Пользователь уже активен")
    up[u] = pw

    def _commit_enable(res):
        with panel._lock:
            entry = _user_meta_entry(panel, u)
            entry["disabled"] = False
            entry.pop("disabled_password", None)
        res["users"] = public_users_meta(panel)

    cfg["auth"]["userpass"] = up
    return cfg, dump_yaml(cfg), _commit_enable


def _count_usage(panel, up, dt_now, traffic, cleared=False):
    """Count the final sample before a successful /traffic?clear=1 starts a new epoch."""
    ym = dt_now.strftime("%Y-%m")

    changed = False
    with panel._lock:
        um = panel.data.setdefault("users_meta", {})
        for u, m in um.items():
            if not isinstance(m, dict):
                continue
            rd = int(m.get("quota_reset_day") or 0)
            if 1 <= rd <= 28 and dt_now.day >= rd and m.get("last_reset_ym") != ym:
                m["used_bytes"] = 0
                m["baseline_pending"] = True
                m["last_reset_ym"] = ym
                changed = True

    if up:
        tr = traffic if traffic is not None else stats_call(panel, "/traffic")
        if isinstance(tr, dict) and "error" not in tr:
            with panel._lock:
                um = panel.data.setdefault("users_meta", {})
                for u in up:
                    row = tr.get(u, {})
                    if not isinstance(row, dict):
                        continue
                    live = int(row.get("tx") or 0) + int(row.get("rx") or 0)
                    m = um.get(u)
                    if not isinstance(m, dict):
                        if live <= 0:
                            continue
                        m = {}
                        um[u] = m
                    if m.pop("baseline_pending", False):
                        m["last_live_bytes"] = live
                        changed = True
                    last = int(m.get("last_live_bytes") or 0)
                    delta = (live - last) if live >= last else live
                    if delta > 0 or live != last or (cleared and last):
                        m["used_bytes"] = int(m.get("used_bytes") or 0) + max(0, delta)
                        m["last_live_bytes"] = 0 if cleared else live
                        changed = True

    return changed


def enforce_user_limits(panel: Panel, now_utc: datetime = None, restart: bool = True, traffic=None):
    with panel._config_lock:
        return _enforce_user_limits(panel, now_utc, restart, traffic)


def _enforce_user_limits(panel, now_utc, restart, traffic):
    """Обновляет счётчики трафика всех пользователей, выполняет месячный автосброс и отключает нарушителей."""
    cfg, _, exists = _config_snapshot(panel)
    if not exists or not isinstance(cfg, dict):
        return {"disabled": [], "kicked": []}
    auth = cfg.get("auth") if isinstance(cfg.get("auth"), dict) else {}
    if auth.get("type") != "userpass":
        return {"disabled": [], "kicked": []}
    up = auth.get("userpass") or {}
    dt_now = now_utc or datetime.now(timezone.utc)
    today = dt_now.strftime("%Y-%m-%d")
    changed = _count_usage(panel, up, dt_now, traffic)

    violated = []
    with panel._lock:
        um = panel.data.get("users_meta") or {}
        for u in up:
            m = um.get(u)
            if not isinstance(m, dict):
                continue
            exp = str(m.get("expires_at") or "")
            q_gb = float(m.get("quota_gb") or 0)
            used = int(m.get("used_bytes") or 0)
            is_exp = bool(exp and _valid_date(exp) and exp < today)
            is_over = bool(q_gb > 0 and used >= int(q_gb * (1024 ** 3)))
            if is_exp or is_over:
                violated.append(u)

    disabled_list = []
    kicked_list = []
    if violated:
        cfg = copy.deepcopy(cfg)
        up = cfg["auth"]["userpass"]
        saved_pws = {user: str(up.pop(user)) for user in violated}
        cfg["auth"]["userpass"] = up
        def commit_disabled():
            for user, pw in saved_pws.items():
                entry = _user_meta_entry(panel, user)
                entry["disabled"] = True
                entry["disabled_password"] = pw

        result = apply_service_config(panel, dump_yaml(cfg), restart, commit_disabled)
        panel.stats.invalidate()
        if "error" in result:
            append_audit(panel, "quota_apply_failed", "", result["error"])
            return {"disabled": [], "kicked": [], **result}
        changed = False
        disabled_list = violated
        if up and _kick_users(panel, violated).get("ok"):
            kicked_list = list(violated)

    if changed:
        with panel._lock:
            panel.save()
    if disabled_list:
        joined = ", ".join(disabled_list[:10])
        append_audit(panel, "quota_disable", "", joined)
        _notify_event_async(
            panel,
            "notify_quota",
            f"Hy2 Panel: автоматически отключены пользователи (лимит/срок): {joined}",
        )
    return {"disabled": disabled_list, "kicked": kicked_list}


def _backup_kdf(passphrase: str, salt: bytes):
    dk = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, 200_000, dklen=64)
    return dk[:32].hex(), dk[32:]


def export_encrypted_backup(panel: Panel, passphrase: str) -> dict:
    """Создаёт зашифрованный снимок config.yaml и метаданных панели (AES-256-CBC + HMAC-SHA256)."""
    if not isinstance(passphrase, str) or len(passphrase) < 8:
        raise ValueError("Пароль шифрования должен быть не короче 8 символов")
    _, raw, exists = read_hy_config(panel)
    if not exists:
        raise ValueError("Файл config.yaml ещё не создан")
    with panel._lock:
        payload = {
            "version": VERSION,
            "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "config_yaml": raw,
            "panel": {
                "public_host": panel.data.get("public_host", ""),
                "port_hopping": panel.data.get("port_hopping", ""),
                "sni": panel.data.get("sni", ""),
                "pin_sha256": panel.data.get("pin_sha256", ""),
                "insecure": bool(panel.data.get("insecure")),
                "users_meta": json.loads(json.dumps(panel.data.get("users_meta") or {})),
            },
        }
    payload_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    salt = secrets.token_bytes(16)
    enc_pw, mac_key = _backup_kdf(passphrase, salt)
    with tempfile.TemporaryDirectory(prefix="hy2-bak-") as td:
        try:
            os.chmod(td, 0o700)
        except OSError:
            pass
        keyfile = Path(td) / "key"
        _atomic_write(keyfile, enc_pw, 0o600)
        try:
            proc = subprocess.run(
                ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-salt", "-pass", f"file:{keyfile}"],
                input=payload_bytes,
                capture_output=True,
                timeout=15,
            )
        except FileNotFoundError:
            raise RuntimeError("openssl не найден на сервере")
        except subprocess.TimeoutExpired:
            raise RuntimeError("Таймаут шифрования снимка")
        if proc.returncode != 0:
            raise RuntimeError("Ошибка шифрования снимка")
        ct = proc.stdout
    mac = hmac.new(mac_key, b"hy2-backup-v1:" + salt + ct, hashlib.sha256).hexdigest()
    envelope = {
        "v": 1,
        "alg": "aes-256-cbc+hmac-sha256",
        "salt": base64.b64encode(salt).decode("ascii"),
        "ct": base64.b64encode(ct).decode("ascii"),
        "mac": mac,
    }
    return {
        "filename": f"hy2-backup-{time.strftime('%Y%m%d-%H%M%S')}.hy2bak",
        "content": json.dumps(envelope, indent=2) + "\n",
    }


def decrypt_backup_envelope(content: str, passphrase: str) -> dict:
    """Проверяет HMAC и расшифровывает снимок .hy2bak."""
    if not isinstance(passphrase, str) or len(passphrase) < 8:
        raise ValueError("Пароль шифрования должен быть не короче 8 символов")
    try:
        env = json.loads(content)
        if not isinstance(env, dict) or env.get("v") != 1 or env.get("alg") != "aes-256-cbc+hmac-sha256":
            raise ValueError("Неподдерживаемый формат файла резервной копии")
        salt = base64.b64decode(env["salt"], validate=True)
        ct = base64.b64decode(env["ct"], validate=True)
        mac = str(env["mac"]).lower()
    except (ValueError, KeyError, TypeError):
        raise ValueError("Повреждённый файл резервной копии")
    enc_pw, mac_key = _backup_kdf(passphrase, salt)
    expected_mac = hmac.new(mac_key, b"hy2-backup-v1:" + salt + ct, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_mac, mac):
        raise ValueError("Неверный пароль или повреждённый файл резервной копии")
    with tempfile.TemporaryDirectory(prefix="hy2-bak-") as td:
        try:
            os.chmod(td, 0o700)
        except OSError:
            pass
        keyfile = Path(td) / "key"
        _atomic_write(keyfile, enc_pw, 0o600)
        try:
            proc = subprocess.run(
                ["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-salt", "-pass", f"file:{keyfile}"],
                input=ct,
                capture_output=True,
                timeout=15,
            )
        except FileNotFoundError:
            raise RuntimeError("openssl не найден на сервере")
        except subprocess.TimeoutExpired:
            raise RuntimeError("Таймаут расшифровки снимка")
        if proc.returncode != 0:
            raise ValueError("Неверный пароль или повреждённый файл резервной копии")
        try:
            payload = json.loads(proc.stdout.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ValueError("Повреждённые данные внутри резервной копии")
    if not isinstance(payload, dict) or not _is_nonempty_str(payload.get("config_yaml")):
        raise ValueError("В резервной копии отсутствует config_yaml")
    return payload


def public_alerts(panel: Panel) -> dict:
    with panel._lock:
        a = panel.data.get("alerts") or {}
        if not isinstance(a, dict):
            a = {}
        return {
            "enabled": bool(a.get("enabled")),
            "chat_id": str(a.get("chat_id") or ""),
            "has_bot_token": bool(a.get("bot_token")),
            "tls_warn_days": int(a.get("tls_warn_days") or 14),
            "notify_login_lock": bool(a.get("notify_login_lock", True)),
            "notify_quota": bool(a.get("notify_quota", True)),
        }


def update_alerts(panel: Panel, data: dict) -> dict:
    with panel._lock:
        a = panel.data.get("alerts")
        if not isinstance(a, dict):
            a = {
                "enabled": False,
                "bot_token": "",
                "chat_id": "",
                "tls_warn_days": 14,
                "notify_login_lock": True,
                "notify_quota": True,
            }
            panel.data["alerts"] = a
        if data.get("clear_token") is True:
            a["bot_token"] = ""
            a["enabled"] = False
        if "bot_token" in data:
            tok = str(data["bot_token"] or "").strip()
            if tok:
                if not BOT_TOKEN_RE.match(tok):
                    raise ValueError("Некорректный формат Telegram Bot Token")
                a["bot_token"] = tok
        if "chat_id" in data:
            cid = str(data["chat_id"] or "").strip()
            if cid and not CHAT_ID_RE.match(cid):
                raise ValueError("Некорректный Chat ID (ожидается число или @channel)")
            a["chat_id"] = cid
        if "tls_warn_days" in data:
            try:
                days = int(data["tls_warn_days"])
            except (TypeError, ValueError):
                raise ValueError("Порог предупреждения TLS должен быть числом от 1 до 60")
            if not (1 <= days <= 60):
                raise ValueError("Порог предупреждения TLS должен быть от 1 до 60 дней")
            a["tls_warn_days"] = days
        if "notify_login_lock" in data:
            a["notify_login_lock"] = bool(data["notify_login_lock"])
        if "notify_quota" in data:
            a["notify_quota"] = bool(data["notify_quota"])
        if "enabled" in data:
            want = bool(data["enabled"])
            if want and (not a.get("bot_token") or not a.get("chat_id")):
                raise ValueError("Для включения уведомлений укажите Bot Token и Chat ID")
            a["enabled"] = want
        panel.save()
    return public_alerts(panel)


def _notify_event_async(panel: Panel, key: str, text: str, cooldown: float = 0.0):
    """Асинхронно отправляет Telegram-уведомление о событии безопасности/лимитов, если оно включено."""
    with panel._lock:
        a = panel.data.get("alerts") or {}
        if not (a.get("enabled") and a.get("bot_token") and a.get("chat_id") and a.get(key, True)):
            return
        if cooldown > 0:
            ck = f"ev:{key}"
            now = time.monotonic()
            last = panel._alert_sent.get(ck)
            if last is not None and (now - last) < cooldown:
                return
            panel._alert_sent[ck] = now

    def _send():
        try:
            send_telegram_alert(panel, text)
        except Exception:
            pass

    threading.Thread(target=_send, name=f"hy2-alert-{key}", daemon=True).start()


# ───────────────────────── 2FA (TOTP RFC 6238) и аудит ─────────────────────────
_AUDIT_MAX = 150


def _generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _totp_code(secret_b32: str, counter: int) -> str:
    s = re.sub(r"[\s=-]+", "", str(secret_b32 or "")).upper()
    pad = (-len(s)) % 8
    key = base64.b32decode(s + ("=" * pad), casefold=True)
    msg = struct.pack(">Q", int(counter))
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF
    return f"{code_int % 1_000_000:06d}"


def _verify_totp(secret_b32: str, code: str, now_ts: float = None) -> bool:
    c = re.sub(r"[\s-]+", "", str(code or ""))
    if not re.fullmatch(r"\d{6}", c):
        return False
    try:
        step = int((time.time() if now_ts is None else now_ts) // 30)
        matched = False
        for delta in (-1, 0, 1):
            if hmac.compare_digest(_totp_code(secret_b32, step + delta), c):
                matched = True
        return matched
    except Exception:
        return False


def _totp_uri(secret_b32: str, label: str = "admin", issuer: str = "Hy2 Panel") -> str:
    enc_issuer = urllib.parse.quote(issuer, safe="")
    enc_label = urllib.parse.quote(f"{issuer}:{label}", safe=":")
    return (
        f"otpauth://totp/{enc_label}?secret={secret_b32}"
        f"&issuer={enc_issuer}&algorithm=SHA1&digits=6&period=30"
    )


def _audit_path(panel: Panel) -> Path:
    return panel.dir / "audit.json"


def append_audit(panel: Panel, action: str, ip: str = "", detail: str = ""):
    """Добавляет событие в журнал аудита (<data>/audit.json, newest-first, max 150)."""
    entry = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "action": str(action or "")[:48],
        "ip": str(ip or "")[:64],
        "detail": str(detail or "")[:160],
    }
    try:
        with panel._lock:
            ap = _audit_path(panel)
            items = []
            if ap.is_file():
                try:
                    loaded = json.loads(ap.read_text("utf-8"))
                    if isinstance(loaded, list):
                        items = loaded
                except (OSError, ValueError):
                    items = []
            items.insert(0, entry)
            if len(items) > _AUDIT_MAX:
                items = items[:_AUDIT_MAX]
            _atomic_write(ap, json.dumps(items, ensure_ascii=False, separators=(",", ":")), 0o600)
    except OSError:
        pass


def get_audit_log(panel: Panel, limit: int = 50) -> list:
    n = max(1, min(int(limit or 50), _AUDIT_MAX))
    with panel._lock:
        ap = _audit_path(panel)
        if not ap.is_file():
            return []
        try:
            loaded = json.loads(ap.read_text("utf-8"))
            if isinstance(loaded, list):
                return loaded[:n]
        except (OSError, ValueError):
            pass
    return []


def send_telegram_alert(panel: Panel, text: str) -> dict:
    with panel._lock:
        a = panel.data.get("alerts") or {}
        tok = str(a.get("bot_token") or "").strip()
        cid = str(a.get("chat_id") or "").strip()
    if not tok or not cid:
        raise ValueError("Укажите Bot Token и Chat ID")
    url = f"https://api.telegram.org/bot{tok}/sendMessage"
    body = json.dumps({
        "chat_id": cid,
        "text": str(text)[:3500],
        "disable_web_page_preview": True,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            res = json.loads(r.read().decode("utf-8") or "{}")
            if not res.get("ok"):
                raise RuntimeError("Telegram API отклонил сообщение")
            return {"ok": True}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Ошибка Telegram API: HTTP {e.code}")
    except (urllib.error.URLError, OSError, ValueError):
        raise RuntimeError("Не удалось отправить уведомление в Telegram")


def check_health_alerts(panel: Panel, now_mono: float = None) -> list:
    """Проверяет службу Hysteria, срок TLS и таймер синхронизации, отправляя уведомления с cooldown 12 ч."""
    with panel._lock:
        a = panel.data.get("alerts") or {}
        if not (a.get("enabled") and a.get("bot_token") and a.get("chat_id")):
            return []
        warn_days = int(a.get("tls_warn_days") or 14)
    now = time.monotonic() if now_mono is None else now_mono
    cooldown = 43200.0
    st = service_status(panel)
    active_alerts = {}
    if st.get("active") not in ("active", "unknown"):
        active_alerts["svc_down"] = f"Hy2 Panel: служба Hysteria не активна ({st.get('active')})"
    tls = st.get("tls") or {}
    if tls.get("days_left") is not None and tls["days_left"] <= warn_days:
        active_alerts["tls_expiring"] = f"Hy2 Panel: сертификат TLS истекает через {tls['days_left']} дн. ({tls.get('expires_at') or '?'})"
    if tls.get("mode") == "domain" and tls.get("timer") and tls["timer"] != "active":
        active_alerts["tls_timer_down"] = f"Hy2 Panel: таймер hy2-domain-tls.timer не активен ({tls['timer']})"
    sent = []
    with panel._lock:
        for k in list(panel._alert_sent.keys()):
            if k not in active_alerts:
                panel._alert_sent.pop(k, None)
    for k, msg in active_alerts.items():
        with panel._lock:
            last = panel._alert_sent.get(k)
            if last is not None and (now - last) < cooldown:
                continue
        try:
            send_telegram_alert(panel, msg)
            with panel._lock:
                panel._alert_sent[k] = now
            sent.append(k)
        except Exception:
            pass
    return sent


_HISTORY_BUCKET_SEC = 300
_HISTORY_MAX_BUCKETS = 8640  # 30 дней с шагом 5 минут
_HISTORY_RANGES = {
    "24h": (24, 3600),
    "7d": (28, 21600),
    "30d": (30, 86400),
}


def _history_path(panel: Panel) -> Path:
    return panel.dir / "traffic-history.json"


def _load_history(panel: Panel) -> dict:
    hp = _history_path(panel)
    if hp.is_file():
        try:
            doc = json.loads(hp.read_text("utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("buckets"), list):
                return doc
        except (OSError, ValueError):
            pass
    return {"has_last": False, "last_tx": 0, "last_rx": 0, "buckets": []}


def _save_history(panel: Panel, doc: dict):
    _atomic_write(_history_path(panel), json.dumps(doc, separators=(",", ":")), 0o600)


def record_traffic_sample(panel: Panel, tr: dict = None, on: dict = None, now_ts: float = None, cleared=False) -> bool:
    """Сохраняет 5-минутную дельту общего трафика и пиковый онлайн в traffic-history.json."""
    if tr is None:
        tr = stats_call(panel, "/traffic")
    if not isinstance(tr, dict) or "error" in tr:
        return False
    if on is None:
        on = stats_call(panel, "/online")
    online_cnt = 0
    if isinstance(on, dict) and "error" not in on:
        online_cnt = sum(1 for v in on.values() if isinstance(v, (int, float)) and v > 0)
    live_tx = sum(max(0, int(v.get("tx") or 0)) for v in tr.values() if isinstance(v, dict))
    live_rx = sum(max(0, int(v.get("rx") or 0)) for v in tr.values() if isinstance(v, dict))
    ts = int(time.time() if now_ts is None else now_ts)
    b_ts = (ts // _HISTORY_BUCKET_SEC) * _HISTORY_BUCKET_SEC
    with panel._lock:
        doc = _load_history(panel)
        has_last = bool(doc.get("has_last"))
        epoch = panel.data.get("traffic_epoch")
        reset = epoch != doc.get("epoch")
        doc["epoch"] = epoch
        last_tx = 0 if reset else int(doc.get("last_tx") or 0)
        last_rx = 0 if reset else int(doc.get("last_rx") or 0)
        if not has_last:
            tx_d, rx_d = 0, 0
        else:
            tx_d = (live_tx - last_tx) if live_tx >= last_tx else live_tx
            rx_d = (live_rx - last_rx) if live_rx >= last_rx else live_rx
        doc["has_last"] = True
        doc["last_tx"] = 0 if cleared else live_tx
        doc["last_rx"] = 0 if cleared else live_rx
        buckets = doc.setdefault("buckets", [])
        if buckets and isinstance(buckets[-1], list) and int(buckets[-1][0]) == b_ts:
            buckets[-1][1] = int(buckets[-1][1]) + tx_d
            buckets[-1][2] = int(buckets[-1][2]) + rx_d
            buckets[-1][3] = max(int(buckets[-1][3]), online_cnt)
        else:
            buckets.append([b_ts, tx_d, rx_d, online_cnt])
        if len(buckets) > _HISTORY_MAX_BUCKETS:
            doc["buckets"] = buckets[-_HISTORY_MAX_BUCKETS:]
        _save_history(panel, doc)
    return True


def get_traffic_history(panel: Panel, range_key: str = "24h", now_ts: float = None) -> dict:
    """Агрегирует 5-минутные корзины трафика в ряд для SVG-графика."""
    rk = (range_key or "24h").strip().lower()
    if rk not in _HISTORY_RANGES:
        raise ValueError("Неизвестный диапазон (допустимо: 24h, 7d, 30d)")
    count, step = _HISTORY_RANGES[rk]
    ts = int(time.time() if now_ts is None else now_ts)
    end_b = (ts // step) * step
    start_b = end_b - (count - 1) * step
    points = [{"ts": start_b + i * step, "tx": 0, "rx": 0, "online": 0} for i in range(count)]
    with panel._lock:
        doc = _load_history(panel)
        buckets = list(doc.get("buckets") or [])
    for row in buckets:
        if not isinstance(row, list) or len(row) < 4:
            continue
        b_ts, tx_v, rx_v, on_v = int(row[0]), int(row[1]), int(row[2]), int(row[3])
        if b_ts < start_b:
            continue
        idx = (b_ts - start_b) // step
        if 0 <= idx < count:
            points[idx]["tx"] += max(0, tx_v)
            points[idx]["rx"] += max(0, rx_v)
            points[idx]["online"] = max(points[idx]["online"], max(0, on_v))
    return {
        "range": rk,
        "step_sec": step,
        "points": points,
        "total_tx": sum(pt["tx"] for pt in points),
        "total_rx": sum(pt["rx"] for pt in points),
        "peak_online": max((pt["online"] for pt in points), default=0),
    }


def system_health(panel: Panel) -> dict:
    """Возвращает нагрузку CPU, использование RAM, аптайм ОС и статус Caddy/таймера."""
    load_1 = load_5 = load_15 = None
    ram_total_mb = ram_used_mb = ram_pct = None
    uptime_sec = None
    try:
        parts = Path("/proc/loadavg").read_text("utf-8").split()
        if len(parts) >= 3:
            load_1, load_5, load_15 = float(parts[0]), float(parts[1]), float(parts[2])
    except (OSError, ValueError):
        pass
    try:
        mem = {}
        for line in Path("/proc/meminfo").read_text("utf-8").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                toks = v.strip().split()
                if toks and toks[0].isdigit():
                    mem[k.strip()] = int(toks[0])
        total_kb = mem.get("MemTotal")
        avail_kb = mem.get("MemAvailable")
        if avail_kb is None and total_kb:
            avail_kb = mem.get("MemFree", 0) + mem.get("Buffers", 0) + mem.get("Cached", 0)
        if total_kb and avail_kb is not None and total_kb > 0:
            used_kb = max(0, total_kb - avail_kb)
            ram_total_mb = round(total_kb / 1024)
            ram_used_mb = round(used_kb / 1024)
            ram_pct = min(100, round(used_kb * 100 / total_kb))
    except (OSError, ValueError):
        pass
    try:
        parts = Path("/proc/uptime").read_text("utf-8").split()
        if parts:
            uptime_sec = int(float(parts[0]))
    except (OSError, ValueError):
        pass
    code_c, out_c = run(["systemctl", "is-active", "--", "caddy.service"], 5)
    caddy_state = out_c.splitlines()[0].strip() if (out_c and code_c != 127) else "unknown"
    code_t, out_t = run(["systemctl", "is-active", "--", "hy2-domain-tls.timer"], 5)
    timer_state = out_t.splitlines()[0].strip() if (out_t and code_t != 127) else "unknown"
    return {
        "cpu_cores": os.cpu_count() or 1,
        "load_1": load_1,
        "load_5": load_5,
        "load_15": load_15,
        "ram_total_mb": ram_total_mb,
        "ram_used_mb": ram_used_mb,
        "ram_pct": ram_pct,
        "uptime_sec": uptime_sec,
        "caddy": caddy_state,
        "tls_timer": timer_state,
    }


def port_hopping_status(panel: Panel) -> dict:
    """Читает текущее состояние правил Port Hopping (nftables/iptables) без их изменения."""
    mport = str(panel.data.get("port_hopping") or "").strip()
    cfg, _, _ = read_hy_config(panel)
    target_port = _listen_port(str((cfg or {}).get("listen") or ":443")) or 443
    backend = "none"
    active = False
    rules = ""
    rng = (mport or "20000-50000").replace(" ", "")
    parts = rng.split(",")
    code, output = run(["nft", "-n", "list", "table", "inet", "hy2_port_hop"], 5)
    if code == 0:
        backend, rules = "nftables", output[:1000]
        matches = re.findall(r"udp\s+dport\s+([\d-]+)\s+(?:counter packets \d+ bytes \d+ )?redirect to :(\d+)\b", output)
        active = "hook prerouting" in output and all((part, str(target_port)) in matches for part in parts)
    if not active:
        code, output = run(["iptables", "-t", "nat", "-S", "HY2_PORT_HOP"], 5)
        if code == 0:
            backend, rules = "iptables", output[:1000]
            matches = re.findall(r"-p udp\b[^\n]*?--dport ([\d:]+) -j REDIRECT --to-ports (\d+)\b", output)
            active = all((part.replace("-", ":"), str(target_port)) in matches for part in parts)
            if active:
                active = run(["iptables", "-t", "nat", "-C", "PREROUTING", "-j", "HY2_PORT_HOP"], 5)[0] == 0
    return {
        "configured_range": mport,
        "target_port": target_port,
        "backend": backend,
        "active": active,
        "rules": rules,
        "apply_cmd": f"sudo ./tools/port-hopping.sh apply {rng} {target_port}",
        "clear_cmd": "sudo ./tools/port-hopping.sh clear",
    }


def monitor_once(panel: Panel):
    with panel._config_lock:
        if system_busy(panel):
            return
    invocation = _invocation(panel)
    if invocation and invocation != panel.data.get("_invocation"):
        panel.stats.invalidate()
    key, snapshot = panel.stats.read(panel)
    stable = not invocation or invocation == _invocation(panel)
    with panel._config_lock:
        if system_busy(panel):
            return
        current = (panel.stats.generation, config_revision(_config_snapshot(panel)[1]))
        # Discard stale counters, but still enforce expiry and previously reached limits.
        if stable and key == current:
            _track_invocation(panel, invocation)
            traffic = snapshot["traffic"]
        else:
            traffic = {"error": "stale"}
        try:
            record_traffic_sample(panel, tr=traffic, on=snapshot["online"])
        except (OSError, ValueError, TypeError) as exc:
            print("traffic history:", type(exc).__name__, file=sys.stderr)
        try:
            enforce_user_limits(panel, traffic=traffic)
        except Exception as exc:
            print("limit watcher:", type(exc).__name__, file=sys.stderr)


def start_limit_watcher(panel: Panel):
    def _loop():
        while True:
            time.sleep(60)
            try:
                monitor_once(panel)
            except Exception as exc:
                print("stats monitor:", type(exc).__name__, file=sys.stderr)
            try:
                if not system_busy(panel):
                    check_health_alerts(panel)
            except Exception as exc:
                print("health monitor:", type(exc).__name__, file=sys.stderr)

    t = threading.Thread(target=_loop, name="hy2-limit-watcher", daemon=True)
    t.start()


def public_panel(p: Panel):
    return {k: p.data.get(k, "") for k in ("config_path", "service", "binary", "public_host", "port_hopping", "sni", "pin_sha256", "insecure")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", default=os.environ.get("HY2_PANEL_LISTEN", "127.0.0.1:8787"))
    ap.add_argument("--data", default=os.environ.get("HY2_PANEL_DATA", "/etc/hy2-panel"))
    ap.add_argument("--config", help="путь к config.yaml Hysteria (переопределяет сохранённый)")
    ap.add_argument("--service", help="имя systemd-службы Hysteria (переопределяет сохранённое)")
    ap.add_argument("--binary", help="путь или имя бинарника Hysteria (переопределяет сохранённое)")
    ap.add_argument("--secure-cookie", action="store_true", help="всегда выставлять флаг Secure на cookie сессии")
    ap.add_argument("--trust-proxy", action="store_true", help="доверять X-Forwarded-For/Proto с loopback-прокси")
    a = ap.parse_args()

    host, _, port = a.listen.rpartition(":")
    srv = PanelHTTPServer((host or "127.0.0.1", int(port)), Handler)
    panel = Panel(Path(a.data))
    changed = False
    if a.config:
        panel.data["config_path"] = a.config
        changed = True
    if a.service:
        if not _valid_unit(a.service):
            sys.exit(f"Некорректное имя службы: {a.service}")
        panel.data["service"] = a.service
        changed = True
    if a.binary:
        panel.data["binary"] = a.binary
        changed = True
    recover_config(panel)
    if changed:
        panel.save()
    panel.secure_cookie = a.secure_cookie
    panel.trust_proxy = a.trust_proxy
    Handler.panel = panel
    start_limit_watcher(panel)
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
