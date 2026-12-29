import contextlib
import io
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch

import server as s


class Stability(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = s.Panel(Path(tmp.name) / "panel")
        self.path = Path(tmp.name) / "config.yaml"
        self.p.data["config_path"] = str(self.path)
        self.cfg = s.build_default_hy_config(self.p)
        self.cfg["auth"]["userpass"] = {"alice": "fixture"}
        self.raw = s.dump_yaml(self.cfg)
        self.path.write_text(self.raw, encoding="utf-8")
        self.h = object.__new__(s.Handler)
        self.h.panel = self.p
        self.h.command = "GET"
        self.h.send_json = lambda body, status=200: (status, body)
        self.h._client_ip = lambda: ""
        for name, result in [("caddy_managed_active", False), ("service_group", None)]:
            guard = patch.object(s, name, return_value=result)
            guard.start()
            self.addCleanup(guard.stop)

    def save(self, names, **kwargs):
        self.cfg["auth"]["userpass"] = names
        return self.h._authenticated("/api/config", "PUT", {"config": self.cfg, **kwargs}, self.p)

    def test_identity(self):
        s.update_user_meta(self.p, "alice", {"note": "old", "sub_action": "enable"})
        old = s.public_users_meta(self.p)["alice"]
        self.assertEqual(self.save({"bob": "fixture"}, rename={"from": "alice", "to": "bob"})[0], 200)
        self.assertEqual(s.public_users_meta(self.p)["bob"], old)
        self.assertEqual(self.save({})[0], 200)
        self.assertEqual(self.save({"bob": "new"})[0], 200)
        self.assertNotIn("bob", s.public_users_meta(self.p))
        self.assertIsNone(s.find_user_by_sub_token(self.p, old["sub_token"])[0])

    def test_rejected_meta_is_atomic(self):
        with self.assertRaises(ValueError):
            s.update_user_meta(self.p, "alice", {"note": "invalid", "quota_gb": -1})
        self.assertNotIn("alice", s.public_users_meta(self.p))

    def test_reset_uses_current_baseline(self):
        live = {"alice": {"tx": 200, "rx": 100}}
        with patch.object(s, "stats_call", return_value=live):
            s.enforce_user_limits(self.p, restart=False)
            s.update_user_meta(self.p, "alice", {"reset_usage": True})
            for expected in [0, 7]:
                live["alice"]["tx"] = 200 + expected
                s.enforce_user_limits(self.p, restart=False)
                self.assertEqual(s.public_users_meta(self.p)["alice"]["used_bytes"], expected)

    @patch.object(s.time, "sleep")
    def test_failed_stop_and_quota_recover(self, _sleep):
        s.update_user_meta(self.p, "alice", {"expires_at": "2020-01-01"})
        with patch.object(s, "service_status", return_value={"active": "active"}), \
             patch.object(s, "run", side_effect=[(1, ""), (0, ""), (0, ""), (0, "")]):
            status, body = self.save({}, restart=True)
            self.assertEqual(status, 500)
            self.assertTrue(body["rolled_back"])
            result = s.enforce_user_limits(self.p, traffic={})
            self.assertIn("error", result)
            self.assertEqual(result["disabled"], [])
            self.assertEqual(result["kicked"], [])
        self.assertFalse(s.public_users_meta(self.p)["alice"]["disabled"])
        self.assertEqual(self.path.read_text("utf-8"), self.raw)

    def test_cache_isolation_and_stale_write(self):
        cfg = s.read_hy_config(self.p)[0]
        cfg.clear()
        self.assertEqual(s.read_hy_config(self.p)[0], self.cfg)
        self.h.headers = {"Content-Type": "application/json"}
        self.h.path = "/api/config"
        self.h.authed = Mock(return_value=True)
        self.h.body = Mock(return_value={"raw": self.raw, "revision": s.config_revision(self.raw)})
        self.path.write_text(self.raw + "# external\n", encoding="utf-8")
        self.assertEqual(self.h.mutate("PUT")[0], 409)
        self.assertIn("# external", self.path.read_text("utf-8"))

    def test_log_privacy(self):
        self.h.requestline = "GET /sub/sample-marker HTTP/1.1"
        with contextlib.redirect_stderr(io.StringIO()) as output:
            self.h.log_request(200)
            self.h.log_message("%s", self.h.requestline)
        self.assertNotIn("sample-marker", output.getvalue())

    def test_missing_manifest(self):
        with patch.object(s.urllib.request, "urlopen", side_effect=urllib.error.HTTPError("", 404, "", {}, None)):
            with self.assertRaises(ValueError):
                s.fetch_release_checksums("v1.7.3")

    def test_empty_rules_and_mismatched_target(self):
        for output in ["table inet hy2_port_hop {}", "hook prerouting; udp dport 20000-50000 redirect to :8443"]:
            with patch.object(s, "run", side_effect=[(0, output), (1, "")]):
                self.assertFalse(s.port_hopping_status(self.p)["active"])

    def test_clear_preserves_final_delta_and_resets_baselines(self):
        def sample(n):
            return {"alice": {"tx": n, "rx": 0}}

        s.enforce_user_limits(self.p, restart=False, traffic=sample(100))
        s.record_traffic_sample(self.p, sample(100), {})
        with patch.object(s, "stats_call", return_value=sample(140)):
            status, body = self.h._authenticated("/api/stats/clear", "POST", {}, self.p)
        self.assertEqual(status, 200)
        self.assertEqual(body["traffic"], sample(140))
        self.assertEqual(s.public_users_meta(self.p)["alice"]["used_bytes"], 140)
        # A new counter may already be larger than the previous one at the next poll.
        s.enforce_user_limits(self.p, restart=False, traffic=sample(200))
        s.record_traffic_sample(self.p, sample(200), {})
        self.assertEqual(s.public_users_meta(self.p)["alice"]["used_bytes"], 340)
        self.assertEqual(s.get_traffic_history(self.p, "24h")["total_tx"], 240)

    def test_clear_failure_does_not_change_baseline(self):
        s.enforce_user_limits(self.p, restart=False, traffic={"alice": {"tx": 100}})
        with patch.object(s, "stats_call", return_value={"error": "offline"}):
            self.assertEqual(self.h._authenticated("/api/stats/clear", "POST", {}, self.p)[0], 502)
        s.enforce_user_limits(self.p, restart=False, traffic={"alice": {"tx": 150}})
        self.assertEqual(s.public_users_meta(self.p)["alice"]["used_bytes"], 150)

    @patch.object(s.time, "sleep")
    def test_manual_service_result_requires_expected_state(self, _sleep):
        for action, code, active, status in (
            ("stop", 0, "active", 502), ("start", 0, "failed", 502),
            ("restart", 1, "active", 502), ("stop", 0, "inactive", 200),
            ("restart", 0, "active", 200), ("enable", 0, "inactive", 200),
        ):
            with self.subTest(action=action, active=active), \
                 patch.object(s, "run", return_value=(code, "")), \
                 patch.object(s, "service_status", return_value={"active": active}):
                result, body = self.h._authenticated("/api/service", "POST", {"action": action}, self.p)
                self.assertEqual(result, status)
                self.assertEqual(body["active"], active)
