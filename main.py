
import os
import logging

# --- FastAPI から必要なクラスをインポート ---
from fastapi import FastAPI, Request, HTTPException

# --- Google ADKのコアコンポーネントをインポート ---
from google.adk.runners import InMemoryRunner
from google.genai.types import UserContent, Part
from agent.agent import root_agent  # agent.pyで定義したエージェント

# --- LINE Bot SDK v3から必要なクラスをインポート ---
from linebot.v3.webhook import WebhookParser
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    ReplyMessageRequest,
    TextMessage
)
from linebot.v3.webhooks import MessageEvent, TextMessageContent

# --- ロガーの設定（デバッグ用） ---
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- FastAPIアプリケーションの初期化 ---
app = FastAPI(title="LINE Bot + Google ADK", description="AIエージェントを使ったLINE Bot")
logger.info("FastAPI app created.")

# --- 環境変数からLINEの認証情報を取得 ---
# LINE Developer Consoleで取得した認証情報を.envファイルに設定してください
# LINE_CHANNEL_SECRET=your_channel_secret
# LINE_CHANNEL_ACCESS_TOKEN=your_channel_access_token
channel_secret = os.getenv("LINE_CHANNEL_SECRET")
channel_access_token = os.getenv("LINE_CHANNEL_ACCESS_TOKEN")

# 認証情報が設定されているかチェック
if not channel_secret or not channel_access_token:
    logger.error("LINE_CHANNEL_SECRET と LINE_CHANNEL_ACCESS_TOKEN を.envファイルに設定してください")
    logger.error("LINE Developer Consoleで取得した認証情報を使用してください")
    exit()

# --- LINE Bot SDK v3の初期化 ---
configuration = Configuration(access_token=channel_access_token)
parser = WebhookParser(channel_secret)
logger.info("LINE Bot SDK initialized.")

# --- Google ADK Runnerの初期化 ---
# メモリ内でエージェントを実行するランナーを作成
adk_runner = InMemoryRunner(
    agent=root_agent,  # agent.pyで定義したエージェント
    app_name="agent"
)
logger.info("Google ADK Runner initialized.")

# --- Webhookエンドポイントの定義 ---
# LINEからのメッセージを受信するエンドポイント
# ngrokで公開したアドレスの /webhook にアクセスが来ます
@app.post("/webhook")
async def webhook(request: Request):
    """
    LINEからのWebhookリクエストを受信して処理するエンドポイント
    
    手順:
    1. LINEからの署名を検証
    2. リクエストボディを取得
    3. メッセージをパース
    4. テキストメッセージの場合はhandle_messageで処理
    """
    # 1. LINEからの署名を取得（セキュリティチェック用）
    signature = request.headers.get('X-Line-Signature')
    if not signature:
        logger.error("署名ヘッダーがありません")
        raise HTTPException(status_code=400, detail="X-Line-Signature header not found")

    # 2. リクエストボディを取得
    body = await request.body()
    
    try:
        # 3. LINE Bot SDKでメッセージをパース（署名検証含む）
        events = parser.parse(body.decode(), signature)
        logger.info(f"メッセージを受信しました: {len(events)}件")
    except InvalidSignatureError:
        # 署名が無効な場合はエラーを返す
        logger.warning("署名が無効です。Channel Secretを確認してください")
        raise HTTPException(status_code=400, detail="Invalid signature")

    # 4. 受信したイベントをループ処理
    for event in events:
        # テキストメッセージイベントのみ処理
        if isinstance(event, MessageEvent) and isinstance(event.message, TextMessageContent):
            await handle_message(event)

    return {"status": "ok"}

# --- LINEの制限に合わせて長文を分割するヘルパー関数 ---
def _split_text_for_line(text: str, max_len: int = 4800):
    """
    LINEの仕様で安全に送信できる長さ（約5000文字以下）に分割します。
    可能な限り段落（改行）単位で分割し、1段落が制限を超える場合は
    強制的にスライスして分割します。
    """
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_len:
        return [text]

    chunks = []
    buffer = ""
    for para in text.split("\n"):
        candidate = (buffer + "\n" if buffer else "") + para
        if len(candidate) <= max_len:
            buffer = candidate
        else:
            if buffer:
                chunks.append(buffer)
                buffer = para
            else:
                # 1段落がmax_lenを超える場合は強制的に分割
                start = 0
                while start < len(para):
                    chunks.append(para[start:start + max_len])
                    start += max_len
                buffer = ""
    if buffer:
        chunks.append(buffer)
    return chunks

