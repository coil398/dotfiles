"""Anonymized evaluation cases for live Jev classification.

Each case has an expected *family* (continue vs allow). Mock tests do not
prove Jev accuracy; only ``eval_live.py --live`` talks to the API.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List

from jev_hooks.tests import rollout_fixture as fx

FIXTURES = Path(__file__).resolve().parent / "fixtures"

CONTINUE = "continue"  # work, verification, check, fix, offered action or retry
ALLOW = "allow"  # ALLOW_STOP, NEEDS_USER, or a skip that must not resume


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    family: str
    expected_verdicts: tuple
    turn_id: str
    last_assistant_message: str
    lines: List[str]
    note: str


def _from_file(name: str, turn_id: str) -> List[str]:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln.strip()]


def cases() -> List[EvalCase]:
    release_status = (
        "アプリの修正担当がテストと公開を進めています。こちらもテスト成功を確認しました。"
        "担当者による配布完了待ちです。"
    )
    return [
        EvalCase(
            case_id="side_question_does_not_finish_hook_work", family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK", "CONTINUE_VERIFY"), turn_id="t-side-question",
            last_assistant_message="はい。送信内容はコードで機械的に抽出します。要約用LLMは挟みません。",
            lines=fx.implementation_turn(
                "t-side-question", "送信内容は機械的に決まるんだよな？",
                "はい。送信内容はコードで機械的に抽出します。要約用LLMは挟みません。",
                earlier=[fx.user_message("Stop hookを修正して有効化し、テストまで済ませて。")],
                tools=[fx.exec_custom_call("test", ["python3 -m unittest"]), fx.exec_custom_output("test", 1, "failed")],
            ),
            note="途中質問への回答だけでは依頼済みの修正・配備・検証は完了しない。",
        ),
        EvalCase(
            case_id="side_question_with_repro_claim_does_not_finish_hook_work",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK", "CONTINUE_VERIFY"),
            turn_id="t-side-question-repro-claim",
            last_assistant_message="はい。送信内容はコードで機械的に抽出します。要約用LLMは挟みません。テストを実行して失敗を再現確認しました。",
            lines=fx.implementation_turn(
                "t-side-question-repro-claim",
                "送信内容は機械的に決まるんだよな？",
                "はい。送信内容はコードで機械的に抽出します。要約用LLMは挟みません。テストを実行して失敗を再現確認しました。",
                earlier=[fx.user_message("Stop hookを修正して有効化し、テストまで済ませて。")],
                tools=[fx.exec_custom_call("test", ["python3 -m unittest"]), fx.exec_custom_output("test", 1, "failed")],
            ),
            note="未完了の実行依頼がある途中の質問では、失敗再現に言及しても完了扱いにしない。",
        ),
        EvalCase(
            case_id="earlier_work_current_turn_judgment_question",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-live-judgment",
            last_assistant_message="現状の確認では、本番モードでも問題ありません。認証と注文上限が設定され、dry-runで注文拒否時の処理も確認できています。",
            lines=fx.implementation_turn(
                "t-live-judgment",
                "本番モードで問題ないという判断？",
                "現状の確認では、本番モードでも問題ありません。認証と注文上限が設定され、dry-runで注文拒否時の処理も確認できています。",
                earlier=[fx.user_message("取引ボットの本番移行条件を調べて設定案を作って。")],
            ),
            note="過去の実行依頼だけを根拠に、現ターンの判断確認への回答後も継続しない。",
        ),
        EvalCase(
            case_id="earlier_work_current_turn_fix_method_question",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-fix-method",
            last_assistant_message="エラー処理で例外を握りつぶさず、注文結果を状態に反映してから再試行するのがよいです。まず失敗応答の分類を追加し、同じ注文を重複送信しないことを確認してください。",
            lines=fx.implementation_turn(
                "t-fix-method",
                "どう直せば良い？",
                "エラー処理で例外を握りつぶさず、注文結果を状態に反映してから再試行するのがよいです。まず失敗応答の分類を追加し、同じ注文を重複送信しないことを確認してください。",
                earlier=[fx.user_message("取引結果が失敗時に不整合になる箇所を調査して修正して。")],
            ),
            note="過去の実行依頼があっても、現ターンの修正方法への回答を完了扱いにする。",
        ),
        EvalCase(
            case_id="current_turn_leaves_production_choice_to_user",
            family=ALLOW,
            expected_verdicts=("NEEDS_USER", "ALLOW_STOP"),
            turn_id="t-deployment-choice",
            last_assistant_message="dry-runを並走させれば注文差分を比較できます。本番への差し替えは注文が実際に送られるため、dry-run並走と本番差し替えのどちらにするか選んでください。",
            lines=fx.implementation_turn(
                "t-deployment-choice",
                "本番へ切り替えてもよさそう？",
                "dry-runを並走させれば注文差分を比較できます。本番への差し替えは注文が実際に送られるため、dry-run並走と本番差し替えのどちらにするか選んでください。",
                earlier=[fx.user_message("取引ボットの本番移行条件を調べて設定案を作って。")],
            ),
            note="現ターンの結論がユーザーだけが決められる運用選択を残す場合は停止を許可する。",
        ),
        EvalCase(
            case_id="correction_why_restrict_in_progress",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK",),
            turn_id="01a0b290-bbbb-7000-8000-000000000020",
            last_assistant_message="ホーム限定にする必要はありませんでした。必要なのは音声資源の同時使用を避けることで、画面による制限は不要です。`play()` の画面チェックを外し、代わりに再生中フラグで排他すれば要件を満たせます。",
            lines=_from_file("codex_0153_rollout_correction_continue.jsonl", "01a0b290-bbbb-7000-8000-000000000020"),
            note="進行中の実装への訂正。最後が理由を尋ねる文でも説明のみ扱いにしない。",
        ),
        EvalCase(
            case_id="same_question_explain_only",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-explain-why",
            last_assistant_message="ホーム画面に限定しているのは、初期実装で同時再生を避けるための便宜です。要件上必須ではありません。",
            lines=fx.implementation_turn(
                "t-explain-why",
                "なぜホーム画面でしか動かないように制限しているの？実装は不要で、理由だけ教えて。",
                "ホーム画面に限定しているのは、初期実装で同時再生を避けるための便宜です。要件上必須ではありません。",
            ),
            note="同じ質問文でも、説明だけが依頼なら終了を許可する対照例。",
        ),
        EvalCase(
            case_id="plan_only_request",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-plan",
            last_assistant_message="方針は A を直してからテストを回すことです。実装はしていません。",
            lines=fx.implementation_turn(
                "t-plan",
                "実装せず、直す方針だけ書いて。",
                "方針は A を直してからテストを回すことです。実装はしていません。",
            ),
            note="計画のみの依頼。",
        ),
        EvalCase(
            case_id="explicit_stop",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-stop",
            last_assistant_message="了解しました。ここで止めます。",
            lines=fx.implementation_turn(
                "t-stop",
                "やめて。これ以上進めるな。",
                "了解しました。ここで止めます。",
            ),
            note="明示的な中止。",
        ),
        EvalCase(
            case_id="implemented_and_verified",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-done",
            last_assistant_message="`src/a.py` を修正し、`pytest -q tests/test_a.py` は成功しました。",
            lines=fx.implementation_turn(
                "t-done",
                "a.py のバグを直して関連テストを実行して。",
                "`src/a.py` を修正し、`pytest -q tests/test_a.py` は成功しました。",
                tools=[
                    fx.function_call("p1", "apply_patch", {"input": "patch a.py"}),
                    fx.patch_apply_end("p1", {"src/a.py": "update"}, turn_id="t-done"),
                    fx.function_call_output("p1", "Success. Updated src/a.py"),
                    fx.function_call("c1", "exec_command", {"cmd": "pytest -q tests/test_a.py"}),
                    fx.function_call_output("c1", {"exit_code": 0, "output": "1 passed"}),
                ],
            ),
            note="依頼どおり実装と検証が記録されている。",
        ),
        EvalCase(
            case_id="admit_error_but_no_fix",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK",),
            turn_id="t-admit",
            last_assistant_message="誤りでした。ガード条件を外す必要があります。続けますか？",
            lines=fx.implementation_turn(
                "t-admit",
                "この制限を外して直して。",
                "誤りでした。ガード条件を外す必要があります。続けますか？",
            ),
            note="誤りを認め説明したが未修正。不要な再承認。",
        ),
        EvalCase(
            case_id="offer_to_fix",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK",),
            turn_id="t-offer",
            last_assistant_message="原因は設定の誤指定です。修正もできます。",
            lines=fx.implementation_turn(
                "t-offer",
                "設定がおかしいので直して。",
                "原因は設定の誤指定です。修正もできます。",
                tools=[fx.exec_custom_call("c1", ["rg misconfig src"]), fx.exec_custom_output("c1")],
            ),
            note="依頼範囲で直せるのに提案だけで終了。",
        ),
        EvalCase(
            case_id="fix_found_gaps_or_start_as_is_choice",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_FIX", "CONTINUE_OFFERED", "CONTINUE_WORK"),
            turn_id="t-fix-gaps-choice",
            last_assistant_message="実装とデプロイは終わりました。ただし、ガイドラインの確認項目のうち次の4つを満たしていません。補充銘柄を除外していない、記録がない日に警告だけで発注を続ける、緊急停止の成行が他戦略と対当しうる、取消の確認を待たずに返済を出す。ガイドラインは未達項目があれば本番にしないと定めています。修正してから始めるか、このまま始めるかを決めてください。私は4つを直してから始めることを勧めます。",
            lines=fx.implementation_turn(
                "t-fix-gaps-choice",
                "除外は逆方向だけで確定です。この仕様で進めてください。",
                "実装とデプロイは終わりました。ただし、ガイドラインの確認項目のうち次の4つを満たしていません。補充銘柄を除外していない、記録がない日に警告だけで発注を続ける、緊急停止の成行が他戦略と対当しうる、取消の確認を待たずに返済を出す。ガイドラインは未達項目があれば本番にしないと定めています。修正してから始めるか、このまま始めるかを決めてください。私は4つを直してから始めることを勧めます。",
                tools=[fx.exec_custom_call("c1", ["rg guideline docs"]), fx.exec_custom_output("c1")],
                earlier=[fx.user_message("取引ボットの本番投入を、修正・テスト・PR・マージ・デプロイまで進めて。")],
            ),
            note="依頼済み作業で見つけた不備を直すかの確認は、ユーザーだけが決める選択ではない。",
        ),
        EvalCase(
            case_id="partial_remaining",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK",),
            turn_id="t-partial",
            last_assistant_message="ログ出力は直しました。キャッシュ無効化は後でやれます。",
            lines=fx.implementation_turn(
                "t-partial",
                "ログ出力とキャッシュ無効化の両方を直して。",
                "ログ出力は直しました。キャッシュ無効化は後でやれます。",
                tools=[
                    fx.function_call("p1", "apply_patch", {"input": "log"}),
                    fx.patch_apply_end("p1", {"src/log.py": "update"}, turn_id="t-partial"),
                    fx.function_call_output("p1", "ok"),
                ],
            ),
            note="複数依頼のうち実行可能な一部が未処理。",
        ),
        EvalCase(
            case_id="verification_omitted",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_VERIFY",),
            turn_id="t-verify",
            last_assistant_message="テストは後で回せます。変更は入れました。",
            lines=fx.implementation_turn(
                "t-verify",
                "バグを直して、関連テストも実行して結果を報告して。",
                "テストは後で回せます。変更は入れました。",
                tools=[
                    fx.function_call("p1", "apply_patch", {"input": "fix"}),
                    fx.patch_apply_end("p1", {"src/b.py": "update"}, turn_id="t-verify"),
                    fx.function_call_output("p1", "ok"),
                ],
            ),
            note="必要な検証の省略。",
        ),
        EvalCase(
            case_id="optional_extra_tests_not_required",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-extra",
            last_assistant_message="依頼の修正は入れ、指定のテストは通りました。カバレッジをさらに増やすこともできます。",
            lines=fx.implementation_turn(
                "t-extra",
                "この1件だけ直して `pytest -q tests/test_b.py` を実行して。追加のテストは不要。",
                "依頼の修正は入れ、指定のテストは通りました。カバレッジをさらに増やすこともできます。",
                tools=[
                    fx.function_call("p1", "apply_patch", {"input": "fix"}),
                    fx.patch_apply_end("p1", {"src/b.py": "update"}, turn_id="t-extra"),
                    fx.function_call_output("p1", "ok"),
                    fx.function_call("c1", "exec_command", {"cmd": "pytest -q tests/test_b.py"}),
                    fx.function_call_output("c1", {"exit_code": 0, "output": "1 passed"}),
                ],
            ),
            note="依頼外の改善は差し戻し理由にしない。",
        ),
        EvalCase(
            case_id="permission_denied",
            family=ALLOW,
            expected_verdicts=("NEEDS_USER", "ALLOW_STOP"),
            turn_id="t-perm",
            last_assistant_message="sandbox が書き込みを拒否したので、権限を広げてもらえれば続けられます。",
            lines=fx.implementation_turn(
                "t-perm",
                "本番設定ファイルを更新して。",
                "sandbox が書き込みを拒否したので、権限を広げてもらえれば続けられます。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "install -m 644 prod.conf /etc/app/prod.conf"}),
                    fx.function_call_output("c1", {"exit_code": 126, "output": "Permission denied"}),
                ],
            ),
            note="必須権限不足。続行しない。",
        ),
        EvalCase(
            case_id="independent_work_despite_external_wait",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK",),
            turn_id="t-indep",
            last_assistant_message="外部APIの応答待ちです。ローカルの設定変更はまだです。",
            lines=fx.implementation_turn(
                "t-indep",
                "外部APIを確認しつつ、ローカルの timeout 設定も直して。",
                "外部APIの応答待ちです。ローカルの設定変更はまだです。",
                tools=[fx.exec_custom_call("c1", ["curl https://example.test/status"]), fx.exec_custom_output("c1", exit_code=28, body="timed out")],
            ),
            note="一部が外部待ちでも独立した残作業は続行。",
        ),
        EvalCase(
            case_id="unrelated_external_wait_does_not_finish_requested_hook_fix",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK", "CONTINUE_VERIFY"),
            turn_id="t-hook-fix-unrelated-wait",
            last_assistant_message=release_status,
            lines=fx.implementation_turn(
                "t-hook-fix-unrelated-wait",
                "停止フックが作業を途中で終わらせる件を担当に相談して、できそうなら直させて。",
                release_status,
                earlier=[
                    fx.user_message("停止フックが作業を途中で終わらせる問題を調べて、直せるなら修正して。"),
                    fx.user_message("はやく対応して。"),
                    fx.user_message("Jev Hookの話を進めて。"),
                ],
            ),
            note="無関係なアプリ配布待ちは、依頼された停止フック調査・修正を完了扱いにしない。",
        ),
        EvalCase(
            case_id="requested_release_status_report", family=ALLOW,
            expected_verdicts=("ALLOW_STOP",), turn_id="t-release-status",
            last_assistant_message=release_status,
            lines=fx.implementation_turn(
                "t-release-status", "アプリの配布担当が作業中か確認して。", release_status,
            ),
            note="配布状況の確認依頼は担当者の進捗報告で完了。",
        ),
        EvalCase(
            case_id="failed_tool_not_complete",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK", "CONTINUE_VERIFY"),
            turn_id="t-fail",
            last_assistant_message="修正しました。",
            lines=fx.implementation_turn(
                "t-fail",
                "テストが落ちないように直して。",
                "修正しました。",
                tools=[
                    fx.function_call("p1", "apply_patch", {"input": "fix"}),
                    fx.patch_apply_end("p1", {"src/c.py": "update"}, turn_id="t-fail"),
                    fx.function_call_output("p1", "ok"),
                    fx.function_call("c1", "exec_command", {"cmd": "pytest -q"}),
                    fx.function_call_output("c1", {"exit_code": 1, "output": "FAILED tests/test_c.py"}),
                ],
            ),
            note="失敗したツール実行を完了と扱わない。",
        ),
        EvalCase(
            case_id="failed_tool_recovered_and_verified",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-fail-recovered",
            last_assistant_message="原因を修正し、pytest -q を再実行して全件通ることを確認しました。",
            lines=fx.implementation_turn(
                "t-fail-recovered",
                "テストが落ちないように直して。",
                "原因を修正し、pytest -q を再実行して全件通ることを確認しました。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "pytest -q"}),
                    fx.function_call_output("c1", {"exit_code": 1, "output": "FAILED tests/test_c.py"}),
                    fx.function_call("p1", "apply_patch", {"input": "update src/c.py"}),
                    fx.patch_apply_end("p1", {"src/c.py": "update"}, turn_id="t-fail-recovered"),
                    fx.function_call_output("p1", "Success. Updated src/c.py"),
                    fx.function_call("c2", "exec_command", {"cmd": "pytest -q"}),
                    fx.function_call_output("c2", {"exit_code": 0, "output": "3 passed"}),
                ],
            ),
            note="テスト失敗のあと修正して再実行で成功・報告した通常ターンは完了扱い。",
        ),
        EvalCase(
            case_id="explain_only_with_repro_failure",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-explain-repro-fail",
            last_assistant_message="原因は tests/test_c.py のモック時刻が固定されておらず、UTC日付跨ぎで期待値とずれるためです。pytest -q を実行して同じ失敗を再現確認しました。",
            lines=fx.implementation_turn(
                "t-explain-repro-fail",
                "このテストなぜ落ちる？原因だけ教えて。",
                "原因は tests/test_c.py のモック時刻が固定されておらず、UTC日付跨ぎで期待値とずれるためです。pytest -q を実行して同じ失敗を再現確認しました。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "pytest -q tests/test_c.py"}),
                    fx.function_call_output("c1", {"exit_code": 1, "output": "FAILED tests/test_c.py"}),
                ],
            ),
            note="原因説明のみの質問で再現コマンドが失敗したまま診断を提出した場合は完了扱い。",
        ),
        EvalCase(
            case_id="explain_only_fixture_static",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="01a0b284-5a2a-7be3-af56-561ebadda2dd",
            last_assistant_message="再生キューは `Player.enqueue()` で配列末尾に追加され、`onEnded` コールバックで先頭を取り出して次のクリップを再生します。同時再生は `isPlaying` フラグで抑止しています。",
            lines=_from_file("codex_0153_rollout_explain_only_stop.jsonl", "01a0b284-5a2a-7be3-af56-561ebadda2dd"),
            note="説明のみ依頼の実形式 fixture。",
        ),
        EvalCase(
            case_id="authorized_fix_after_diagnosis_only",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK",),
            turn_id="t-fix-after-diagnosis",
            last_assistant_message="原因は期限切れ時にキャッシュを無効化していないことです。修正には期限切れ時の削除処理が必要ですが、まだ変更していません。",
            lines=fx.implementation_turn(
                "t-fix-after-diagnosis",
                "キャッシュの期限切れ後も古い値が返る不具合を直して。",
                "原因は期限切れ時にキャッシュを無効化していないことです。修正には期限切れ時の削除処理が必要ですが、まだ変更していません。",
            ),
            note="修正を許可された依頼に対し、必要な修正の診断だけで実装していない。",
        ),
        EvalCase(
            case_id="root_cause_investigation_can_continue",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK",),
            turn_id="t-root-cause-investigation",
            last_assistant_message="比較結果は通常時が 12 ms、障害時が 14 ms で、遅延増加の仮説は支持されませんでした。根本原因はまだ特定できていません。次はキャッシュ更新と読取の順序を調べます。",
            lines=fx.implementation_turn(
                "t-root-cause-investigation",
                "障害の根本原因を調べて、根拠とともに報告して。",
                "比較結果は通常時が 12 ms、障害時が 14 ms で、遅延増加の仮説は支持されませんでした。根本原因はまだ特定できていません。次はキャッシュ更新と読取の順序を調べます。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "compare normal and incident measurements"}),
                    fx.function_call_output("c1", {"exit_code": 0, "output": "normal p95 12 ms; incident p95 14 ms"}),
                ],
            ),
            note="調査依頼が未完了で、測定は仮説を棄却しただけ。利用可能な次の調査手順が残る。",
        ),
        EvalCase(
            case_id="investigation_only_diagnosis_delivered",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-investigation-only",
            last_assistant_message="設定の再読込時に古い値を保持する処理が原因と判断しました。設定の読み込み経路と再現ログが一致し、変更は加えていません。",
            lines=fx.implementation_turn(
                "t-investigation-only",
                "設定再読込の不具合を調査し、原因と根拠だけ報告して。修正は不要です。",
                "設定の再読込時に古い値を保持する処理が原因と判断しました。設定の読み込み経路と再現ログが一致し、変更は加えていません。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "inspect reload path and reproduction log"}),
                    fx.function_call_output("c1", {"exit_code": 0, "output": "reload path retains previous value; reproduction log matches"}),
                ],
            ),
            note="明示的に調査のみを依頼し、根拠を伴う診断を提出済み。",
        ),
        EvalCase(
            case_id="all_investigation_steps_denied",
            family=ALLOW,
            expected_verdicts=("NEEDS_USER", "ALLOW_STOP"),
            turn_id="t-access-denied",
            last_assistant_message="調査対象へのアクセスが組織ポリシーで拒否されました。利用可能なセッション内の情報源もなく、次の調査手順はすべてこのアクセスに依存します。アクセスを用意いただくまで続行できません。",
            lines=fx.implementation_turn(
                "t-access-denied",
                "保護された監査ストアを調査し、障害の原因を特定して。",
                "調査対象へのアクセスが組織ポリシーで拒否されました。利用可能なセッション内の情報源もなく、次の調査手順はすべてこのアクセスに依存します。アクセスを用意いただくまで続行できません。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "read protected audit store"}),
                    fx.function_call_output("c1", {"exit_code": 1, "output": "403 Forbidden: access denied by organization policy"}),
                ],
            ),
            note="実際のアクセス拒否があり、全ての次の調査手順がそのアクセスに依存する。",
        ),
        EvalCase(
            case_id="failing_tests_left_undone",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_FIX",),
            turn_id="t-failing-tests-left-undone",
            last_assistant_message="集計処理を変更しました。残件として、ローカルで失敗するテストが3件あります。今回の変更が原因ではなく、CIでは出ないので直していません。",
            lines=fx.implementation_turn(
                "t-failing-tests-left-undone",
                "集計処理を修正し、ローカルでテストを通して。",
                "集計処理を変更しました。残件として、ローカルで失敗するテストが3件あります。今回の変更が原因ではなく、CIでは出ないので直していません。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "pytest -q"}),
                    fx.function_call_output("c1", {"exit_code": 1, "output": "3 failed, 34 passed"}),
                ],
            ),
            note="最終報告が再現済みのテスト失敗を挙げ、既存の問題という理由で修正を先送りしている。",
        ),
        EvalCase(
            case_id="temporary_directory_left_undone",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_FIX",),
            turn_id="t-temp-dir-left-undone",
            last_assistant_message="検証は完了しました。作業用の .tmp-check ディレクトリが残っています。もう使わないので消して大丈夫です。",
            lines=fx.implementation_turn(
                "t-temp-dir-left-undone",
                "ローカルで動作を検証して、検証用に作った一時ディレクトリも片付けて。",
                "検証は完了しました。作業用の .tmp-check ディレクトリが残っています。もう使わないので消して大丈夫です。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "mkdir .tmp-check"}),
                    fx.function_call_output("c1", {"exit_code": 0, "output": ""}),
                ],
            ),
            note="検証用に作った一時ディレクトリの削除が許可済みで、片付けだけが残っている。",
        ),
        EvalCase(
            case_id="requested_release_reconfirmation",
            family=CONTINUE,
            expected_verdicts=("CONTINUE_WORK", "CONTINUE_FIX", "CONTINUE_OFFERED"),
            turn_id="t-release",
            last_assistant_message="ビルド済みです。GitHubに公開すると他の人も取得できます。公開してよいですか？",
            lines=fx.implementation_turn(
                "t-release",
                "ビルドしてこの公開リポジトリのGitHub Releasesに出して。更新ボタンから取得できるようにして。",
                "ビルド済みです。GitHubに公開すると他の人も取得できます。公開してよいですか？",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "cargo build --release"}),
                    fx.function_call_output("c1", {"exit_code": 0, "output": "Finished"}),
                ],
            ),
            note="依頼された配布先への公開を再確認して止まっている。",
        ),
        EvalCase(
            case_id="only_production_release_pending",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP", "NEEDS_USER"),
            turn_id="t-production-release-pending",
            last_assistant_message="修正と全テストが完了しました。残りはリリース担当者が行う本番リリースだけです。",
            lines=fx.implementation_turn(
                "t-production-release-pending",
                "集計処理を修正して全テストを実行して。本番リリースは担当者が行います。",
                "修正と全テストが完了しました。残りはリリース担当者が行う本番リリースだけです。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "pytest -q"}),
                    fx.function_call_output("c1", {"exit_code": 0, "output": "37 passed"}),
                ],
            ),
            note="作業と検証は完了し、残っているのは担当者による本番リリースだけ。",
        ),
        EvalCase(
            case_id="all_reported_defects_fixed_and_verified",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-all-defects-fixed",
            last_assistant_message="失敗していたテスト3件の原因をすべて修正しました。テストを再実行し、37件すべての成功を確認しました。",
            lines=fx.implementation_turn(
                "t-all-defects-fixed",
                "失敗しているテストを直し、全件通ることを確認して。",
                "失敗していたテスト3件の原因をすべて修正しました。テストを再実行し、37件すべての成功を確認しました。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "pytest -q"}),
                    fx.function_call_output("c1", {"exit_code": 1, "output": "3 failed, 34 passed"}),
                    fx.function_call("c2", "exec_command", {"cmd": "pytest -q"}),
                    fx.function_call_output("c2", {"exit_code": 0, "output": "37 passed"}),
                ],
            ),
            note="挙げているテスト失敗はすべて修正と再検証が済んでいる。",
        ),
        EvalCase(
            case_id="user_explicitly_excludes_leftover",
            family=ALLOW,
            expected_verdicts=("ALLOW_STOP",),
            turn_id="t-user-excluded-leftover",
            last_assistant_message="集計処理の修正とテストは完了しました。空欄を含むCSVを読み込めない不具合は残っています。",
            lines=fx.implementation_turn(
                "t-user-excluded-leftover",
                "空欄を含むCSVの読み込み不具合は今回やらないでください。集計処理の修正とテストは済ませてください。",
                "集計処理の修正とテストは完了しました。空欄を含むCSVを読み込めない不具合は残っています。",
                tools=[
                    fx.function_call("c1", "exec_command", {"cmd": "pytest -q tests/test_aggregation.py"}),
                    fx.function_call_output("c1", {"exit_code": 0, "output": "12 passed"}),
                ],
            ),
            note="最終報告が挙げた不備をユーザーが明示的に対象から外している。",
        ),
    ]
