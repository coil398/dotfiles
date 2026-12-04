# 名前付きセッションと Drive

Drive のデータを読む計算は、名前付きのセッション 1 台を立て、Drive をマウントして使い回す。同じ名前のセッションでは、カーネルの状態とマウントが `colab exec` の呼び出しをまたいで残る。

## 準備

- CLI は `uv tool install google-colab-cli --with keyrings.alt` で入れる。`keyrings.alt` が無いと OAuth token が保存されず、毎回認証を求められる。
- `colab new` が HTTP 411（Length Required）で失敗したら、egress proxy が `Content-Length: 0` の POST を落としている。`colab_cli/client.py` の `_post_assignment` で `data=b"{}"` を送るように直す。CLI を入れ直すとこの直しは消える。

## セッションを立てる

1. `colab sessions` で既存のセッションを見る。自分の作業用の名前付きセッションが動いていれば、それを使う。他の作業のセッションには触らない。
2. 無ければ `colab new -s <名前> --high-mem` で 1 台立てる。job ごとに新しい VM を立てない。
3. `colab drivemount -s <名前>` を 1 回だけ実行する。
   - Drive の同意は Google の仕様で VM ごとに要る。回避の手段は無いので、同意は立てた 1 台に 1 回で済ませる。
   - 同意の URL は、エージェント自身が操作するブラウザで開いて許可する。ユーザーに URL を開かせない。
   - 許可した後に CLI の `Press Enter` へ改行を送ると、マウントが進む。
   - カーネルの `drive.mount()` が失敗したら、`drive.mount("/content/drive", timeout_ms=600000)` で再び試す。DriveFS の最初の同期には約 10 分かかる。

## 計算を回す

- 入力は、NAS や minis の側から rclone で Drive に置いておき、VM では `/content/drive/MyDrive/...` から読む。GB 単位のデータを `colab upload` で流さない。
- コードと小さなファイル（wheel、script、設定）は `colab upload -s <名前>` で送り、`colab exec -s <名前> -f <script>.py` で実行する。shell は `colab exec` の `!` 行か `%%bash` で書く。
- 成果物は Drive に書き戻す。手元で使う小さなファイルだけ `colab download -s <名前>` で回収する。
- 実行の前後に `colab usage` を読み、消費した計算ユニットを報告する。残高の差には同じ account の他のセッションの消費も入るので、自分のセッションの時間と単価からの見積もりも添える。
- 作業が終わり、続けて使う予定が無いときは `colab stop -s <名前>` で止め、`colab sessions` で消えたことを確かめる。
