#!/usr/bin/env python3
"""Isolated quota checks using fake CLIs and a private cooldown state."""

import json
import os
import re
import runpy
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "quota-status.py"
MODULE = runpy.run_path(str(SCRIPT))
PROVIDERS = ("google_gemini", "google_claude", "codex", "claude_code")
FUTURE = "2099-01-02T03:00:00+00:00"
AGY = """
import os
import sys
import time
from pathlib import Path

assert sys.argv[1:] == ["-p", "/usage", "--output-format", "json"]
assert os.environ["AGY_CLI_DISABLE_AUTO_UPDATE"] == "1"
with Path(os.environ["FAKE_AGY_CALLS"]).open("a") as stream:
    stream.write("agy\\n")
mode = os.environ.get("FAKE_AGY_MODE")
if mode == "hang":
    time.sleep(60)
if mode == "exit":
    print("Authorization: Bearer fake-agy-secret", file=sys.stderr)
    sys.exit(7)
print(os.environ["FAKE_AGY_REPLY"])
"""
CODEX = """
import json
import os
import signal
import sys
import time
from pathlib import Path

assert sys.argv[1:] == ["app-server", "--disable", "multi_agent", "--disable", "multi_agent_v2"]
mode = os.environ.get("FAKE_CODEX_MODE")
if mode == "ignore_term":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
Path(os.environ["FAKE_CODEX_PID"]).write_text(str(os.getpid()))

assert json.loads(sys.stdin.readline()) == {
    "id": 1, "jsonrpc": "2.0", "method": "initialize",
    "params": {"clientInfo": {"name": "quota-status", "version": "1.0"}},
}
if mode == "init_hang":
    print('{"id":1,', end="", flush=True)
    time.sleep(60)
print('{"id": 1, "result": {}}', flush=True)
if mode == "eof":
    sys.exit(0)
assert json.loads(sys.stdin.readline()) == {"jsonrpc": "2.0", "method": "initialized", "params": {}}
assert json.loads(sys.stdin.readline()) == {
    "id": 2, "jsonrpc": "2.0", "method": "account/rateLimits/read", "params": {},
}
if mode == "query_hang":
    time.sleep(60)
print('{"method": "account/rateLimits/updated", "params": {}}', flush=True)
if mode == "rpc_error":
    print('{"id":2,"error":{"code":-32603,"message":"token=fake-rpc-secret"}}', flush=True)
else:
    print(json.dumps({"id": 2, "result": json.loads(os.environ["FAKE_CODEX_REPLY"])}), flush=True)
time.sleep(60)
"""


def google_reply():
    return {"command": {"data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.4,
             "reset_time": "2099-01-02T02:00:00Z"},
            {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.9,
             "reset_time": "2099-01-01T20:00:00Z"},
        ]},
        {"name": "Claude and GPT models", "buckets": [
            {"id": "3p-weekly", "window": "weekly", "remaining_fraction": 0.0,
             "reset_time": "2099-01-02T04:00:00+09:00"},
            {"id": "3p-5h", "window": "5h", "remaining_fraction": -0.1,
             "reset_time": "2099-01-01T21:00:00Z"},
            {"id": "available", "window": "daily", "remaining_fraction": 1.0,
             "reset_time": "2099-01-03T00:00:00Z"},
        ]},
    ]}}}


def codex_reply():
    return {
        "ordinaryUsageAllowed": True,
        "accountId": "raw-account-id",
        "rateLimits": {
            "primary": {"usedPercent": 20, "windowDurationMins": 300, "resetsAt": 1893456000},
            "secondary": {"usedPercent": 30, "windowDurationMins": 10080, "resetsAt": 1893466000},
            "rateLimitReachedType": None,
            "spendControlReached": False,
            "planType": "pro",
            "credits": {"hasCredits": True, "unlimited": False, "balance": "raw-credit-balance"},
        },
    }


class QuotaStatusTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="quota-status-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.state = self.root / "private" / "cooldowns.json"
        self.agy_calls = self.root / "agy-calls"
        self.codex_pid = self.root / "codex-pid"
        self.env = {
            **os.environ,
            "AI_QUOTA_AGY_BIN": str(self.fake_cli("agy", AGY)),
            "AI_QUOTA_CODEX_BIN": str(self.fake_cli("codex", CODEX)),
            "AI_QUOTA_STATE_FILE": str(self.state),
            "FAKE_AGY_CALLS": str(self.agy_calls),
            "FAKE_CODEX_PID": str(self.codex_pid),
            "FAKE_AGY_REPLY": json.dumps(google_reply()),
            "FAKE_CODEX_REPLY": json.dumps(codex_reply()),
            "FAKE_AGY_MODE": "",
            "FAKE_CODEX_MODE": "",
            "TZ": "UTC",
        }

    def fake_cli(self, name, code):
        script = self.root / name
        if os.name == "nt":
            script = script.with_suffix(".py")
            script.write_text(code, encoding="utf-8")
            launcher = script.with_suffix(".cmd")
            launcher.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
            return launcher
        script.write_text(f"#!{sys.executable}\n{code}", encoding="utf-8")
        script.chmod(0o755)
        return script

    def invoke(self, *args, exit_code=0, env=None):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=self.root, env=self.env if env is None else env,
            capture_output=True, text=True, timeout=12,
        )
        self.assertEqual(result.returncode, exit_code, result.stderr)
        data = json.loads(result.stdout) if exit_code == 0 else None
        return data, result.stderr

    def statuses(self, *args):
        data, logs = self.invoke("check", *args)
        self.assertIsInstance(data["elapsed_ms"], int)
        self.assertIsNotNone(datetime.fromisoformat(data["checked_at"]).tzinfo)
        return data["providers"], logs

    def record(self, provider, *args):
        return self.invoke("record-exhausted", "--provider", provider, *args)

    def assert_codex_reaped(self):
        if os.name == "posix":
            pid = int(self.codex_pid.read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_google_alias_shares_one_call_and_finds_latest_exhausted_reset(self):
        data, logs = self.invoke("--providers", "google,google_gemini", "--pretty")
        self.assertEqual(list(data["providers"]), ["google_gemini", "google_claude"])
        self.assertEqual(self.agy_calls.read_text().splitlines(), ["agy"])
        gemini, claude = (data["providers"][provider] for provider in data["providers"])
        self.assertEqual((gemini["available"], gemini["status"], gemini["min_remaining_fraction"]), (True, "ok", 0.4))
        self.assertEqual(gemini["buckets"][0]["id"], "gemini-weekly")
        self.assertEqual((claude["available"], claude["status"], claude["min_remaining_fraction"]), (False, "exhausted", -0.1))
        self.assertEqual(claude["resets_at"], "2099-01-01T21:00:00Z")
        run_ids = re.findall(r"run_id=([0-9a-f]+)", logs)
        self.assertEqual(len(run_ids), 4)
        self.assertEqual(len(set(run_ids)), 1)
        self.assertRegex(logs, r"^\S+[+-]\d\d:\d\d INFO quota_status start ")
        self.assertIn("count=2 ok=1 exhausted=1 cooldown=0 unknown=0", logs)

    def test_google_unknown_on_nonzero_invalid_json_or_timeout(self):
        for mode, reply, reason in (
            ("exit", "", "agy_exit_7"),
            ("", "not JSON", "agy_invalid_json"),
            ("hang", "", "agy_timeout"),
        ):
            with self.subTest(mode=mode, reason=reason):
                self.env.update(FAKE_AGY_MODE=mode, FAKE_AGY_REPLY=reply)
                providers, logs = self.statuses("--providers", "google", "--timeout", "0.5", "--quiet")
                for provider in providers.values():
                    self.assertEqual(provider, {"available": None, "status": "unknown", "reason": reason})
                self.assertIn("WARNING", logs)
                self.assertNotIn("INFO", logs)
                self.assertNotIn("fake-agy-secret", logs)

    def test_google_invalid_bucket_uses_only_active_cooldown(self):
        self.record("google_gemini", "--resets-at", FUTURE)
        self.record("google_claude", "--resets-at", "2000-01-01T00:00:00Z")
        self.env["FAKE_AGY_REPLY"] = json.dumps({
            "command": {"data": {"groups": [{"name": "Gemini Models", "buckets": []}]}},
        })
        providers, _ = self.statuses("--providers", "google")
        gemini = providers["google_gemini"]
        self.assertEqual((gemini["available"], gemini["status"], gemini["source"]), (False, "cooldown", "cooldown_state"))
        self.assertEqual(gemini["live_probe_error"], "agy_missing_buckets")
        self.assertEqual(providers["google_claude"]["reason"], "agy_missing_group")

    def test_codex_ok_projects_only_quota_fields_and_reaps(self):
        providers, logs = self.statuses("--providers", "codex")
        self.assertEqual(providers["codex"], {
            "available": True, "status": "ok", "source": "codex_app_server",
            "ordinary_usage_allowed": True, "primary_used_percent": 20,
            "secondary_used_percent": 30, "resets_at": None, "plan_type": "pro",
            "has_credits": True, "unlimited_credits": False, "rate_limit_reached_type": None,
        })
        for sensitive in ("raw-account-id", "raw-credit-balance", "accountId", "balance"):
            self.assertNotIn(sensitive, json.dumps(providers) + logs)
        self.assert_codex_reaped()

    def test_codex_exhausted_conditions_and_reset_selection(self):
        for condition, expected in (
            ("ordinary", 1893456000), ("reached", 1893466000), ("spend", 1893466000),
        ):
            with self.subTest(condition=condition):
                reply = codex_reply()
                if condition == "ordinary":
                    reply["ordinaryUsageAllowed"] = False
                    reply["rateLimits"]["primary"]["usedPercent"] = 100
                elif condition == "reached":
                    reply["rateLimits"]["rateLimitReachedType"] = "usage_limit"
                    for window in ("primary", "secondary"):
                        reply["rateLimits"][window]["usedPercent"] = 100
                else:
                    reply["rateLimits"]["spendControlReached"] = True
                self.env["FAKE_CODEX_REPLY"] = json.dumps(reply)
                providers, _ = self.statuses("--providers", "codex")
                codex = providers["codex"]
                self.assertEqual((codex["available"], codex["status"]), (False, "exhausted"))
                self.assertEqual(datetime.fromisoformat(codex["resets_at"]).timestamp(), expected)
                self.assert_codex_reaped()

    def test_codex_timeout_and_other_rpc_failures(self):
        for mode, reason in (
            ("init_hang", "codex_timeout"), ("query_hang", "codex_timeout"),
            ("rpc_error", "codex_rpc_error_2"), ("eof", "codex_rpc_eof"),
        ):
            with self.subTest(mode=mode):
                self.env["FAKE_CODEX_MODE"] = mode
                providers, logs = self.statuses("--providers", "codex", "--timeout", "0.5")
                self.assertEqual(providers["codex"], {
                    "available": None, "status": "unknown", "reason": reason,
                })
                self.assertNotIn("fake-rpc-secret", logs)
                self.assert_codex_reaped()

    @unittest.skipUnless(os.name == "posix", "SIGTERM handling is POSIX-specific")
    def test_codex_kills_server_that_ignores_terminate(self):
        self.env["FAKE_CODEX_MODE"] = "ignore_term"
        start = time.monotonic()
        providers, _ = self.statuses("--providers", "codex")
        self.assertEqual(providers["codex"]["status"], "ok")
        self.assertLess(time.monotonic() - start, 8)
        self.assert_codex_reaped()

    def test_codex_unexpected_limits_use_cooldown_and_missing_binary_is_unknown(self):
        self.record("codex", "--resets-at", FUTURE)
        self.env["FAKE_CODEX_REPLY"] = "{}"
        providers, _ = self.statuses("--providers", "codex")
        codex = providers["codex"]
        self.assertEqual((codex["available"], codex["status"], codex["source"]), (False, "cooldown", "cooldown_state"))
        self.assertEqual(codex["live_probe_error"], "codex_unexpected_limits")
        self.invoke("clear", "--provider", "codex")
        self.env["AI_QUOTA_CODEX_BIN"] = str(self.root / "missing")
        providers, _ = self.statuses("--providers", "codex")
        self.assertEqual(providers["codex"]["reason"], "codex_not_found")

    def test_claude_record_check_expiry_and_clear(self):
        entry, _ = self.record("claude_code", "--resets-at", FUTURE, "--reason", "five hour limit")
        providers, _ = self.statuses("--providers", "claude_code")
        self.assertEqual(providers["claude_code"], {
            "available": False, "status": "cooldown", "source": "cooldown_state",
            "resets_at": FUTURE, "recorded_at": entry["recorded_at"], "reason": "five hour limit",
        })
        check = MODULE["check"]
        args = MODULE["parse_args"](["check", "--providers", "claude_code", "--state-file", str(self.state)])
        clock = Mock(wraps=datetime)
        clock.now.return_value = datetime.fromisoformat(FUTURE)
        with patch.dict(check.__globals__, datetime=clock):
            expired = check(args, "test-run", time.monotonic())
        self.assertEqual(expired["providers"]["claude_code"], {
            "available": True, "status": "ok", "source": "cooldown_state",
        })
        self.record("google_claude", "--resets-at", FUTURE)
        self.assertEqual(self.invoke("clear", "--provider", "claude_code")[0], {"cleared": ["claude_code"]})
        self.assertEqual(self.invoke("clear", "--provider", "claude_code")[0], {"cleared": []})
        self.assertEqual(self.invoke("clear", "--all")[0], {"cleared": ["google_claude"]})
        self.assertEqual(json.loads(self.state.read_text())["cooldowns"], {})

    def test_reset_message_formats_with_fixed_clock(self):
        now = datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc)
        claude_message = "You've hit your 5-hour limit · resets 4:50am (Asia/Tokyo)"
        for message, expected in (
            (claude_message, "2026-12-06T04:50:00+09:00"),
            ("resets 4pm (UTC)", "2026-12-05T16:00:00+00:00"),
            ("resets 4:50 pm (UTC)", "2026-12-05T16:50:00+00:00"),
            ("resets 16:50 (Asia/Tokyo)", "2026-12-05T16:50:00+09:00"),
            ("resets 4am (America/Los_Angeles)", "2026-12-05T04:00:00-08:00"),
            ("resets Dec 8, 3:30am (UTC)", "2026-12-08T03:30:00+00:00"),
            ("resets Dec 8, 3pm (Asia/Tokyo)", "2026-12-08T15:00:00+09:00"),
            ("resets Jan 2, 14:00 (Asia/Tokyo)", "2027-01-02T14:00:00+09:00"),
            ("resets Dec 4, 11pm (UTC)", "2026-12-04T23:00:00+00:00"),
            ("resets 2026-12-05T04:50:00+09:00", "2026-12-05T04:50:00+09:00"),
            ("resets 2026-12-05T19:50:00Z", "2026-12-05T19:50:00+00:00"),
            ("resets 2026-12-05T19:50:00 (Asia/Tokyo)", "2026-12-05T19:50:00+09:00"),
        ):
            with self.subTest(message=message):
                self.assertEqual(MODULE["message_reset"](message, now).isoformat(), expected)
        earlier = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
        self.assertEqual(MODULE["message_reset"](claude_message, earlier).isoformat(), "2026-12-05T04:50:00+09:00")
        later = datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc)
        dated = MODULE["message_reset"]("resets Dec 8, 3:30pm (Asia/Tokyo)", later)
        self.assertEqual(dated.isoformat(), "2027-12-08T15:30:00+09:00")

    def test_message_source_explicit_override_and_ttl_fallback(self):
        entry, _ = self.record("claude_code", "--message", "resets 2080-12-05T19:50:00Z")
        self.assertEqual((entry["source"], entry["resets_at"]), ("message", "2080-12-05T19:50:00+00:00"))
        entry, _ = self.record("claude_code", "--message", "resets 2080-12-05T19:50:00Z",
                               "--resets-at", "2099-01-02T03:00:00")
        self.assertEqual(entry["source"], "explicit")
        self.assertEqual(datetime.fromisoformat(entry["resets_at"]).replace(tzinfo=None), datetime(2099, 1, 2, 3))
        entry, logs = self.record("claude_code", "--message", "unparseable", "--ttl-minutes", "0.5", "--quiet")
        self.assertEqual(entry["source"], "fallback_ttl")
        self.assertEqual(
            datetime.fromisoformat(entry["resets_at"]) - datetime.fromisoformat(entry["recorded_at"]),
            timedelta(seconds=30),
        )
        self.assertIn("WARNING quota_status reset_fallback", logs)

    def test_atomic_state_replace_modes_and_corrupt_recovery(self):
        entry, _ = self.record("claude_code", "--resets-at", FUTURE)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(self.state.parent.stat().st_mode), 0o700)
        original = self.state.read_bytes()
        replace = os.replace

        def observe_replace(source, destination):
            self.assertEqual(Path(source).parent, self.state.parent)
            self.assertEqual(destination, self.state)
            self.assertEqual(self.state.read_bytes(), original)
            self.assertEqual(json.loads(Path(source).read_text())["version"], 1)
            replace(source, destination)

        with patch.object(os, "replace", side_effect=observe_replace) as publish:
            MODULE["write_state"](self.state, {})
        publish.assert_called_once()
        self.state.write_text("{bad json: password=private-value", encoding="utf-8")
        providers, logs = self.statuses("--providers", "claude_code")
        self.assertEqual(providers["claude_code"]["status"], "ok")
        self.assertIn("state_corrupt", logs)
        self.assertNotIn("private-value", logs)
        _, logs = self.record("claude_code", "--resets-at", entry["resets_at"])
        self.assertIn("reason=invalid_json writing=True", logs)
        self.assertIn("claude_code", json.loads(self.state.read_text())["cooldowns"])

    @unittest.skipUnless(os.name == "posix", "symlink fixture requires symlink privileges")
    def test_refuses_symlink_without_changing_target(self):
        self.state.parent.mkdir()
        target = self.root / "target"
        target.write_text("preserve")
        self.state.symlink_to(target)
        _, logs = self.invoke("record-exhausted", "--provider", "claude_code", exit_code=1)
        self.assertIn("reason=symlink", logs)
        self.assertTrue(self.state.is_symlink())
        self.assertEqual(target.read_text(), "preserve")

    def test_redaction_in_logs_state_and_json(self):
        state_path = self.root / "private" / "authorization-fake-path-value"
        record, logs = self.record(
            "claude_code", "--state-file", str(state_path),
            "--message", "token=fake-message-value resets 2099-01-02T03:00:00Z",
            "--reason", 'Authorization: Bearer "fake-reason-value"',
        )
        outputs = json.dumps(record) + logs + state_path.read_text()
        for value in ("fake-message-value", "fake-reason-value", "fake-path-value"):
            self.assertNotIn(value, outputs)
        self.assertEqual(record["reason"], "[redacted]")
        self.assertIn('state_file="[redacted]"', logs)
        self.assertFalse(self.state.exists())

    def test_check_default_providers_and_argument_errors(self):
        data, _ = self.invoke("--quiet")
        self.assertEqual(tuple(data["providers"]), PROVIDERS)
        for args in (
            ("check", "--providers", "bad"),
            ("check", "--timeout", "nan"),
            ("check", "--timeout", "0"),
            ("record-exhausted", "--provider", "codex", "--ttl-minutes", "-1"),
            ("record-exhausted", "--provider", "codex", "--resets-at", "tomorrow"),
            ("clear",),
            ("clear", "--all", "--provider", "codex"),
        ):
            with self.subTest(args=args):
                self.invoke(*args, exit_code=2)

    def test_concurrent_records_preserve_each_provider(self):
        processes = [
            subprocess.Popen(
                [sys.executable, str(SCRIPT), "record-exhausted", "--provider", provider, "--resets-at", FUTURE],
                cwd=self.root, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            for provider in PROVIDERS
        ]
        try:
            for process in processes:
                _, logs = process.communicate(timeout=12)
                self.assertEqual(process.returncode, 0, logs)
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        self.assertEqual(set(json.loads(self.state.read_text())["cooldowns"]), set(PROVIDERS))


if __name__ == "__main__":
    unittest.main()
