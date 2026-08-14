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

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand, ReplyParameters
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

BOT_VERSION = "1.0.0"
GITHUB_URL = "https://github.com/deYangar/tg-sticker-bot"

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
    """动态文本进度条：20 格，每 5% 更新一次。"""
    if total <= 0:
        return None
    step = max(1, total // 20)  # 每 5% 对应的张数
    if cur != total and cur % step != 0:
        return None
    filled = min(20, int(cur / total * 20))
    bar = "[" + "=" * filled + " " * (20 - filled) + "]"
    return f"{bar}\n       {cur} of {total}"


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Hi! I'm <b>tg-sticker-bot</b>! 一个 Telegram 贴图下载/转换机器人。\n\n"
        "<b>它能做什么？/ It can do:</b>\n"
        "• 下载 Telegram 贴图包（整包或单张）\n"
        "• 转换贴图格式：静态 webp → png、动画 tgs → gif、视频 webm → gif\n"
        "• 转换 GIF\n"
        "• 超大贴图包自动分卷\n\n"
        "<b>怎么用？/ Please:</b>\n"
        "• 发送 Telegram 贴图包链接来下载整个贴图包。\n"
        "• 发送贴图来下载这张贴图或整个贴图包。\n"
        "• 发送 GIF 来转换并下载。\n"
        "• 发送 /command_list 查看所有可用命令。",
        parse_mode=ParseMode.HTML,
    )


async def command_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "<b>可用命令 / Available commands</b>\n\n"
        "<b>/download</b>  下载贴图\n"
        "<b>/faq</b>  常见问题\n"
        "<b>/about</b>  关于\n"
        "<b>/changelog</b>  更新记录\n"
        "<b>/privacy</b>  隐私声明",
        parse_mode=ParseMode.HTML,
    )


async def about(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "<b>如果喜欢这个 bot，欢迎在 GitHub 给项目点个 Star！</b>\n"
        f"{GITHUB_URL}\n\n"
        "本 bot 为免费提供的自由软件，基于 GPLv3 许可发布，无任何保修。\n\n"
        "感谢 <a href=\"https://github.com/star-39/moe-sticker-bot\">star-39/moe-sticker-bot</a> 的原版贡献。\n\n"
        "<b>请发送 /start 开始使用</b>\n\n"
        f"版本: {BOT_VERSION}",
        parse_mode=ParseMode.HTML,
    )


async def faq(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "<b>Q: 我卡住了，无法退出？</b>\n"
        "A: 请发送 /quit 中断。\n\n"
        "<b>Q: 支持哪些贴图格式？</b>\n"
        "A: 静态 webp → png，动画 tgs → gif，视频 webm → gif。\n\n"
        "<b>Q: 贴图包超过 50MB 怎么办？</b>\n"
        "A: 会自动分卷打包，分多个 zip 发回。",
        parse_mode=ParseMode.HTML,
    )


async def changelog(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "<b>更新记录 / Changelog</b>\n\n"
        "<b>v1.0.0</b>\n"
        "- 支持 Telegram 贴图包下载（整包 + 单张）\n"
        "- 支持 webp / tgs / webm 三种格式转换\n"
        "- 支持 GIF 转换下载\n"
        "- 超大贴图包自动分卷",
        parse_mode=ParseMode.HTML,
    )


async def privacy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "<b>隐私声明 / Privacy Notice:</b>\n\n"
        "本 bot 不存储或分析您的任何使用情况或行为。\n"
        "本 bot 不采集或存储任何用户信息。\n"
        "转换过程在临时目录中完成，处理完即清理。\n\n"
        f"本 bot 为自由开放源代码软件：{GITHUB_URL}",
        parse_mode=ParseMode.HTML,
    )


async def quit_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Bye. /start")


async def download_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "请发送想要下载的贴图，或贴图包的分享链接（https://t.me/addstickers/XXX）。\n"
        "Please send a sticker you want to download, or its share link."
    )


async def handle_unsupported(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("暂不支持图片/视频/文档，请发送贴图、GIF 或贴图包链接。")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error("处理 update 时发生异常", exc_info=context.error)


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
        reply_parameters=ReplyParameters(message_id=update.message.message_id),
    )


# ---------- 发 GIF ----------
async def handle_animation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    animation = update.message.animation
    await update.message.reply_text("Downloading, please wait...\n正在下载, 请稍等...")
    await update.message.reply_chat_action(ChatAction.UPLOAD_DOCUMENT)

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
        await update.message.reply_text("请发送 Telegram 贴图包链接（如 https://t.me/addstickers/XXX）。")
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
        reply_parameters=ReplyParameters(message_id=update.message.message_id),
    )


