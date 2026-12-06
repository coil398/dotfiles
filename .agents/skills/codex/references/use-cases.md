# Codex 用途別カタログ

この文書はCodexに依頼する仕事の選択と受け渡しに使います。親は用途を選び、該当節と必要な専門資料の実体絶対pathをPROMPTへ含めます。runner経由のCodexは渡された節と専門資料を自分で読み、親のSkill読込状態や同名Skillの自動発見には依存しません。runner経由では子を起動できず、共有`codex` SkillもCodex runtimeで無効化されています。

## 用途一覧

| 用途 | 目的 | 配分 | 担当Codexの参照 |
|---|---|---|---|
| [アーキテクチャ検討](#アーキテクチャ検討) | 実装前の構造・責務・依存を検討する | `architecture` | [pre-implementation.md](../../code-review-guidance/references/pre-implementation.md)と必要な専門観点 |
| [独立レビュー](#独立レビュー) | 差分を要件・実装の両面から独立評価する | `review`（複数サービス・runtimeにまたがる差分は`review_wide`） | [code-review-guidance/SKILL.md](../../code-review-guidance/SKILL.md)、観点別手順、[result-contract.md](../../code-review-guidance/references/result-contract.md) |
| [UI確認](#ui確認) | 画面の見た目・状態・遷移に問題がないか確認する | `review`（複数サービス・runtimeにまたがる差分は`review_wide`） | [ui-ux.md](../../code-review-guidance/references/ui-ux.md)、[ui-ux-principles.md](../../code-review-guidance/references/ui-ux-principles.md)、[result-contract.md](../../code-review-guidance/references/result-contract.md) |
| 資料の突き合わせ | 親が指定した問いについて複数資料の記述・出典・食い違いをまとめる | `synthesis` | [explorer.md](../../research/references/explorer.md) |
| [コード調査](#コード調査) | コードを読み、実行経路や仕組みを整理する | `worker`（`medium`） | [explorer.md](../../research/references/explorer.md) |
| [一般相談・第二意見](#一般相談・第二意見) | 明確な問いに根拠付きで回答する | `expert` | 必要に応じ[explorer.md](../../research/references/explorer.md)等 |
| [範囲を決めた実装](#範囲を決めた実装) | 親が挙動・変更範囲・期待値を確定した狭い実装を行いfocused checkを行う | `worker`、条件統合が必要なら`expert` | [implementation-delegation.md](../../delegation/references/implementation-delegation.md#既定の実装担当) |
| [分析・仮説](#分析・仮説) | 事実、推測、代替説明、反証条件を分ける | `expert` | [thinker.md](../../research/references/thinker.md)、[hypothesizer.md](../../research/references/hypothesizer.md)、必要に応じ[explorer.md](../../research/references/explorer.md) |
| [debug](#debug) | 症状を実測し、原因を特定して、許可された場合に最小修正と再確認を行う | 単一原因は`review`、複数原因は`expert_multi`、サービス横断は`review_wide` | 必要な探索reference、[test-procedure.md](../../tester/references/test-procedure.md)、[result-contract.md](../../code-review-guidance/references/result-contract.md) |
| 指定手順の実行・回収 | 親が指定した入力・コマンド・終了条件に従い、ログと実測値を返す | `worker` | [担当条件](../../delegation/references/implementation-delegation.md#既定の実装担当) |
| [テスト・動作検証](#テスト・動作検証) | 独立に確認方法を選び、受入条件を実測する | `review` | [test-procedure.md](../../tester/references/test-procedure.md)と[result-contract.md](../../code-review-guidance/references/result-contract.md) |

## アーキテクチャ検討

実装全体へ波及する構造・責務境界・依存・移行方法の案を、具体的な失敗経路や反例から検討します。実装や最終受入は行いません。

- 親が渡す: repoと対象版、要件、確認済み事実、親の暫定案、検討対象、重要な制約。
- Codexが返す: 守る条件と適用箇所、`path:line`等の根拠、破った場合の不利益、確認方法、反例、未決定。
- 読む: [pre-implementation.md](../../code-review-guidance/references/pre-implementation.md)と今回の判断に必要な[architecture](../../code-review-guidance/references/architecture.md)等の観点別reference。親用のPIR²進行・配分手順は渡しません。

## 独立レビュー

指定された差分を要件と実装の両面から調べ、具体的で再現可能な欠陥を探します。先行レビューの結論を受け取らず、独立に評価します。

- 親が渡す: repo、base/headまたは差分、対象版、要件・受入条件、対象scope、重点観点、関連資料。実装者の会話や別評価者の結論は渡しません。
- Codexが返す: `COVERAGE` / `VERDICT`、根拠付き指摘、未確認範囲、担当外の重要事項（ある場合）。
- 読む: [code-review-guidance/SKILL.md](../../code-review-guidance/SKILL.md)にある観点別referenceの対応表から選んだ資料と、[result-contract.md](../../code-review-guidance/references/result-contract.md)。レビュー進行と結果統合は親が所有します。

## UI確認

画面の見た目や操作に「変なところ」がないか、指定されたscreenと状態を実画面、スクリーンショット、動画、または許可された操作証拠から確認します。差分がなくても、指定screenを確認できる依頼に使えます。UIを修正する場合は別途明示されたscopeだけを扱います。

- 親が渡す: screenと対象build/version、確認条件、解像度・端末・platform、期待仕様やdesignがあればその資料、利用可能な画像・動画・実画面証拠、許可された操作範囲。
- Codexが確認する: 欠け・重なり・余白・整列・色・文字・視覚階層・空/読込/成功/失敗等の状態表示・遷移。指定された観点と証拠から具体的な問題を挙げます。
- Codexが返す: 既存のreview結果契約に従った、根拠と確認範囲、未確認を含む結果。スクリーンショットのみの視覚確認と実操作・遷移の確認を区別します。静的codeだけで見た目や操作を確認済みとせず、実機や必要な画像にアクセスできない範囲は未確認とします。
- 読む: [code-review-guidance/SKILL.md](../../code-review-guidance/SKILL.md)、[ui-ux.md](../../code-review-guidance/references/ui-ux.md)、[ui-ux-principles.md](../../code-review-guidance/references/ui-ux-principles.md)、[result-contract.md](../../code-review-guidance/references/result-contract.md)。特定の操作toolを必須化せず、許可されていない画面操作は行いません。

## コード調査

コードから確認できる呼び出し経路や状態の扱いを整理します。原因の推論は「分析・仮説」、設計判断は「一般相談・第二意見」で依頼します。

- 親が渡す: 問い、対象repoと版、調査範囲、確認済み事実。
- Codexが返す: 確認した事実と `path:line`、未確認範囲。
- 読む: [explorer.md](../../research/references/explorer.md)。
- 起動: `worker`（Luna / `medium`）を選び、`--sandbox read-only` を指定します。

## 一般相談・第二意見

明確な問いに対して対象資料や実装を読み、根拠を付けて回答します。調査・仮説形成が主目的なら、親は`research` Skillで問いと調査範囲を定めます。

- 親が渡す: 問い、対象と版、関係するfile・資料、確認済みの事実、答えに必要な判断。
- Codexが返す: `ANSWER`、`EVIDENCE`、`RISKS`、`NEXT_CHECKS`。不足情報が回答を妨げる場合は`BLOCKED`を含めます。
- 読む: コード・資料の探索には[explorer.md](../../research/references/explorer.md)、技術資料の比較には[tech-validator.md](../../research/references/tech-validator.md)など、問いに必要な担当referenceだけを選びます。親用の`research/SKILL.md`は渡しません。

## 範囲を決めた実装

明示された要件を割当scope内で実装し、受入条件に直結するfocused checkを行います。計画・所有範囲・最終受入は親が持ちます。

- 親が渡す: repoと対象版、目的、所有・許可範囲、変更禁止範囲、依存、受入条件、実行するfocused check。
- 問題を見つけたら: 親が渡した前提・要件・設計・手順に誤りや矛盾がある、そのとおりに実装すると受入条件を満たせない、または正しさ・security・data loss・既存挙動の退行といった実害が出ると判断した場合は、その問題に依存する変更を進めず、方針の変更やscopeの拡大を自分で決めません。問題に依存しない部分だけを仕上げ、`CONSULT` を返して終了します。
- Codexが返す: 変更file、実施した確認と結果、未確認・阻害要因。差し戻す場合は `CONSULT` に、見つけた問題、根拠（`path:line` や実測値）、影響、取りうる対応と推奨案、進めずに止めた作業を書きます。
- 読む: [implementation-delegation.md](../../delegation/references/implementation-delegation.md#既定の実装担当)で担当条件を確認します。一般実装に親用の進行Skillを渡しません。

## 分析・仮説

具体的な問いに関するコード・記録・資料を調べ、確認事実、推測、複数の説明、反証可能性を分けます。調査・仮説形成自体が依頼の中心なら、親は`/research`を使って問いと範囲を定めます。

- 親が渡す: 問い、対象と版、調査範囲、観測事実、必要な根拠と反証条件。
- Codexが返す: 根拠、不確実性、代替仮説、反証条件、次の確認。
- 読む: 分析には[thinker.md](../../research/references/thinker.md)、仮説には[hypothesizer.md](../../research/references/hypothesizer.md)、資料の探索には[explorer.md](../../research/references/explorer.md)を必要な範囲で読みます。親用の`research/SKILL.md`は渡しません。

## テスト・動作検証

指定された受入条件を実測するため、既存テストや必要な動作確認を選んで実行し、確認範囲を記録します。

- 親が渡す: repoと対象版、受入条件、`TEST_SCOPE`、許可された環境と出力先、必要な通常導線。
- Codexが返す: 実行コマンドと結果、受入条件との対応、未確認範囲、副作用。
- 読む: [test-procedure.md](../../tester/references/test-procedure.md)と[result-contract.md](../../code-review-guidance/references/result-contract.md)。親用の`tester/SKILL.md`は渡さず、テスト実行者が判定契約に基づく実測を返します。設計判断や原因分析はテスト起動の軽量化と分けます。

## debug

症状・再現条件・期待結果から始め、実測、失敗層、根本原因を確認します。親が調査のみか修正まで含むかを決め、担当Codexは指定された許可scopeを守ります。原因が未確定なら、修正済みとせず、観測事実・仮説・不足情報や阻害要因を区別して返します。

- 親が渡す: 症状、再現手順と期待結果、対象repo/version、許可scope、調査のみか修正を含むか、禁止範囲、受入条件と可能なら確認コマンド。
- Codexが行う: ログ・再現・コードから実際の失敗層と原因を調べ、許可された場合だけ原因に対応する最小修正を行います。修正を含む場合は元の再現確認と根本原因に対応する回帰確認を行います。
- Codexが返す: 実測した事実と根拠、失敗層、確定した原因または未確定の仮説、変更した場合は実差分と確認結果、未確認や阻害要因。推測だけで原因確定・修正済みと扱いません。
- 読む: 必要なコード・資料探索には[explorer.md](../../research/references/explorer.md)、確認には[test-procedure.md](../../tester/references/test-procedure.md)と[result-contract.md](../../code-review-guidance/references/result-contract.md)を使います。親用の[debug/SKILL.md](../../debug/SKILL.md)全体を担当へ渡して親の進行を再起動しません。

## モデルと推論量

次の表がCodex依頼で使う用途別標準配分の唯一の正本です。標準から外す判断は親が行い、runnerは選び直しません。

| 配分 | model / effort | 適用 |
|---|---|---|
| `worker` | `gpt-6-luna` / `medium`または`high` | コード調査（`medium`）、親が手順と完了条件を具体化した実装・実行・観測・回収 |
| `synthesis` | `gpt-6.1-terra` / `medium` | 複数資料の照合・整理。結論の採否は親が決める |
| `review` | `gpt-6.2-sol` / `high` | 独立レビュー、テスト・動作検証、UI確認、単一原因の debug |
| `architecture` / `review_wide` | `gpt-6.2-astra` / `medium` | アーキテクチャ検討、複数サービス・runtimeにまたがる差分のレビューと debug |
| `expert` | `gpt-6.2-sol` / `medium` | 一般相談・分析・仮説、難しい独立作業、複数条件の統合 |
| `expert_multi` | `gpt-6.2-sol` / `xhigh` | 複数の原因が絡む根本原因の調査 |
| `expert_max` | `gpt-6.2-sol` / `max` | 親が明示した最難の単一問題に限る |
| `implementation handoff` | `gpt-6.2-sol` / `high` | Luna、およびAntigravity親のSonnetからの引き継ぎ。条件は[implementation-delegation SSOT](../../delegation/references/implementation-delegation.md#既定の実装担当)に従う |

`worker`のeffortは、定型編集・指定手順の実行で`medium`、仕様が確定した実装で`high`を目安にします。挙動・範囲・期待値が未確定の相談や分析は`expert`へ、条件統合が必要な実装も`expert`へ渡します。model名とCLIで利用可能なeffortの確認方法は共有Skillの[model と effort](../SKILL.md#model-と-effort)に従います。

## 入力・返却の受け渡し

- 用途節に書かれた入力だけで不足する対象版、scope、制約、受入条件は親がPROMPTで補います。
- 専門資料は必要なものだけ選び、その実体絶対pathを渡します。専門本文の再掲や親用の進行Skillを担当Codexへ渡しません。
- 相談、アーキテクチャ事前検討、レビュー、検証はそれぞれ既存原本の返却規則を使います。アーキテクチャ検討にレビューの合否契約を適用しません。
- runnerの完了状態は[runner reference](runner.md)で確認します。実際の受入は用途ごとの返却だけでなく、親による対象diff・証拠との照合で決まります。
