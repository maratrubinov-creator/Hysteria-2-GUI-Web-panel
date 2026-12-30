import contextlib
import io
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import Future, ThreadPoolExecutor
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
        self.addCleanup(self.p.stats._pool.shutdown)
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
        for name, result in [("caddy_managed_active", False), ("service_group", None),
                             ("_was_active", True), ("_invocation", None)]:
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

    def test_concurrent_reads_share_one_pair_and_refresh(self):
        started = threading.Barrier(3)
        release = threading.Event()

        def request(_ts, path):
            started.wait(timeout=5)
            release.wait(timeout=5)
            return {"alice": 1 if path == "/online" else {"tx": 70}}

        with patch.object(s, "_stats_request", side_effect=request) as call:
            key, jobs = self.p.stats._begin(self.p)
            try:
                started.wait(timeout=5)
                for _ in range(12):
                    self.assertEqual(self.p.stats._begin(self.p)[1], jobs)
                self.assertEqual(call.call_count, 2)
                self.p.stats.invalidate()
                stale_key, stale = self.p.stats.read(self.p)
                self.assertNotEqual(stale_key, key)
                self.assertIn("error", stale["traffic"])
            finally:
                release.set()
                for job in jobs.values():
                    job.result(timeout=5)
        with patch.object(s, "_stats_request", return_value={}) as poll:
            self.assertEqual(self.p.stats.read(self.p)[1]["traffic"], {})
            self.assertEqual(poll.call_count, 2)

    def test_clear_while_polling_does_not_restore_stale_counters(self):
        entered = threading.Event()
        release = threading.Event()

        def request(_ts, path):
            if path == "/online":
                return {}
            entered.set()
            release.wait(timeout=5)
            return {"alice": {"tx": 90}}

        with patch.object(s, "_stats_request", side_effect=request), ThreadPoolExecutor(1) as pool:
            worker = pool.submit(s.monitor_once, self.p)
            try:
                self.assertTrue(entered.wait(timeout=5))
                self.assertTrue(self.p._config_lock.acquire(timeout=1))
                try:
                    self.h.path = "/api/stats/clear"
                    self.h.headers = {"Content-Type": "application/json"}
                    self.h.authed = Mock(return_value=True)
                    self.h.body = Mock(return_value={})
                    with patch.object(s, "stats_call", return_value={"alice": {"tx": 100}}):
                        self.assertEqual(self.h.mutate("POST")[0], 200)
                finally:
                    self.p._config_lock.release()
            finally:
                release.set()
            worker.result(timeout=5)
        self.assertEqual(s.public_users_meta(self.p)["alice"]["used_bytes"], 100)
        self.assertEqual(s._load_history(self.p)["last_tx"], 0)

    def test_partial_failure_and_recovery(self):
        def request(_ts, path):
            if path == "/online":
                raise TimeoutError()
            return {"alice": {"tx": 123}}

        with patch.object(s, "_stats_request", side_effect=request):
            s.monitor_once(self.p)
        self.assertEqual(s.public_users_meta(self.p)["alice"]["used_bytes"], 123)
        with patch.object(s, "_stats_request", return_value={}):
            self.assertEqual(self.p.stats.read(self.p)[1]["online"], {})

    def test_expiry_runs_even_when_stats_are_offline(self):
        s.update_user_meta(self.p, "alice", {"expires_at": "2020-01-01"})
        with patch.object(s, "_stats_request", side_effect=TimeoutError), \
             patch.object(s, "run", return_value=(0, "")) as run, \
             patch.object(s.time, "sleep"), patch.object(s, "service_status", return_value={"active": "inactive"}):
            s.monitor_once(self.p)
        run.assert_called_once_with(["systemctl", "stop", "--", self.p.data["service"]], 30)
        self.assertTrue(s.public_users_meta(self.p)["alice"]["disabled"])

    def test_invalid_stats(self):
        for data in (None, [], {"a": None}, {"a": {}}, {"a": {"tx": -1}},
                     {"a": {"rx": True}}, {"a": {"tx": "bad"}}):
            self.assertFalse(s._valid_stats(data, False))
        self.assertFalse(s._valid_stats({"a": -1}, True))
        self.assertTrue(s._valid_stats({"a": 0}, True))
        self.assertTrue(s._valid_stats({"a": {"tx": 0, "rx": 42}}, False))

    def test_bulk_expiry_uses_one_kick_request(self):
        self.save({"alice": "a", "bob": "b", "carol": "c"})
        for user in ("alice", "bob"):
            s.update_user_meta(self.p, user, {"expires_at": "2020-01-01"})
        with patch.object(s, "_stats_request", return_value={"ok": True}) as request:
            result = s.enforce_user_limits(self.p, restart=False, traffic={})
        self.assertEqual(result["kicked"], ["alice", "bob"])
        request.assert_called_once()
        self.assertEqual(request.call_args.args[1:], ("/kick", b'["alice", "bob"]'))

    def test_monitor_paused_for_update(self):
        s.save_phase(self.p, "installing", False, "v" + s.VERSION)
        with patch.object(self.p.stats, "read") as read:
            s.monitor_once(self.p)
            read.assert_not_called()

    def test_deadline_preserves_finished_endpoint(self):
        traffic, online = Future(), Future()
        traffic.set_result({"alice": {"tx": 7}})
        jobs = {"traffic": traffic, "online": online}
        key = (self.p.stats.generation, "test")
        with patch.object(self.p.stats, "_begin", return_value=(key, jobs)), \
             patch.object(s, "wait", return_value=({traffic}, {online})) as barrier:
            result = self.p.stats.read(self.p)[1]
        self.assertEqual(barrier.call_args.kwargs["timeout"], 4.5)
        self.assertEqual(result["traffic"]["alice"]["tx"], 7)
        self.assertIn("error", result["online"])

    def test_slow_online_does_not_prevent_new_traffic(self):
        stale = Future()
        self.p.stats._pending["online"] = ((-1, "old"), stale)
        with patch.object(s, "_stats_request", return_value={"alice": {"rx": 8}}) as poll:
            result = self.p.stats.read(self.p)[1]
        self.assertEqual(result["traffic"]["alice"]["rx"], 8)
        self.assertIn("error", result["online"])
        poll.assert_called_once()

    @patch.object(s.time, "sleep")
    def test_multiple_saves_recover_across_panel_restart(self, _sleep):
        s.update_user_meta(self.p, "alice", {"note": "original"})
        for value in ("one", "two"):
            self.assertEqual(self.save({"bob": value})[0], 200)
        panel = s.Panel(self.p.dir)
        self.addCleanup(panel.stats._pool.shutdown)
        self.h.panel = self.p = panel
        with patch.object(s, "run", return_value=(0, "")), patch.object(
            s, "service_status", side_effect=[{"active": "failed"}, {"active": "active"}]
        ):
            status, body = self.save({"bob": "two"}, restart=True)
        self.assertEqual(status, 500)
        self.assertTrue(body["rolled_back"])
        self.assertEqual(self.path.read_text("utf-8"), self.raw)
        saved = s.json.loads(panel.file.read_text("utf-8"))
        self.assertEqual(saved["users_meta"]["alice"]["note"], "original")
        self.assertNotIn("_pending_config", saved)

    @patch.object(s.time, "sleep")
    def test_manual_restart_commits_draft(self, _sleep):
        self.save({"alice": "updated"})
        with patch.object(s, "run", return_value=(0, "")), patch.object(
            s, "service_status", return_value={"active": "active"}
        ):
            self.assertEqual(self.h._authenticated("/api/service", "POST", {"action": "restart"}, self.p)[0], 200)
        self.assertNotIn("_pending_config", self.p.data)

    @patch.object(s.time, "sleep")
    def test_reset_empty_stays_stopped(self, _sleep):
        self.assertEqual(self.save({})[0], 200)
        for preset in ("basic", "recommended"):
            with patch.object(s, "run", return_value=(0, "")) as run, patch.object(
                s, "service_status", return_value={"active": "inactive"}
            ):
                status, result = self.h._authenticated("/api/config/reset", "POST",
                                                       {"preset": preset, "restart": True}, self.p)
            self.assertEqual(status, 200)
            self.assertEqual(result["config"]["auth"]["userpass"], {})
            self.assertEqual(run.call_args.args[0][1], "stop")

    @patch.object(s.time, "sleep")
    def test_restart_counts_larger_first_sample(self, _sleep):
        def sample(n):
            tr = {"alice": {"tx": n}}
            s.enforce_user_limits(self.p, traffic=tr, restart=False)
            s.record_traffic_sample(self.p, tr, {})
        sample(0)
        sample(100)
        with patch.object(s, "run", return_value=(0, "")), patch.object(
            s, "service_status", return_value={"active": "active"}
        ):
            self.h._authenticated("/api/service", "POST", {"action": "restart"}, self.p)
            sample(150)
            self.h._authenticated("/api/service", "POST", {"action": "start"}, self.p)
            sample(160)
        self.assertEqual(self.p.data["users_meta"]["alice"]["used_bytes"], 260)
        self.assertEqual(s.get_traffic_history(self.p, "24h")["total_tx"], 260)

    def test_metadata_write_failure_restores_config(self):
        s.update_user_meta(self.p, "alice", {"expires_at": "2020-01-01"})
        with patch.object(self.p, "save", side_effect=OSError("disk")), patch.object(s, "stats_kick") as kick:
            result = s.enforce_user_limits(self.p, restart=False, traffic={})
            self.assertIn("error", result)
            self.assertEqual(result["disabled"], [])
            code, _ = self.h._authenticated("/api/users/toggle", "POST",
                                             {"user": "alice", "disabled": True, "restart": False}, self.p)
            self.assertEqual(code, 500)
            kick.assert_not_called()
        self.assertEqual(self.path.read_text("utf-8"), self.raw)
        self.assertFalse(s.public_users_meta(self.p)["alice"]["disabled"])
        self.assertNotIn("_pending_config", self.p.data)

    def test_invalid_update_state_checks_worker(self):
        for bad in ("{", "[]", "{}", '{"phase":"installing","time":null}'):
            (self.p.dir / "system-update.json").write_text(bad, "utf-8")
            with patch.object(s, "run", return_value=(0, "")):
                self.assertEqual(self.save({"alice": "new"})[0], 409)
            with patch.object(s, "run", return_value=(3, "")):
                self.assertEqual(self.save({"alice": "new"})[0], 200)
                with patch.object(s, "_stats_request", return_value={}), patch.object(s, "enforce_user_limits") as limits:
                    s.monitor_once(self.p)
                    limits.assert_called_once()

    def test_interrupted_pair_of_writes(self):
        self.p.save()
        # Terminate a separate process exactly between YAML replacement and metadata commit.
        child = """
import os, sys
from pathlib import Path
import server as s
p = s.Panel(Path(sys.argv[1]))
s.service_group = lambda panel: None
cfg = s.read_hy_config(p)[0]
cfg["auth"]["userpass"] = {}
s.apply_service_config(p, s.dump_yaml(cfg), False, lambda: os._exit(73))
"""
        result = subprocess.run([sys.executable, "-c", child, str(self.p.dir)], cwd=s.HERE, timeout=15)
        self.assertEqual(result.returncode, 73)
        self.assertNotEqual(self.path.read_text("utf-8"), self.raw)
        loaded = s.Panel(self.p.dir)
        self.addCleanup(loaded.stats._pool.shutdown)
        s.recover_config(loaded)
        s.recover_config(loaded)
        self.assertEqual(self.path.read_text("utf-8"), self.raw)
        self.assertFalse(loaded.journal.exists())

    def test_external_edit_is_not_overwritten(self):
        with self.assertRaises(SystemExit):
            s.apply_service_config(self.p, self.raw, False, lambda: sys.exit(1))
        self.path.write_text(self.raw + "# external\n", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            s.recover_config(self.p)
        self.assertTrue(self.p.journal.exists())
        self.assertTrue(self.path.read_text("utf-8").endswith("# external\n"))

    def test_commit_marker_survives_interrupted_cleanup(self):
        with patch.object(Path, "unlink", side_effect=OSError("cleanup")):
            self.assertEqual(self.save({"bob": "new"})[0], 200)
        loaded = s.Panel(self.p.dir)
        self.addCleanup(loaded.stats._pool.shutdown)
        s.recover_config(loaded)
        self.assertEqual(s.active_names(s.read_hy_config(loaded)[0]), {"bob"})
        self.assertFalse(loaded.journal.exists())

    def test_invocation_change_outside_panel(self):
        def sample(panel, identifier, value):
            with patch.object(s, "_invocation", return_value=identifier), patch.object(
                s, "_stats_request", side_effect=lambda ts, path: {"alice": {"tx": value}} if path == "/traffic" else {}
            ):
                s.monitor_once(panel)

        sample(self.p, "a"*32, 0)
        sample(self.p, "a"*32, 100)
        reloaded = s.Panel(self.p.dir)
        self.addCleanup(reloaded.stats._pool.shutdown)
        sample(reloaded, "b"*32, 150)
        sample(reloaded, "b"*32, 170)
        sample(reloaded, "c"*32, 10)
        self.assertEqual(s.public_users_meta(reloaded)["alice"]["used_bytes"], 280)
        self.assertEqual(s.get_traffic_history(reloaded, "24h")["total_tx"], 280)

    def test_restart_during_sampling_discards_result(self):
        with patch.object(s, "_invocation", side_effect=["a"*32, "b"*32]), patch.object(
            s, "_stats_request", return_value={"alice": {"tx": 500}}
        ):
            s.monitor_once(self.p)
        self.assertNotIn("alice", self.p.data["users_meta"])
        self.assertEqual(s._load_history(self.p)["last_tx"], 0)

    def test_recovery_retries_only_systemd_start_limit(self):
        self.p.save()
        with patch.object(s.time, "sleep"), patch.object(s, "run", return_value=(0, "")), \
             patch.object(s, "service_status", return_value={"active": "active"}), self.assertRaises(SystemExit):
            s.apply_service_config(self.p, self.raw, True, lambda: sys.exit(1))
        with patch.object(s.time, "sleep"), patch.object(
            s, "run", side_effect=[(1, ""), (0, "exit-code")]
        ) as run, self.assertRaises(RuntimeError):
            s.recover_config(self.p)
        self.assertEqual(run.call_count, 2)
        self.assertTrue(self.p.journal.exists())
        with patch.object(s.time, "sleep") as sleep, patch.object(
            s, "run", side_effect=[(1, ""), (0, "start-limit-hit"), (0, "")]
        ) as run:
            s.recover_config(self.p)
        sleep.assert_any_call(11)
        self.assertEqual(run.call_count, 3)
        self.assertFalse(self.p.journal.exists())
