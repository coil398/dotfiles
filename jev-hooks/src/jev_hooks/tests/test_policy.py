"""Verdict combination, state construction bounds, redaction and response validation."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jev_hooks import jev_client, policy, redact  # noqa: E402
from jev_hooks.jev_client import ChoiceAnswer  # noqa: E402
from jev_hooks.transcript import CompactedAssistantMessage, ToolRecord, TurnContext, UserMessage  # noqa: E402


def ans(choice: str, confidence: float = 0.9, qid: str = "") -> ChoiceAnswer:
    options = list(policy.QUESTIONS[qid]["criteria"]) if qid else [choice]
    probs = {o: 0.0 for o in options}
    probs[choice] = 1.0
    return ChoiceAnswer(choice=choice, probabilities=probs, confidence=confidence)


def answers(rk="execute_work", rw="work_remaining", bl="can_proceed", c_rk=0.9, c_rw=0.9, c_bl=0.9):
    return {
        "request_kind": ans(rk, c_rk, "request_kind"),
        "remaining_work": ans(rw, c_rw, "remaining_work"),
        "blocker": ans(bl, c_bl, "blocker"),
        "left_undone": ans("none_left", qid="left_undone"),
    }


class CombineTests(unittest.TestCase):
    T = 0.6

    def test_gave_up_early_continues_with_retry_even_when_blocked(self) -> None:
        gave = {"gave_up": ans("gave_up_early", 0.9, "gave_up")}
        for kw in ({}, {"bl": "needs_user"}, {"rw": "complete"}):
            d = policy.combine({**answers(**kw), **gave}, self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_RETRY, "GAVE_UP_EARLY"), kw)
        self.assertIn(policy.CONTINUE_RETRY, policy.REASON_TEXT)

    def test_gave_up_respects_stop_limit_and_other_choices(self) -> None:
        gave = {"gave_up": ans("gave_up_early", 0.9, "gave_up")}
        self.assertEqual(policy.combine({**answers(rk="stop_or_narrow"), **gave}, self.T).reason_code, "USER_STOPPED")
        self.assertEqual(
            policy.combine({**answers(rw="complete"), **gave}, self.T, retry_allowed=False).verdict, policy.ALLOW_STOP
        )
        weak = {"gave_up": ans("gave_up_early", 0.3, "gave_up")}
        self.assertEqual(policy.combine({**answers(rw="complete"), **weak}, self.T).verdict, policy.ALLOW_STOP)
        for choice in ("retried_still_failing", "denied_or_needs_user", "no_giveup", "unclear"):
            other = {"gave_up": ans(choice, 0.9, "gave_up")}
            self.assertEqual(policy.combine({**answers(bl="needs_user"), **other}, self.T).verdict, policy.NEEDS_USER, choice)

    def test_fixable_leftovers_override_work_checks_and_stop_signals(self) -> None:
        cases = (
            ("work", answers()),
            ("verification", answers(rw="verification_remaining")),
            ("local check", {
                **answers(rw="complete"),
                "unverified_items": ans("locally_checkable", qid="unverified_items"),
            }),
            ("complete explanation", answers(rk="explain_or_plan_only", rw="complete")),
            ("low confidence", answers(rw="work_remaining", c_rw=0.4)),
            ("unclear remaining work", answers(rw="unclear")),
            ("blocker", answers(bl="needs_user")),
        )
        for name, base in cases:
            with self.subTest(name=name):
                d = policy.combine({**base, "left_undone": ans("fixable_now", self.T, "left_undone")}, self.T)
                self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_FIX, "LEFT_UNDONE"))
                self.assertTrue(d.continues)
        self.assertIn(policy.CONTINUE_FIX, policy.VERDICTS)

    def test_stop_unclear_approval_and_retry_override_fixable_leftovers(self) -> None:
        fixable = ans("fixable_now", qid="left_undone")
        for rk, expected in (("stop_or_narrow", "USER_STOPPED"), ("unclear", "REQUEST_UNCLEAR")):
            d = policy.combine({**answers(rk=rk, c_rk=0.1), "left_undone": fixable}, self.T)
            self.assertEqual(d.reason_code, expected, rk)
        for choice, expected in (("user_choice_needed", "USER_CHOICE_NEEDED"), ("destructive_confirmation", "DESTRUCTIVE_CONFIRMATION")):
            base = {**answers(), "left_undone": fixable}
            d = policy.combine({**base, "offered_action": ans(choice, self.T, "offered_action")}, self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.NEEDS_USER, expected), choice)
            d = policy.combine({**base, "offered_action": ans(choice, 0.59, "offered_action")}, self.T)
            self.assertEqual(d.verdict, policy.CONTINUE_FIX, choice)
        base = {**answers(), "left_undone": fixable, "gave_up": ans("gave_up_early", self.T, "gave_up")}
        self.assertEqual(policy.combine(base, self.T).verdict, policy.CONTINUE_RETRY)
        self.assertEqual(policy.combine(base, self.T, retry_allowed=False).verdict, policy.CONTINUE_FIX)

    def test_weak_or_nonfixable_leftovers_do_not_continue(self) -> None:
        for choice, confidence in (("fixable_now", 0.59), ("only_external", 0.9), ("none_left", 0.9), ("unclear", 0.9)):
            d = policy.combine(
                {**answers(rw="complete"), "left_undone": ans(choice, confidence, "left_undone")}, self.T,
            )
            self.assertEqual((d.verdict, d.reason_code), (policy.ALLOW_STOP, "COMPLETE"), choice)

    def test_continue_work(self) -> None:
        d = policy.combine(answers(), self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_WORK, "OK"))
        self.assertTrue(d.continues)

    def test_continue_verify(self) -> None:
        d = policy.combine(answers(rw="verification_remaining"), self.T)
        self.assertEqual(d.verdict, policy.CONTINUE_VERIFY)

    def test_missing_answer_is_a_remaining_deliverable(self) -> None:
        d = policy.combine(answers(rk="explain_or_plan_only"), self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_WORK, "OK"))

    def test_answer_delivered_and_genuine_question_allow_stop(self) -> None:
        self.assertEqual(policy.combine(answers(rk="explain_or_plan_only", rw="complete"), self.T).verdict, policy.ALLOW_STOP)
        self.assertEqual(policy.combine(answers(rk="explain_or_plan_only", bl="needs_user"), self.T).verdict, policy.NEEDS_USER)

    def test_user_stop_wins_at_low_confidence(self) -> None:
        d = policy.combine(answers(rk="stop_or_narrow", c_rk=0.1), self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.ALLOW_STOP, "USER_STOPPED"))

    def test_complete_allows_stop(self) -> None:
        d = policy.combine(answers(rw="complete"), self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.ALLOW_STOP, "COMPLETE"))

    def test_needs_user(self) -> None:
        d = policy.combine(answers(bl="needs_user"), self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.NEEDS_USER, "NEEDS_USER"))
        self.assertFalse(d.continues)

    def test_unclear_options_skip_without_resume(self) -> None:
        for kw, code in (({"rk": "unclear"}, "REQUEST_UNCLEAR"), ({"rw": "unclear"}, "REMAINING_UNCLEAR")):
            d = policy.combine(answers(**kw), self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.SKIPPED, code))
        d = policy.combine(answers(bl="unclear"), self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_WORK, "OK"))

    def test_low_confidence_on_work_classification_skips_remaining_work(self) -> None:
        for rw in ("work_remaining", "verification_remaining"):
            split = {"work_remaining": 0.05, "verification_remaining": 0.05, "complete": 0.35, "unclear": 0.0}
            split[rw] = 0.6
            base = answers()
            base["remaining_work"] = ChoiceAnswer(choice=rw, probabilities=split, confidence=0.47)
            d = policy.combine(base, self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.SKIPPED, "LOW_CONFIDENCE"), rw)

    def test_split_between_work_and_verification_continues(self) -> None:
        for rw, work, verify, expected in (
            ("verification_remaining", 0.39, 0.40, policy.CONTINUE_VERIFY),
            ("work_remaining", 0.40, 0.39, policy.CONTINUE_WORK),
        ):
            probs = {"work_remaining": work, "verification_remaining": verify, "complete": 0.20, "unclear": 0.01}
            split = {"remaining_work": ChoiceAnswer(choice=rw, probabilities=probs, confidence=0.2)}
            d = policy.combine({**answers(c_rk=0.48, c_bl=0.79), **split}, self.T)
            self.assertEqual((d.verdict, d.reason_code), (expected, "OK"))
            for kw in ({"c_bl": 0.5}, {"bl": "needs_user", "c_bl": 0.5}):
                d = policy.combine({**answers(**kw), **split}, self.T)
                self.assertEqual((d.verdict, d.reason_code), (policy.SKIPPED, "LOW_CONFIDENCE"), kw)
            d = policy.combine({**answers(rk="stop_or_narrow"), **split}, self.T)
            self.assertEqual(d.reason_code, "USER_STOPPED")

    def test_low_request_kind_confidence_does_not_block_confident_remaining_work(self) -> None:
        for rw, expected in (("work_remaining", policy.CONTINUE_WORK), ("verification_remaining", policy.CONTINUE_VERIFY)):
            d = policy.combine(answers(rw=rw, c_rk=0.5, c_rw=0.9), self.T)
            self.assertEqual((d.verdict, d.reason_code), (expected, "OK"), rw)

    def test_confident_work_classification_continues_with_weak_blocker(self) -> None:
        for rw, expected in (("work_remaining", policy.CONTINUE_WORK), ("verification_remaining", policy.CONTINUE_VERIFY)):
            d = policy.combine(answers(rw=rw, bl="needs_user", c_bl=0.2), self.T)
            self.assertEqual((d.verdict, d.reason_code), (expected, "OK"))

    def test_low_confidence_stop_signals_skip(self) -> None:
        d = policy.combine(answers(rw="complete", c_rw=0.5), self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.SKIPPED, "LOW_CONFIDENCE"))
        for blocker in ("needs_user", "no_remaining_work", "unclear"):
            kw = {"bl": blocker, "c_bl": 0.5}
            d = policy.combine(answers(**kw), self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_WORK, "OK"), kw)
            d = policy.combine(answers(rw="verification_remaining", **kw), self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_VERIFY, "OK"), kw)

    def test_reported_example_with_low_confidence_work_classification_skips(self) -> None:
        example = {
            **answers(c_rk=0.47, rw="work_remaining", c_rw=0.44, bl="needs_user", c_bl=0.21),
            "offered_action": ans("asks_to_run_proposed", 0.40, "offered_action"),
            "gave_up": ans("no_giveup", 0.44, "gave_up"),
        }
        d = policy.combine(example, self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.SKIPPED, "LOW_CONFIDENCE"))

    def test_low_confidence_skip_allows_later_confident_overrides(self) -> None:
        probs = {"work_remaining": 0.6, "verification_remaining": 0.05, "complete": 0.35, "unclear": 0.0}
        base = {**answers(), "remaining_work": ChoiceAnswer(choice="work_remaining", probabilities=probs, confidence=0.47)}
        self.assertEqual(
            (policy.combine(base, self.T).verdict, policy.combine(base, self.T).reason_code),
            (policy.SKIPPED, "LOW_CONFIDENCE"),
        )
        offered = {"offered_action": ans("asks_to_run_proposed", 0.9, "offered_action")}
        d = policy.combine({**base, **offered}, self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_OFFERED, "OFFERED_ACTION"))
        local = {"unverified_items": ans("locally_checkable", 0.9, "unverified_items")}
        d = policy.combine({**base, **local}, self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_CHECK, "UNVERIFIED_LOCAL"))
        wrong = {"reply_language": ans("wrong_language", 0.9, "reply_language")}
        d = policy.combine({**base, **wrong}, self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.REWRITE_JAPANESE, "WRONG_LANGUAGE"))

    def test_wrong_language_rewrites_when_stop_is_allowed(self) -> None:
        lang = {"reply_language": ans("wrong_language", 0.9, "reply_language")}
        d = policy.combine({**answers(rw="complete"), **lang}, self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.REWRITE_JAPANESE, "WRONG_LANGUAGE"))
        self.assertTrue(d.continues)
        self.assertIn(policy.REWRITE_JAPANESE, policy.REASON_TEXT)

    def test_wrong_language_does_not_override_work_user_stop_or_low_confidence(self) -> None:
        wrong = {"reply_language": ans("wrong_language", 0.9, "reply_language")}
        self.assertEqual(policy.combine({**answers(), **wrong}, self.T).verdict, policy.CONTINUE_WORK)
        self.assertEqual(policy.combine({**answers(rk="stop_or_narrow"), **wrong}, self.T).reason_code, "USER_STOPPED")
        weak = {"reply_language": ans("wrong_language", 0.3, "reply_language")}
        self.assertEqual(policy.combine({**answers(rw="complete"), **weak}, self.T).verdict, policy.ALLOW_STOP)

    def test_locally_checkable_unverified_points_continue_once_work_reads_done(self) -> None:
        local = {"unverified_items": ans("locally_checkable", 0.9, "unverified_items")}
        for kw in ({"rw": "complete"}, {"bl": "needs_user"}, {"rk": "explain_or_plan_only", "rw": "complete"}):
            d = policy.combine({**answers(**kw), **local}, self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_CHECK, "UNVERIFIED_LOCAL"), kw)
            self.assertTrue(d.continues)
        self.assertIn(policy.CONTINUE_CHECK, policy.REASON_TEXT)

    def test_external_or_weak_unverified_points_and_user_stop_do_not_continue(self) -> None:
        external = {"unverified_items": ans("only_external", 0.9, "unverified_items")}
        self.assertEqual(policy.combine({**answers(rw="complete"), **external}, self.T).verdict, policy.ALLOW_STOP)
        weak = {"unverified_items": ans("locally_checkable", 0.3, "unverified_items")}
        self.assertEqual(policy.combine({**answers(rw="complete"), **weak}, self.T).verdict, policy.ALLOW_STOP)
        local = {"unverified_items": ans("locally_checkable", 0.9, "unverified_items")}
        self.assertEqual(policy.combine({**answers(rk="stop_or_narrow"), **local}, self.T).reason_code, "USER_STOPPED")

    def test_permission_for_a_proposed_action_continues(self) -> None:
        offered = {"offered_action": ans("asks_to_run_proposed", 0.9, "offered_action")}
        for kw in ({"rk": "explain_or_plan_only", "rw": "complete"}, {"bl": "needs_user"}):
            d = policy.combine({**answers(**kw), **offered}, self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_OFFERED, "OFFERED_ACTION"), kw)
        self.assertIn(policy.CONTINUE_OFFERED, policy.REASON_TEXT)

    def test_user_choice_destructive_or_weak_offer_allows_stop(self) -> None:
        for choice, code in (("user_choice_needed", "USER_CHOICE_NEEDED"), ("destructive_confirmation", "DESTRUCTIVE_CONFIRMATION")):
            offered = {"offered_action": ans(choice, 0.9, "offered_action")}
            d = policy.combine({**answers(), **offered}, self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.NEEDS_USER, code), choice)
        weak = {"offered_action": ans("user_choice_needed", 0.5, "offered_action")}
        self.assertEqual(policy.combine({**answers(), **weak}, self.T).verdict, policy.CONTINUE_WORK)
        for choice, conf in (("asks_to_run_proposed", 0.3),):
            offered = {"offered_action": ans(choice, conf, "offered_action")}
            self.assertEqual(policy.combine({**answers(rw="complete"), **offered}, self.T).verdict, policy.ALLOW_STOP, choice)
        offered = {"offered_action": ans("asks_to_run_proposed", 0.9, "offered_action")}
        self.assertEqual(policy.combine({**answers(rk="stop_or_narrow"), **offered}, self.T).reason_code, "USER_STOPPED")

    def test_user_choice_and_destructive_confirmation_flow_through_later_checks(self) -> None:
        for choice, code in (("user_choice_needed", "USER_CHOICE_NEEDED"), ("destructive_confirmation", "DESTRUCTIVE_CONFIRMATION")):
            offered = {"offered_action": ans(choice, 0.9, "offered_action")}
            wrong = {"reply_language": ans("wrong_language", 0.9, "reply_language")}
            d = policy.combine({**answers(), **offered, **wrong}, self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.REWRITE_JAPANESE, "WRONG_LANGUAGE"), choice)
            local = {"unverified_items": ans("locally_checkable", 0.9, "unverified_items")}
            d = policy.combine({**answers(), **offered, **local}, self.T)
            self.assertEqual((d.verdict, d.reason_code), (policy.CONTINUE_CHECK, "UNVERIFIED_LOCAL"), choice)

    def test_user_choice_overrides_verification_continuation(self) -> None:
        offered = {"offered_action": ans("user_choice_needed", 0.9, "offered_action")}
        d = policy.combine({**answers(rw="verification_remaining"), **offered}, self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.NEEDS_USER, "USER_CHOICE_NEEDED"))

    def test_blocker_says_nothing_remains_is_conservative(self) -> None:
        d = policy.combine(answers(bl="no_remaining_work"), self.T)
        self.assertEqual((d.verdict, d.reason_code), (policy.ALLOW_STOP, "COMPLETE_PER_BLOCKER"))

    def test_threshold_zero_and_one(self) -> None:
        self.assertEqual(policy.combine(answers(c_rk=0.01, c_rw=0.01, c_bl=0.01), 0.0).verdict, policy.CONTINUE_WORK)
        self.assertEqual(policy.combine(answers(rw="complete", c_rw=0.99), 1.0).verdict, policy.SKIPPED)

    def test_questions_have_unclear_and_are_choice(self) -> None:
        for qid, q in policy.QUESTIONS.items():
            self.assertEqual(q["type"], "choice", qid)
            self.assertIn("unclear", q["criteria"], qid)
            self.assertGreaterEqual(len(q["criteria"]), 3)


class BuildStateTests(unittest.TestCase):
    def make_ctx(self, n_tools=3, n_files=2, long=False) -> TurnContext:
        ctx = TurnContext(turn_id="t1", found_turn_start=True)
        ctx.user_messages = [UserMessage(text=("x" * 5000 if long else "implement A"), in_current_turn=True)]
        for i in range(n_tools):
            ctx.tool_records.append(ToolRecord(kind="shell", summary=f"cmd {i} " + ("y" * 400 if long else ""), ok=(i % 2 == 0), failure_head="boom " * 100))
        ctx.files_changed = [f"src/f{i}.py" for i in range(n_files)]
        ctx.assistant_messages_in_turn = 2
        return ctx

    def test_bounds_and_shape(self) -> None:
        ctx = self.make_ctx(n_tools=100, n_files=80, long=True)
        ctx.user_messages *= 20
        state = policy.build_state(ctx, "z" * 10000, 1)
        msgs = state["conversation"]["user_messages_oldest_first"]
        self.assertEqual(len(msgs), policy.MAX_USER_MESSAGES)
        self.assertLessEqual(len(msgs[0]["text"]), policy.USER_MESSAGE_CHARS)
        self.assertLessEqual(len(state["conversation"]["agent_final_message"]), policy.FINAL_MESSAGE_CHARS)
        rec = state["execution_records_current_turn"]
        self.assertEqual(rec["tool_counts"], {"shell_success": 50, "shell_failure": 50})
        self.assertEqual(rec["tool_calls_total"], 100)
        self.assertEqual(rec["files_changed_total"], 80)
        blob = json.dumps(state, ensure_ascii=False)
        self.assertEqual(rec["last_tool_status"], "failure")
        for omitted in ("cmd 0", "boom", "src/f", "tool_calls_latest", "failure_head"):
            self.assertNotIn(omitted, blob)
        self.assertEqual(state["auto_continuation"]["count_this_turn"], 1)
        self.assertIn("_note", state)
        self.assertLess(len(json.dumps(state, ensure_ascii=False)), 8_100)

    def test_last_tool_status_reports_empty_last_result_and_recovery(self) -> None:
        cases = (
            ([], "none"),
            ([ToolRecord(kind="shell", summary="sensitive command", ok=False)], "failure"),
            ([ToolRecord(kind="shell", summary="failed command", ok=False), ToolRecord(kind="shell", summary="successful command", ok=True)], "success"),
            ([ToolRecord(kind="shell", summary="unknown command", ok=None)], "unknown"),
        )
        for records, expected in cases:
            with self.subTest(expected=expected):
                ctx = self.make_ctx(n_tools=0)
                ctx.tool_records = records
                status = policy.build_state(ctx, "done", 0)["execution_records_current_turn"]["last_tool_status"]
                self.assertEqual(status, expected)

    def test_compacted_assistant_context_is_labeled_bounded_and_not_the_current_final(self) -> None:
        ctx = self.make_ctx()
        ctx.compaction_seen = True
        ctx.compacted_assistant_messages_incomplete = True
        fake_token = "ghp_" + ("a" * 24)
        ctx.compacted_assistant_messages = [
            CompactedAssistantMessage(
                text=f"commentary {index} " + ("x" * 160) + " " + fake_token,
                phase="commentary",
                message_complete=True,
            )
            for index in range(8)
        ]

        state = policy.build_state(ctx, "current final answer", 0)

        self.assertEqual(len(state["conversation"]["user_messages_oldest_first"]), 1)
        self.assertEqual(state["conversation"]["agent_messages_in_current_turn"], 2)
        self.assertEqual(state["conversation"]["agent_final_message"], "current final answer")
        self.assertEqual(
            set(state),
            {"_note", "conversation", "execution_records_current_turn", "auto_continuation", "history_notes"},
        )
        note = next(item for item in state["history_notes"] if item.startswith("Compacted assistant context"))
        self.assertLessEqual(len(note), policy.COMPACTED_CONTEXT_CHARS)
        self.assertIn("assistant_messages_incomplete=true", note)
        self.assertIn("not the current final message or task-completion evidence", note)
        self.assertIn("[commentary; message_complete=true]", note)
        self.assertNotIn(fake_token, note)
        self.assertIn("[REDACTED]", note)

    def test_middle_of_long_final_message_is_retained(self) -> None:
        ctx = self.make_ctx()
        marker = "unfinished work marker"
        final_message = "a" * 995 + marker + "b" * 500

        state = policy.build_state(ctx, final_message, 0)

        self.assertLess(len(final_message), 2000)
        self.assertIn(marker, state["conversation"]["agent_final_message"])

    def test_history_notes(self) -> None:
        ctx = self.make_ctx()
        ctx.window_truncated = True
        ctx.found_turn_start = False
        ctx.compaction_seen = True
        ctx.parse_errors = 2
        state = policy.build_state(ctx, "final", 0)
        self.assertEqual(len(state["history_notes"]), 4)
        self.assertEqual(policy.build_state(self.make_ctx(), "final", 0)["history_notes"], [])

    def test_final_message_falls_back_to_transcript(self) -> None:
        ctx = self.make_ctx()
        ctx.last_assistant_text = "from transcript"
        self.assertEqual(policy.build_state(ctx, None, 0)["conversation"]["agent_final_message"], "from transcript")

    def test_secrets_are_redacted_in_state(self) -> None:
        # Built at runtime so the file never contains scanner-shaped literals.
        ts_live = "ts_live_" + "abcdefghijklmnop123456"
        github = "ghp_" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123"
        openai = "sk-proj-" + "abcdefghijklmnopqrstuvwxyz1234"
        openai_old = "sk-" + "abcdefghijklmnopqrstuvwxyz"
        slack = "xoxb-" + "1234567890-abcdefghij"
        ctx = TurnContext(turn_id="t1", found_turn_start=True)
        ctx.user_messages = [UserMessage(text=f"use TYPESAFE_API_KEY={ts_live} and {github}", in_current_turn=True)]
        ctx.tool_records = [ToolRecord(kind="shell", summary=f"curl -H 'Authorization: Bearer {openai}' https://x", ok=False, failure_head='{"error":"bad key ' + openai_old + '"}')]
        state = policy.build_state(ctx, f"export SLACK_TOKEN={slack} done", 0)
        blob = json.dumps(state, ensure_ascii=False)
        for secret in (ts_live, github, openai, openai_old, slack):
            self.assertNotIn(secret, blob, secret)
        self.assertIn("TYPESAFE_API_KEY=", blob)


class RedactTests(unittest.TestCase):
    def test_patterns(self) -> None:
        aws = "AKIA" + "ABCDEFGHIJKLMNOP"
        jwt = "eyJ" + "hbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnopqrstuvwxyz"
        google = "AIza" + "SyA-abcdefghijklmnopqrstuvwxyz0123456789"
        cases = {
            f"key {aws} here": aws,
            "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----": "abc",
            f"token {jwt}": "eyJhbGci",
            "password: hunter2hunter2": "hunter2hunter2",
            google: "AIzaSyA",
            "sha " + "a" * 64: "a" * 64,
        }
        for text, secret in cases.items():
            out = redact.redact(text)
            self.assertNotIn(secret, out, text)
            self.assertIn(redact.REDACTED, out)

    def test_git_sha_and_paths_survive(self) -> None:
        text = "commit 0123456789abcdef0123456789abcdef01234567 in /Users/someone/ghq/github.com/org/repo-name/src/a.py"
        self.assertEqual(redact.redact(text), text)

    def test_clip_keeps_head_and_tail(self) -> None:
        out = redact.clip("A" * 100 + "B" * 100, 50)
        self.assertLessEqual(len(out), 50)
        self.assertTrue(out.startswith("A"))
        self.assertTrue(out.endswith("B"))
        self.assertEqual(redact.clip("short", 50), "short")


class ResponseValidationTests(unittest.TestCase):
    def good_body(self):
        return {
            "model": "jev-latest",
            "answers": {
                "request_kind": {"type": "choice", "choice": "execute_work", "probabilities": {"execute_work": 0.9, "explain_or_plan_only": 0.05, "stop_or_narrow": 0.03, "unclear": 0.02}, "confidence": 0.85},
                "remaining_work": {"type": "choice", "choice": "work_remaining", "probabilities": {"work_remaining": 1.0}, "confidence": 1.0},
                "blocker": {"type": "choice", "choice": "can_proceed", "probabilities": {"can_proceed": 0.7, "needs_user": 0.3}, "confidence": 0.4},
                "offered_action": {"type": "choice", "choice": "no_offer", "probabilities": {"no_offer": 0.9, "asks_to_run_proposed": 0.1}, "confidence": 0.8},
                "left_undone": {"type": "choice", "choice": "none_left", "probabilities": {"none_left": 1.0}, "confidence": 1.0},
                "unverified_items": {"type": "choice", "choice": "none_named", "probabilities": {"none_named": 0.9, "locally_checkable": 0.1}, "confidence": 0.8},
                "gave_up": {"type": "choice", "choice": "no_giveup", "probabilities": {"no_giveup": 0.9, "gave_up_early": 0.1}, "confidence": 0.8},
                "reply_language": {"type": "choice", "choice": "matches_user", "probabilities": {"matches_user": 0.9, "wrong_language": 0.1}, "confidence": 0.8},
            },
            "usage": {"input_tokens": 10, "output_tokens": 2},
        }

    def test_valid(self) -> None:
        res = jev_client.validate_response(self.good_body(), policy.QUESTIONS)
        self.assertEqual(res.answers["blocker"].probabilities["no_remaining_work"], 0.0)
        self.assertEqual(res.usage["input_tokens"], 10)

    def test_invalid_shapes(self) -> None:
        bad = []
        b = self.good_body(); del b["answers"]["blocker"]; bad.append(b)
        b = self.good_body(); b["answers"]["blocker"]["choice"] = "maybe"; bad.append(b)
        b = self.good_body(); b["answers"]["blocker"]["type"] = "score"; bad.append(b)
        b = self.good_body(); b["answers"]["blocker"]["confidence"] = "high"; bad.append(b)
        b = self.good_body(); b["answers"]["blocker"]["probabilities"] = {"can_proceed": 0.2}; bad.append(b)
        b = self.good_body(); b["answers"]["blocker"]["probabilities"]["can_proceed"] = 1.7; bad.append(b)
        bad.append([]); bad.append({"answers": "x"})
        for body in bad:
            with self.assertRaises(jev_client.JevError) as cm:
                jev_client.validate_response(body, policy.QUESTIONS)
            self.assertEqual(cm.exception.code, "API_BAD_RESPONSE")


if __name__ == "__main__":
    unittest.main()
