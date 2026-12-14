from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jev_hooks import guards, runtime
from jev_hooks.config import load_config


class RuntimeAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = {"HOME": self.temp.name, "JEV_HOOKS_MODE": "on", "TYPESAFE_API_KEY": "test-key"}

    def tearDown(self):
        self.temp.cleanup()

    def test_codex_hook_specific_output_uses_documented_event_and_context_fields(self):
        with patch("jev_hooks.runtime.guards.advise_event", return_value="Research before asking."):
            result = runtime.evaluate_event("codex", {"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion"}, self.env)
        self.assertEqual(
            result,
            {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "Research before asking."}},
        )

    def _permission(self, command, tool_name="Bash", env=None):
        payload = {"hook_event_name": "PermissionRequest", "tool_name": tool_name, "tool_input": {"command": command}, "cwd": self.temp.name}
        return runtime.evaluate_event("claude", payload, env or self.env)

    def test_permission_request_denies_compound_bash_with_split_instruction(self):
        for command in ("cd a && ls", "for f in *; do echo $f; done", "echo $(date)", "cat <<EOF\nx\nEOF"):
            result = self._permission(command)
            decision = result["hookSpecificOutput"]["decision"]
            self.assertEqual(result["hookSpecificOutput"]["hookEventName"], "PermissionRequest", command)
            self.assertEqual(decision["behavior"], "deny", command)
            self.assertIn("分解", decision["message"])

    def test_permission_request_uses_common_decision_for_single_commands_and_other_tools(self):
        no_key = {"HOME": self.temp.name, "JEV_HOOKS_MODE": "on"}
        self.assertEqual(self._permission("ls", env=no_key)["hookSpecificOutput"]["decision"]["behavior"], "allow")
        denied = self._permission("rm -rf " + str(Path(self.temp.name) / "x"), env=no_key)
        self.assertEqual(denied["hookSpecificOutput"]["decision"]["behavior"], "deny")
        self.assertIn("残りの作業を続け", denied["hookSpecificOutput"]["decision"]["message"])
        write = runtime.evaluate_event("claude", {
            "hook_event_name": "PermissionRequest", "tool_name": "Write",
            "tool_input": {"file_path": str(Path(self.temp.name) / "written.txt"), "content": "x"},
            "cwd": self.temp.name,
        }, no_key)
        self.assertEqual(write["hookSpecificOutput"]["decision"]["behavior"], "allow")
        self.assertEqual(self._permission("cd a && ls", env={**no_key, "JEV_HOOKS_MODE": "off"}), {})
        self.assertEqual(self._permission("cd a && ls", env={**no_key, "JEV_HOOKS_MODE": "observe"}), {})
        self.assertEqual(self._permission("cd a && ls", env={**self.env, "JEV_HOOKS_MODE": "off"}), {})
        self.assertEqual(self._permission("cd a && ls", env={**self.env, "JEV_HOOKS_MODE": "observe"}), {})

    def test_observe_mode_always_emits_empty_object(self):
        observe = {**self.env, "JEV_HOOKS_MODE": "observe"}
        with patch("jev_hooks.runtime.guards.advise_event", return_value="A useful check remains."):
            result = runtime.evaluate_event("codex", {"hook_event_name": "PostToolUse", "tool_name": "exec_command"}, observe)
        self.assertEqual(result, {})


    def test_cursor_posttool_uses_documented_snake_case_context_and_pretool_advice_is_absent(self):
        with patch("jev_hooks.runtime.guards.advise_event", return_value="Check the relevant tests.") as guard:
            result = runtime.evaluate_event("cursor", {"hook_event_name": "postToolUse", "tool_name": "Shell"}, self.env)
            self.assertEqual(result, {"additional_context": "Check the relevant tests."})
            guard.assert_called_once()
            guard.reset_mock()
            denied = runtime.evaluate_event("cursor", {"hook_event_name": "preToolUse", "tool_name": "Write"}, self.env)
        self.assertEqual(denied, {})
        guard.assert_not_called()

    def test_cursor_stop_and_unknown_event_do_not_emit_context(self):
        with patch("jev_hooks.runtime.guards.advise_event", return_value="Advice") as guard:
            self.assertEqual(runtime.evaluate_event("cursor", {"hook_event_name": "stop"}, self.env), {})
            self.assertEqual(runtime.evaluate_event("cursor", {"hook_event_name": "unknownEvent"}, self.env), {})
        guard.assert_not_called()

    def test_grok_runs_advisory_evaluation_but_ignores_stdout_output(self):
        payload = {"hookEventName": "PreToolUse", "sessionId": "session", "toolName": "Edit", "toolInput": {"patch": "diff"}}
        with patch("jev_hooks.runtime.guards.advise_event", return_value="Do not apply a workaround.") as guard:
            result = runtime.evaluate_event("grok", payload, self.env)
        self.assertEqual(result, {})
        guard.assert_called_once()
        self.assertEqual(guard.call_args.args[1], "PreToolUse")

    def test_grok_posttool_failure_event_is_recognized_and_remains_passive(self):
        state_dir = Path(self.temp.name) / "grok-state"
        env = {**self.env, "JEV_HOOKS_STATE_DIR": str(state_dir)}
        payload = {
            "hookEventName": "PostToolUseFailure",
            "sessionId": "grok-session",
            "toolName": "Bash",
            "toolInput": {"command": "npm test"},
            "errorMessage": "command failed",
        }
        with patch("jev_hooks.service.record_skip"):
            result = runtime.evaluate_event("grok", payload, env)
        self.assertEqual(result, {})
        stored = guards._load_failure(load_config(env), "grok", "grok-session")
        self.assertIsNotNone(stored)

    def test_unknown_event_is_empty_and_does_not_evaluate(self):
        with patch("jev_hooks.runtime.guards.advise_event") as guard:
            result = runtime.evaluate_event("codex", {"hook_event_name": "FutureEvent"}, self.env)
        self.assertEqual(result, {})
        guard.assert_not_called()

    def test_run_hook_is_bounded_and_fail_open(self):
        out = io.StringIO()
        rc = runtime.run_hook("codex", io.StringIO("not-json"), out, self.env)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.getvalue()), {})

        out = io.StringIO()
        oversized = io.StringIO(json.dumps({"hook_event_name": "PreToolUse", "payload": "x" * 25_000}))
        with patch("jev_hooks.runtime.evaluate_event", side_effect=AssertionError("oversized input should be ignored")) as evaluate:
            rc = runtime.run_hook("codex", oversized, out, {**self.env, "JEV_HOOKS_MAX_TRANSCRIPT_BYTES": "10000"})
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.getvalue()), {})
        evaluate.assert_called_once_with("codex", {}, environ={**self.env, "JEV_HOOKS_MAX_TRANSCRIPT_BYTES": "10000"})

        out = io.StringIO()
        with patch("jev_hooks.runtime.guards.advise_event", side_effect=RuntimeError("failure")):
            rc = runtime.run_hook("codex", io.StringIO(json.dumps({"hook_event_name": "PostToolUse", "tool_name": "exec_command"})), out, self.env)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out.getvalue()), {})


if __name__ == "__main__":
    unittest.main()
