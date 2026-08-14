"""Telegram 贴图转换 Bot（精简版，仅 TG 贴图下载/转换）。

交互流程（对齐 moe-sticker-bot）：
- 发贴图包链接 → 确认 Yes/No 按钮
- 点 Yes → "Preparing stickers..." + 贴图包信息 + 进度条 → success! /start
- 发贴图 → 选择「下载这张 / 下载整个包」
- 发 GIF → "Downloading, please wait..." + 转 GIF 打包发回
"""
import asyncio
import html
import logging
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import convert

logger = logging.getLogger(__name__)
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")


def parse_set_name(text: str) -> str:
    """从贴图包链接或名称中提取 set name。"""
    text = text.strip()
    if "/" in text:
        text = text.split("/")[-1]
    text = text.split("?")[0].lstrip("@")
    return text


def sticker_kind(sticker) -> str:
    """判断贴图类型：webp | tgs | webm。"""
    if sticker.is_video:
        return "webm"
    if sticker.is_animated:
        return "tgs"
    return "webp"


def safe_emoji(s: str) -> str:
    """清理 emoji，去掉文件名非法字符。"""
    if not s:
        return "sticker"
    s = s.replace("/", "").replace("\\", "").replace(":", "").strip()
    return s or "sticker"


def esc(s: str) -> str:
    """HTML 转义，用于 parse_mode=HTML。"""
    return html.escape(s or "")


def progress_bar(cur: int, total: int):
    """复刻原作者的文本进度条（5 档）。"""
    if cur == 1:
        return f"[=>                  ]\n       {cur} of {total}"
    if cur == int(0.25 * total):
        return f"[====>               ]\n       {cur} of {total}"
    if cur == int(0.5 * total):
        return f"[=========>          ]\n       {cur} of {total}"
    if cur == int(0.75 * total):
        return f"[==============>     ]\n       {cur} of {total}"
    if cur == total:
        return f"[====================]\n       {cur} of {total}"
    return None


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "发贴图包链接（https://t.me/addstickers/XXX）、贴图或 GIF，我会帮你下载并转换。\n"
        "Send me a sticker set link, a sticker, or a GIF."
    )


# ---------- 发贴图 → 选择 ----------
async def handle_sticker(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("Download this sticker/下载这张贴图", callback_data="dl_single")],
        [InlineKeyboardButton("Download sticker set/下载整个贴图包", callback_data="dl_whole")],
    ])
    await update.message.reply_text(
        "You can download this sticker or the whole sticker set, please select below.\n"
        "您可以下载这张贴图，或者它所属的整个贴图包，请选择：",
        reply_markup=keyboard,
    )


# ---------- 发 GIF ----------
async def handle_animation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    animation = update.message.animation
    await update.message.reply_text("Downloading, please wait...\n正在下载, 请稍等...")

    tmpdir = Path(tempfile.mkdtemp(prefix="msb_"))
    try:
        f = await animation.get_file()
        src = tmpdir / f"animation_{animation.file_unique_id}.mp4"
        await f.download_to_drive(src)
        dst = await asyncio.to_thread(convert.video_to_gif, src, src.with_suffix(".gif"))
        zip_path = tmpdir / f"{animation.file_unique_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(dst, arcname=Path(dst).name)
        await update.message.reply_document(document=zip_path, filename=zip_path.name)
    except Exception as e:
        logger.exception("handle_animation failed")
        await update.message.reply_text(f"转换失败：{e}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ---------- 发链接 → 确认 ----------
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if "t.me" not in text:
        return
    set_name = parse_set_name(text)
    if not set_name:
        return
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("Yes", callback_data="dl_whole")],
        [InlineKeyboardButton("No", callback_data="bye")],
    ])
    await update.message.reply_text(
        "You can download this sticker set. Press Yes to continue.\n"
        "您可以下载这个贴图包，按 Yes 继续。",
        reply_markup=keyboard,
    )


# ---------- callback ----------
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    reply = query.message.reply_to_message

    if data == "bye":
        await query.message.reply_text("Bye. /start")
        return

    if data == "dl_single":
        await download_single(update, context, reply.sticker)
    elif data == "dl_whole":
        if reply.sticker:
            set_name = reply.sticker.set_name
        else:
            set_name = parse_set_name(reply.text)
        await download_set(update, context, set_name)


