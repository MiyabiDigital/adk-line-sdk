# LINE Bot + Google ADK チュートリアル（FastAPI + ngrok）

このリポジトリは、LINE Messaging API v3 と Google ADK (Agent Development Kit) を連携させ、検索機能付き AI エージェントを LINE Bot として動かすチュートリアル用コードです。Web サーバーには FastAPI を使用し、ngrok を使ってローカル環境をインターネットに公開して動作確認します。

YouTube の解説とあわせて、セットアップから実行までをステップバイステップで学べます。

- YouTubeチャンネル: [AI with Masa](https://www.youtube.com/@aiwithmasa)

## 1. できること・構成概要

- LINE からテキストメッセージを受け取り、Google ADK のエージェントで応答を生成して返信
- Google 検索ツール (`google_search`) を使って最新情報を反映
- Webhook（`/webhook`）で LINE と連携、ヘルスチェック（`/`）で稼働確認
- 長文の自動分割（最大5通・1通あたり約5000文字）に対応

主要ファイル:

```text
adk-line-sdk/
├── main.py                 # FastAPI サーバー / LINE Webhook ハンドラ
├── agent/
│   └── agent.py            # Google ADK のエージェント定義
├── .env.example            # 環境変数のサンプル
└── README.md
```

## 2. `uv` のインストール（パッケージ管理）

`uv` を使用して依存関係を管理します。

- 公式ドキュメント: [docs.astral.sh/uv](https://docs.astral.sh/uv/)

Windows（PowerShell）:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

## 3. 依存ライブラリのセットアップ

プロジェクト直下で以下を実行してください。

```powershell
# 初回のみ（必要に応じて）
uv init

# このチュートリアルに必要な依存関係
uv add fastapi uvicorn line-bot-sdk google-adk google-genai
```

## 4. 環境変数の設定（.env）

`.env.example` をコピーして `.env` を作成し、各値をあなたの環境に合わせて更新してください。

```env
# Google AI Studio で取得した API キー
GOOGLE_GENAI_USE_VERTEXAI="False"
GOOGLE_API_KEY="YOUR_GOOGLE_API_KEY"

# LINE Developers で作成したチャネルの情報
LINE_CHANNEL_ACCESS_TOKEN="YOUR_LINE_CHANNEL_ACCESS_TOKEN"
LINE_CHANNEL_SECRET="YOUR_LINE_CHANNEL_SECRET"
```

API キーの取得先:

- [Google AI Studio](https://aistudio.google.com/app/apikey)
- [LINE Developers](https://developers.line.biz/ja/)

## 5. サーバーの起動（ローカル）

PowerShell で以下を実行します。

```powershell
# 推奨パターン（本リポジトリのエントリポイントは main.py）
uv run --env-file .env python .\main.py

# 代替（Uvicorn で直接起動する場合）
uv run --env-file .env uvicorn main:app --host 0.0.0.0 --port 8080 --reload

# 備考: プロジェクトに app.py がある場合の一般パターン
# uv run --env-file .env python app.py
```

起動後、ブラウザで `http://localhost:8080/` にアクセスすると、下記のような JSON が返れば成功です。

```json
{
  "message": "LINE Bot + Google ADK サーバーが正常に動作しています",
  "status": "running",
  "endpoints": { "webhook": "/webhook", "health": "/" }
}
```

## 6. ngrok で公開 URL を用意する

ngrok をインストールして、公開 URL を発行します。

1. インストール（Windows は Microsoft Store からが簡単）
2. ダッシュボードの案内に従って認証トークンを設定

```powershell
# 例: 認証トークン設定
ngrok config add-authtoken YOUR_NGROK_AUTHTOKEN

# 8080 番ポートを公開
ngrok http 8080
```

“Forwarding” に表示される `https://xxxx.ngrok-free.app` の URL をメモします（この後、LINE の Webhook URL で使用）。

## 7. LINE Developers 側の設定

1. LINE Developers コンソールでプロバイダー/チャネルを作成（Messaging API）
2. 「チャネルシークレット」「チャネルアクセストークン」を取得して `.env` に設定
3. 「Messaging API 設定」>「Webhook 設定」から Webhook URL を登録

Webhook URL の例:

```text
https://<your-ngrok>.ngrok-free.app/webhook
```

1. 「検証」ボタンで成功することを確認
2. 「Webhookの利用」を ON
3. 「Bot情報」のベーシックIDや QR を使って Bot を友だち追加

## 8. 動作確認

1. サーバー（`main.py`）を起動し、ngrok で公開されていることを確認
2. LINE アプリで Bot に「こんにちは」などと送信
3. 応答が返り、PowerShell 側のログ（受信/返信）が出力されれば成功

## 9. 実装のポイント（コード解説）

- `main.py`
  - `FastAPI` による `/`（ヘルスチェック）と `/webhook`（受信口）の実装
  - `WebhookParser` による署名検証（`InvalidSignatureError` をハンドリング）
  - `InMemoryRunner` を使って ADK の `root_agent` を実行（`UserContent` / `Part` を使用）
  - モデル出力（role が `model`）を収集してテキスト結合
  - LINE メッセージ上限に合わせて `_split_text_for_line()` で約 4800 文字ごとに分割し最大 5 通まで返信

- `agent/agent.py`
  - `Agent` を `gemini-2.0-flash` モデルで構築
  - `tools=[google_search]` を指定して最新情報を検索・反映
  - プロンプト（`description` / `instruction`）で回答方針を定義

## 10. トラブルシューティング

- 署名エラー（`Invalid signature`）
  - `.env` の `LINE_CHANNEL_SECRET` が正しいか確認
  - ngrok の URL が更新されていないか（再起動で変わるため、Webhook URL を再登録）

- 応答が返らない / 空になる
  - `GOOGLE_API_KEY` の設定、API 使用権限を確認
  - コンソールログ（PowerShell）にエラーが出ていないか確認

- 5000 文字超の長文
  - 自動分割は最大 5 通まで。超過時は末尾に「(長文のため一部省略しました)」が付与されます

## 11. セキュリティ・運用上の注意

- `.env` を公開リポジトリにコミットしないでください
- 本チュートリアルでは簡略化のため `session_id = user_id` としています。実運用では永続ストレージや適切なセッション設計を検討してください
- エラー処理やリトライ、レート制限、ログマスキング等は要件に応じて強化してください

## 12. ライセンス

このコードは教育目的のサンプルです。運用環境で使用する際は、各サービスの利用規約・制限・セキュリティ要件に従ってください。

