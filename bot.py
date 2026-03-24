import os
import logging
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes
import anthropic

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
ALLOWED_USER_IDS = os.getenv("ALLOWED_USER_IDS", "")

client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

# 사용자별 대화 히스토리 저장
conversation_history: dict[int, list] = {}


def is_allowed(user_id: int) -> bool:
    if not ALLOWED_USER_IDS.strip():
        return True
    allowed = [int(uid.strip()) for uid in ALLOWED_USER_IDS.split(",") if uid.strip()]
    return user_id in allowed


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    conversation_history[user_id] = []
    await update.message.reply_text(
        "안녕하세요! Claude AI 봇입니다.\n"
        "메시지를 보내면 Claude가 답변합니다.\n\n"
        "/reset - 대화 초기화\n"
        "/help - 도움말"
    )


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    conversation_history[user_id] = []
    await update.message.reply_text("대화 히스토리가 초기화되었습니다.")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Claude AI 텔레그램 봇 사용법:\n\n"
        "• 메시지를 입력하면 Claude가 답변합니다.\n"
        "• 대화 히스토리가 유지되어 문맥을 기억합니다.\n\n"
        "/start - 봇 시작 및 대화 초기화\n"
        "/reset - 대화 히스토리 초기화\n"
        "/help - 이 도움말"
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if not is_allowed(user_id):
        await update.message.reply_text("접근 권한이 없습니다.")
        return

    user_text = update.message.text

    if user_id not in conversation_history:
        conversation_history[user_id] = []

    conversation_history[user_id].append({"role": "user", "content": user_text})

    # 타이핑 표시
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, action="typing"
    )

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=2048,
            messages=conversation_history[user_id],
        )

        assistant_reply = response.content[0].text
        conversation_history[user_id].append(
            {"role": "assistant", "content": assistant_reply}
        )

        # 텔레그램 메시지 최대 길이(4096자) 처리
        if len(assistant_reply) <= 4096:
            await update.message.reply_text(assistant_reply)
        else:
            for i in range(0, len(assistant_reply), 4096):
                await update.message.reply_text(assistant_reply[i:i+4096])

    except anthropic.APIError as e:
        logger.error(f"Anthropic API 오류: {e}")
        await update.message.reply_text(f"Claude API 오류가 발생했습니다: {e}")
    except Exception as e:
        logger.error(f"예상치 못한 오류: {e}")
        await update.message.reply_text("오류가 발생했습니다. 잠시 후 다시 시도해주세요.")


def main():
    if not TELEGRAM_TOKEN:
        raise ValueError("TELEGRAM_BOT_TOKEN 환경변수가 설정되지 않았습니다.")
    if not ANTHROPIC_API_KEY:
        raise ValueError("ANTHROPIC_API_KEY 환경변수가 설정되지 않았습니다.")

    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("봇 시작...")
    app.run_polling()


if __name__ == "__main__":
    main()