# ---------- 单张贴图下载 ----------
async def download_single(update, context, sticker):
    chat_id = update.effective_chat.id
    kind = sticker_kind(sticker)

    await context.bot.send_chat_action(chat_id, ChatAction.UPLOAD_DOCUMENT)
    tmpdir = Path(tempfile.mkdtemp(prefix="msb_"))
    try:
        f = await sticker.get_file()
        src = tmpdir / f"{sticker.file_unique_id}.{kind}"
        await f.download_to_drive(src)
        dst = await asyncio.to_thread(convert.convert_sticker, src, kind)

        if kind in ("webm", "tgs"):
            zip_path = tmpdir / f"{sticker.file_unique_id}.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.write(dst, arcname=dst.name)
            await context.bot.send_document(chat_id, document=zip_path, filename=zip_path.name)
        else:
            await context.bot.send_document(chat_id, document=dst, filename=dst.name)
    except Exception as e:
        logger.exception("download_single failed")
        await context.bot.send_message(chat_id, f"转换失败：{e}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


# ---------- 整包下载 ----------
async def download_set(update, context, set_name):
    chat_id = update.effective_chat.id
    try:
        ss = await context.bot.get_sticker_set(set_name)
    except Exception as e:
        await context.bot.send_message(chat_id, "Wrong sticker or link!\n贴图或链接错误!")
        return

    total = len(ss.stickers)

    header = (
        "Preparing stickers, please wait...\n正在准备贴图, 请稍后...\n\n"
        f"TG ID: <code>{esc(ss.name)}</code>\n"
        f"TG Title: <a href=\"https://t.me/addstickers/{esc(ss.name)}\">{esc(ss.title)}</a>\n\n"
        "<b>Progress / 进展</b>\n"
    )
    progress_msg = await context.bot.send_message(
        chat_id, header + "<code>...</code>", parse_mode=ParseMode.HTML
    )

    tmpdir = Path(tempfile.mkdtemp(prefix="msb_"))
    try:
        converted = []
        for i, sticker in enumerate(ss.stickers, 1):
            kind = sticker_kind(sticker)
            f = await sticker.get_file()
            src = tmpdir / f"{i:03d}.{kind}"
            await f.download_to_drive(src)
            dst = await asyncio.to_thread(convert.convert_sticker, src, kind)
            final = tmpdir / f"{i:03d}_{safe_emoji(sticker.emoji)}{dst.suffix}"
            dst.rename(final)
            converted.append(final)

            bar = progress_bar(i, total)
            if bar:
                await progress_msg.edit_text(
                    header + f"<code>{bar}</code>", parse_mode=ParseMode.HTML
                )

        # 分卷打包：单卷控制在 ~45MB，避免超 50MB 上传上限
        CHUNK_LIMIT = 45 * 1024 * 1024
        chunks = []
        current = []
        current_size = 0
        for fpath in converted:
            fsize = fpath.stat().st_size
            if current and current_size + fsize > CHUNK_LIMIT:
                chunks.append(current)
                current = []
                current_size = 0
            current.append(fpath)
            current_size += fsize
        if current:
            chunks.append(current)

        zip_paths = []
        for idx, chunk in enumerate(chunks, 1):
            zip_name = f"{set_name}.zip" if len(chunks) == 1 else f"{set_name}_part{idx}of{len(chunks)}.zip"
            zip_path = tmpdir / zip_name
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for fpath in chunk:
                    zf.write(fpath, arcname=fpath.name)
            zip_paths.append(zip_path)

        await progress_msg.edit_text(header + "Uploading...", parse_mode=ParseMode.HTML)
        for zip_path in zip_paths:
            await context.bot.send_document(chat_id, document=zip_path, filename=zip_path.name)

        await progress_msg.edit_text(header + "success! /start", parse_mode=ParseMode.HTML)
    except Exception as e:
        logger.exception("download_set failed")
        await context.bot.send_message(chat_id, f"处理失败：{e}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def post_init(application):
    me = await application.bot.get_me()
    logger.info(f"Bot 连接成功：@{me.username} (id={me.id})，开始轮询...")


def main():
    if not BOT_TOKEN:
        raise RuntimeError("未设置 BOT_TOKEN 环境变量")
    logging.basicConfig(
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        level=logging.INFO,
    )
    # httpx 的 INFO 日志会打印含 token 的完整请求 URL，降级避免泄露
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logger.info("Telegram 贴图转换 bot 启动中...")
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(MessageHandler(filters.Sticker.ALL, handle_sticker))
    app.add_handler(MessageHandler(filters.ANIMATION, handle_animation))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.run_polling()


if __name__ == "__main__":
    main()