# --- テキストメッセージイベントを処理するハンドラー関数 ---
async def handle_message(event: MessageEvent):
    """
    ユーザーからのテキストメッセージを受信して、Google ADKエージェントで処理し、LINEに返信する
    
    処理の流れ:
    1. ユーザーIDとメッセージを取得
    2. ADKセッションの確認・作成
    3. エージェントにメッセージを送信して応答を取得
    4. LINEに返信
    """
    # 1. LINEイベントからユーザー情報を取得
    user_id = event.source.user_id
    user_message = event.message.text
    reply_token = event.reply_token

    logger.info(f"ユーザー {user_id} からメッセージを受信: {user_message}")

    try:
        # 2. --- ADKセッションの管理 ---
        # セッションはユーザーとの会話履歴を保持するために使用
        session = await adk_runner.session_service.get_session(
            app_name=adk_runner.app_name,
            user_id=user_id,
            session_id=user_id  # このアプリでは簡単にuser_idをsession_idとして使用
        )
        
        if session is None:
            logger.info(f"ユーザー {user_id} の新しいセッションを作成します")
            session = await adk_runner.session_service.create_session(
                app_name=adk_runner.app_name,
                user_id=user_id,
                session_id=user_id
            )
        else:
            logger.info(f"ユーザー {user_id} の既存セッションを使用します")

        # 3. --- Google ADKエージェントの実行 ---
        # ユーザーのメッセージをADKエージェントに送信
        agent_events = adk_runner.run_async(
            user_id=user_id,
            session_id=user_id,
            new_message=UserContent(parts=[Part(text=user_message)]),  # ADK形式のメッセージオブジェクト
        )

        # 4. --- エージェントの応答を処理 ---
        final_response = ""
        collected_texts = []  # ストリーミングされたイベントからモデルのテキスト部分をすべて収集
        async for agent_event in agent_events:
            # role が 'model' の内容を優先し、すべてのテキスト部分を収集
            content = getattr(agent_event, "content", None)
            if content and getattr(content, "role", None) == "model":
                parts = getattr(content, "parts", None) or []
                for part in parts:
                    text = getattr(part, "text", None)
                    if text:
                        collected_texts.append(text)
        
        # 収集したテキストを結合して最終応答を作成
        if collected_texts:
            final_response = "\n\n".join([t.strip() for t in collected_texts if t is not None]).strip()
            logger.info(f"エージェントからの応答: {final_response[:50]}...")  # 最初の50文字をログ出力
        
        # 応答が空の場合のエラーハンドリング
        if not final_response:
            logger.warning("エージェントからの応答が空でした")
            final_response = "申し訳ありません、応答を生成できませんでした。もう一度お試しください。"

        # 5. --- LINEに返信 ---
        # 応答をLINEの仕様に合わせて分割（約5000文字上限、最大5通まで）
        chunks = _split_text_for_line(final_response)
        if not chunks:
            chunks = [final_response]
        messages = [TextMessage(text=c) for c in chunks[:5]]
        if len(chunks) > 5:
            # 長文のため一部省略した旨を最後のメッセージに追記
            messages[-1].text = messages[-1].text + "\n\n(長文のため一部省略しました)"

        # LINE Bot SDK v3 を使って返信を送信
        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            line_bot_api.reply_message(
                ReplyMessageRequest(
                    reply_token=reply_token,
                    messages=messages
                )
            )
            logger.info(f"ユーザー {user_id} に返信しました")

    except Exception as e:
        logger.error(f"ユーザー {user_id} のメッセージ処理中にエラーが発生: {e}", exc_info=True)
        
        # エラー時もユーザーに応答を送信
        try:
            with ApiClient(configuration) as api_client:
                line_bot_api = MessagingApi(api_client)
                line_bot_api.reply_message(
                    ReplyMessageRequest(
                        reply_token=reply_token,
                        messages=[TextMessage(text="申し訳ありません、エラーが発生しました。しばらくしてから再度お試しください。")]
                    )
                )
        except Exception as reply_error:
            logger.error(f"エラーメッセージの送信にも失敗: {reply_error}")

# --- サーバー起動確認用のルートエンドポイント ---
@app.get("/")
def read_root():
    """
    サーバーが正常に動作しているか確認するためのエンドポイント
    ブラウザで http://localhost:8080 にアクセスして確認できます
    """
    logger.info("Root endpoint '/' was called.")
    return {
        "message": "LINE Bot + Google ADK サーバーが正常に動作しています",
        "status": "running",
        "endpoints": {
            "webhook": "/webhook",
            "health": "/"
        }
    }

if __name__ == "__main__":
    import uvicorn
    # サーバーを起動
    # --reload=True は開発時にコード変更を自動で反映します
    uvicorn.run("main:app", host="0.0.0.0", port=8080, reload=True)