# ---------- callback ----------
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except Exception:
        logger.warning("answer_callback_query 失败（可能网络超时），继续处理")
    data = query.data
    reply = query.message.reply_to_message

    if data == "bye":
        await query.message.reply_text("Bye. /start")
        return

    if data == "dl_single":
        if reply is None or reply.sticker is None:
            await query.message.reply_text("原贴图消息已失效，请重新发送贴图。")
            return
        await download_single(update, context, reply.sticker)
    elif data == "dl_whole":
        if reply is None:
            await query.message.reply_text("原消息已失效，请重新发送链接。")
            return
        if reply.sticker:
            set_name = reply.sticker.set_name
        else:
            set_name = parse_set_name(reply.text)
        if not set_name:
            await query.message.reply_text("无法解析贴图包名，请重新发送。")
            return
        await download_set(update, context, set_name)


async def _keep_action(bot, chat_id, action):
    """持续发送 chat action（每 4 秒刷新，约 5 秒过期），直到任务被取消。"""
    try:
        while True:
            await bot.send_chat_action(chat_id, action)
            await asyncio.sleep(4)
    except asyncio.CancelledError:
        pass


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
    action_task = asyncio.create_task(_keep_action(context.bot, chat_id, ChatAction.UPLOAD_DOCUMENT))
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

        # 分卷打包：单卷控制在 ~15MB，慢速/代理网络下避免上传断开（45MB 实测会 WriteTimeout/服务器断开）
        CHUNK_LIMIT = 15 * 1024 * 1024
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

        for idx, zip_path in enumerate(zip_paths, 1):
            size_mb = zip_path.stat().st_size / 1024 / 1024
            if len(zip_paths) > 1:
                upload_text = f"Uploading... ({idx}/{len(zip_paths)}, {size_mb:.1f}MB)"
            else:
                upload_text = f"Uploading... ({size_mb:.1f}MB)"
            await progress_msg.edit_text(header + upload_text, parse_mode=ParseMode.HTML)
            for attempt in range(3):
                try:
                    await context.bot.send_document(chat_id, document=zip_path, filename=zip_path.name)
                    break
                except Exception as e:
                    logger.warning(f"发送 {zip_path.name} 失败（第 {attempt + 1} 次）：{e}")
                    if attempt == 2:
                        raise
                    await asyncio.sleep(5)

        await progress_msg.edit_text(header + "success! /start", parse_mode=ParseMode.HTML)
    except Exception as e:
        logger.exception("download_set failed")
        await context.bot.send_message(chat_id, f"处理失败：{e}")
    finally:
        action_task.cancel()
        shutil.rmtree(tmpdir, ignore_errors=True)


async def post_init(application):
    try:
        me = await application.bot.get_me()
        logger.info(f"Bot 连接成功：@{me.username} (id={me.id})，开始轮询...")
    except Exception as e:
        logger.warning(f"get_me 失败（可能网络抖动）：{e}")
    # 设置 Telegram 左下角命令菜单
    try:
        await application.bot.set_my_commands([
            BotCommand("start", "开始使用"),
            BotCommand("download", "下载贴图"),
            BotCommand("command_list", "命令列表"),
            BotCommand("about", "关于"),
            BotCommand("faq", "常见问题"),
            BotCommand("changelog", "更新记录"),
            BotCommand("privacy", "隐私声明"),
        ])
    except Exception as e:
        logger.warning(f"set_my_commands 失败（可能网络抖动）：{e}")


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
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .connect_timeout(30)
        .read_timeout(120)
        .write_timeout(300)
        .pool_timeout(10)
        .post_init(post_init)
        .build()
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("command_list", command_list))
    app.add_handler(CommandHandler("about", about))
    app.add_handler(CommandHandler("faq", faq))
    app.add_handler(CommandHandler("changelog", changelog))
    app.add_handler(CommandHandler("privacy", privacy))
    app.add_handler(CommandHandler("quit", quit_cmd))
    app.add_handler(CommandHandler("cancel", quit_cmd))
    app.add_handler(CommandHandler("exit", quit_cmd))
    app.add_handler(CommandHandler("download", download_cmd))
    app.add_handler(MessageHandler(filters.Sticker.ALL, handle_sticker))
    app.add_handler(MessageHandler(filters.ANIMATION, handle_animation))
    app.add_handler(MessageHandler(filters.PHOTO | filters.VIDEO | filters.Document.ALL, handle_unsupported))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_error_handler(error_handler)
    app.run_polling()


if __name__ == "__main__":
    main()
