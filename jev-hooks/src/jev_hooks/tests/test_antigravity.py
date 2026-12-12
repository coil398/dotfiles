"""Antigravity transcript recovery and Stop I/O with a mocked Jev service."""

import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jev_hooks import antigravity_hook, cli, logbook, policy
from jev_hooks.jev_client import ChoiceAnswer
from jev_hooks.tests.test_state_and_limits import FakeJev, Harness, continue_answers
from jev_hooks.transcript import (
    antigravity_turn_id, load_antigravity_context, load_turn_context, parse_antigravity_lines,
)


def step(index, kind="PLANNER_RESPONSE", source="MODEL", **fields):
    return json.dumps({"step_index": index, "type": kind, "source": source, "status": "DONE", **fields})


def request(index, text, source="USER_EXPLICIT"):
    return step(index, "USER_INPUT", source, content=f"<USER_REQUEST>\n{text}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>metadata")


def shell(index, command="make test"):
    return step(index, tool_calls=[{"name": "run_command", "args": {"CommandLine": command}}])


def continuation(index):
    return step(index, "SYSTEM_MESSAGE", "SYSTEM", content="Stop hook feedback: [jev-stop-guard] continue")


class AntigravityTranscriptTests(unittest.TestCase):
    def test_uses_current_turn_and_keeps_final_text_across_empty_steps(self):
        lines = [
            request(0, "Earlier work"),
            shell(1, "old command"),
            continuation(2),
            step(3, "CHECKPOINT", "SYSTEM"),
            request(4, "Fix and test it"),
            step(5, tool_calls=[
                {"name": "run_command", "args": {"CommandLine": "make test"}},
                {"name": "edit_file", "args": {"Path": "/work/code.py"}},
                {"name": "read_file", "args": {"Path": "/work/log"}},
            ]),
            step(6, "GENERIC", exit_code=1, content="Test failed"),
            step(7, "GENERIC", exit_code=0),
            step(8, "GENERIC", content="Encountered error reading file"),
            step(9, content="Still testing … 進めてよいですか？", truncated_fields=["content"]),
            shell(10),
            step(11, content="  "),
            step(12, thinking="No visible text"),
            request(13, "Internal context", source="SYSTEM"),
        ]
        ctx = parse_antigravity_lines(lines, 2)
        self.assertTrue(ctx.found_turn_start)
        self.assertTrue(ctx.compaction_seen)
        self.assertEqual([(message.text, message.in_current_turn) for message in ctx.user_messages],
                         [("Earlier work", False), ("Fix and test it", True)])
        self.assertEqual(ctx.last_assistant_text, "Still testing … 進めてよいですか？")
        self.assertEqual(ctx.assistant_messages_in_turn, 1)
        self.assertEqual(ctx.hook_prompts_in_turn, 0)
        self.assertFalse(ctx.user_message_after_last_assistant)
        self.assertEqual(ctx.files_changed, ["/work/code.py"])
        self.assertEqual([(rec.kind, rec.ok) for rec in ctx.tool_records],
                         [("shell", False), ("patch", True), ("tool", False), ("shell", None)])
        self.assertEqual(ctx.tool_records[0].summary, "make test")
        self.assertEqual(ctx.tool_records[2].failure_head, "Encountered error reading file")

    def test_uses_last_continuation_and_detects_user_steering(self):
        lines = [
            request(0, "Build it"), step(1, content="May I build it?"), shell(2),
            continuation(3), shell(4), step(5, "GENERIC", exit_code=0),
            continuation(6), shell(7), step(8, content="The build is running."),
            request(9, "Stop the build"), shell(10),
        ]
        ctx = parse_antigravity_lines(lines, turn_id="step:0")
        self.assertEqual(ctx.hook_prompts_in_turn, 2)
        self.assertEqual([rec.after_last_continuation for rec in ctx.tool_records], [False, False, True, True])
        self.assertEqual(ctx.records_since_last_continuation, 2)
        self.assertTrue(ctx.user_message_after_last_assistant)
        self.assertTrue(all(message.in_current_turn for message in ctx.user_messages))
        current = parse_antigravity_lines(lines, turn_id="step:9")
        self.assertIsNone(current.last_assistant_text)
        self.assertFalse(current.user_message_after_last_assistant)

    def test_recovers_truncated_requests_and_retains_tail_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Harness(tmp).transcript("agy", [
                request(0, "Earlier scope"), request(1, "Current scope", source=None),
                step(2, "CHECKPOINT", "SYSTEM", content="x" * 48_000),
                continuation(3), shell(4), step(5, "GENERIC", exit_code=0),
                step(6, content="I can run more checks."), request(7, "Ignore me", source="SYSTEM"),
            ])
            self.assertEqual(antigravity_turn_id(path, 1500), "step:1")
            for ctx in (load_turn_context(path, "step:1", 1500, 2),
                        load_antigravity_context(path, 1500, max_user_messages=2)):
                self.assertTrue(ctx.window_truncated)
                self.assertTrue(ctx.found_turn_start)
                self.assertEqual([message.text for message in ctx.user_messages], ["Earlier scope", "Current scope"])
                self.assertEqual(ctx.last_assistant_text, "I can run more checks.")
                self.assertEqual(ctx.hook_prompts_in_turn, 1)
                self.assertEqual(ctx.records_since_last_continuation, 1)
                self.assertIs(ctx.tool_records[0].ok, True)

    def test_turn_id_hashes_explicit_request_without_step_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Harness(tmp).transcript("agy", [
                request(None, "Hash this request"), request(2, "   "), request(3, "Internal", source="SYSTEM"),
            ])
            digest = hashlib.sha256(b"Hash this request").hexdigest()[:16]
            self.assertEqual(antigravity_turn_id(path, 10_000), f"input:{digest}")
            self.assertEqual(antigravity_turn_id(str(Path(tmp) / "missing.jsonl"), 10_000), "")


class AntigravityStopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.h = Harness(tmp.name)
        self.h.env["JEV_HOOKS_CONFIG"] = str(Path(tmp.name) / "config.json")
        self.lines = [request(0, "Fix and verify the importer"), step(1, content="進めてよいですか？")]
        self.path = self.h.transcript("agy", self.lines)

    def payload(self, **fields):
        return {
            "conversationId": "agy", "hookEventName": "Stop", "transcriptPath": self.path,
            "terminationReason": "NO_TOOL_CALL", "fullyIdle": True, "executionNum": 0,
            "continuationActive": False, "workspacePaths": [str(self.h.tmp)], "modelName": "test-model",
            **fields,
        }

    def run_payload(self, *, ask_fn=None, **fields):
        output = io.StringIO()
        ask = self.h.jev if ask_fn is None else ask_fn
        code = antigravity_hook.run_hook(io.StringIO(json.dumps(self.payload(**fields))), output, self.h.env, ask_fn=ask)
        self.assertEqual(code, 0)
        return output.getvalue()

    def test_maps_turn_workspace_and_continuation_flags(self):
        mapped = antigravity_hook.to_codex_payload(self.payload(executionNum=1), self.h.cfg)
        self.assertEqual(mapped, {
            "session_id": "agy", "turn_id": "step:0", "transcript_path": self.path,
            "cwd": str(self.h.tmp), "hook_event_name": "Stop", "_runtime": "antigravity",
            "model": "test-model", "permission_mode": "default", "stop_hook_active": True,
        })
        mapped = antigravity_hook.to_codex_payload(
            self.payload(cwd="/override", transcriptPath=None, lastUserInput="Fallback", continuationActive=True),
            self.h.cfg,
        )
        digest = hashlib.sha256(b"Fallback").hexdigest()[:16]
        self.assertEqual((mapped["cwd"], mapped["turn_id"], mapped["stop_hook_active"]),
                         ("/override", f"input:{digest}", True))
        mapped = antigravity_hook.to_codex_payload(self.payload(transcriptPath=None), self.h.cfg)
        self.assertEqual(mapped["turn_id"], "agy")
        self.assertFalse(mapped["stop_hook_active"])

    def test_shared_continuation_verdicts_use_only_protojson_fields(self):
        cases = [
            (policy.CONTINUE_WORK, "work_remaining", None, None),
            (policy.CONTINUE_VERIFY, "verification_remaining", None, None),
            (policy.CONTINUE_OFFERED, "complete", "offered_action", "asks_to_run_proposed"),
            (policy.CONTINUE_RETRY, "work_remaining", "gave_up", "gave_up_early"),
        ]
        for verdict, remaining, question, choice in cases:
            with self.subTest(verdict=verdict):
                answers = continue_answers(remaining)
                if question:
                    answers[question] = ChoiceAnswer(choice=choice, probabilities={choice: 1.0}, confidence=1.0)
                ask = FakeJev(answers)
                output = self.run_payload(ask_fn=ask, conversationId=verdict)
                self.assertEqual(json.loads(output), {"decision": "continue", "reason": policy.REASON_TEXT[verdict]})
                self.assertEqual(ask.calls, 1)
                self.assertEqual(ask.states[0]["conversation"]["agent_final_message"], "進めてよいですか？")

    def test_skips_background_error_and_non_normal_termination(self):
        endings = ("ERROR", "USER_CANCELED", "MAX_INVOCATIONS", "MAX_FORCED_INVOCATIONS",
                   "MAX_TOKEN_BUDGET_EXCEEDED", "TERMINAL_STEP_TYPE", "TERMINAL_CUSTOM_HOOK", "INJECTED_RESPONSE")
        cases = [({"fullyIdle": False}, "BACKGROUND_TASKS_PENDING"), ({"error": "Failed"}, "ERROR_STOP")]
        cases += [({"terminationReason": reason}, f"TERMINATION_{reason}") for reason in endings]
        with patch("jev_hooks.antigravity_hook.antigravity_turn_id") as read_turn:
            for fields, reason in cases:
                with self.subTest(reason=reason):
                    self.assertEqual(self.run_payload(**fields), "{}")
                    record, = logbook.tail(self.h.cfg.state_path(), 1, cwd=self.h.tmp)
                    self.assertEqual((record["runtime"], record["reason_code"], record["action"]),
                                     ("antigravity", reason, "allow"))
            read_turn.assert_not_called()
        self.assertEqual(self.h.jev.calls, 0)

    def test_allow_observe_and_off_emit_empty_json(self):
        ask = FakeJev(continue_answers("complete"))
        self.assertEqual(self.run_payload(ask_fn=ask), "{}")
        self.assertEqual(ask.calls, 1)
        self.h.env["JEV_HOOKS_MODE"] = "observe"
        self.assertEqual(self.run_payload(conversationId="observe"), "{}")
        self.assertEqual(self.h.jev.calls, 1)
        self.h.env["JEV_HOOKS_MODE"] = "off"
        self.assertEqual(self.run_payload(conversationId="off"), "{}")
        self.assertEqual(self.h.jev.calls, 1)
        records = logbook.tail(self.h.cfg.state_path(), 10)
        self.assertEqual([rec["action"] for rec in records if "action" in rec], ["allow", "observe"])

    def test_continuation_without_tools_since_last_prompt_allows_stop(self):
        self.assertEqual(json.loads(self.run_payload())["decision"], "continue")
        progressed = self.lines + [
            continuation(2), shell(3), step(4, "GENERIC", exit_code=0), step(5, content="Please confirm again."),
        ]
        self.h.transcript("agy", progressed)
        self.assertEqual(json.loads(self.run_payload(executionNum=1))["decision"], "continue")
        self.h.transcript("agy", progressed + [continuation(6), step(7, content="Still waiting.")])
        self.h.env["JEV_HOOKS_MAX_CONTINUATIONS"] = "3"
        self.assertEqual(self.run_payload(executionNum=2), "{}")
        self.assertEqual(self.h.jev.calls, 2)
        record, = logbook.tail(self.h.cfg.state_path(), 1)
        self.assertEqual(record["reason_code"], "NO_PROGRESS")

    def test_cli_routes_stop_and_adapter_fails_open_on_exception(self):
        output = io.StringIO()
        with (
            patch("jev_hooks.antigravity_hook.codex_hook.evaluate", side_effect=RuntimeError) as evaluate,
            patch("jev_hooks.antigravity_hook.load_config", return_value=self.h.cfg),
            patch("sys.stdin", io.StringIO(json.dumps(self.payload()))),
            patch("sys.stdout", output),
            self.assertLogs("jev_hooks.antigravity_hook", level="WARNING"),
        ):
            self.assertEqual(cli.hook_main("antigravity", []), 0)
        evaluate.assert_called_once()
        self.assertEqual(output.getvalue(), "{}")
