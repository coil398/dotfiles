# Deepthink 熟考担当のモデル指定

熟考・統合・十分性確認の担当は既定で Fable を使います。runtime固有の起動方法は各入口に置きます。熟考を親の直接回答だけで完了させません。

## 起動方法

| 実行環境 | 起動時の指定 |
|---|---|
| Claude Code | Agent tool の `model` に `fable`（Agent tool はエイリアスだけを受理する） |
| Cursor | 標準Task（`subagent_type: "generalPurpose"`）の `model` に `claude-fable-5-2-high`。`[effort=…]` は Task が拒否するので使わない |
| それ以外（Codex、Antigravity など） | 共有 `claude` Skill の「熟考」用途から Claude Code を ACP 経由で起動する。model・effort は同Skillの配分表に従う |

## 確認と失敗時

- Fable が受理され、担当がそのモデルで動いたことを起動結果で確認する。Claude Code ではエイリアスの解決先が変わりうるため、担当の transcript に記録された model で確認し、effort は runtime のモデル別設定に従う。Cursor の推論量はモデル ID に含まれ、`[effort=…]` では渡さない
- 以下の枯渇時代替規則を適用する場合を除き、選択したモデル（既定の Fable またはユーザー明示指定モデル）が受理されなかった場合や途中終了した場合は、別modelへ黙って切り替えず、`INCOMPLETE` として理由と再開条件を返す
- ユーザーがモデルを明示した場合、または親runtimeが枯渇時の代替モデルを定める場合は、モデル選択はユーザー明示指定・既定（Fable）・未指定時の枯渇フォールバックの順とし、切り替えたモデルと理由を明示したうえで同じ single / panel の入力と役割referenceを渡して起動できる

## 方式

熟考方式の `single` はFableの独立コンテキスト1つ、`panel` は複数の独立コンテキストを意味する。`single` では担当を1体、`panel` では必要な数の担当を起動します。担当の失敗を別方式や別modelで隠さず、親が再実行の要否を判断します。
