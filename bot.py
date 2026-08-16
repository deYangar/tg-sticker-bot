"""Telegram 贴图转换 Bot（精简版，仅 TG 贴图下载/转换）。

交互流程（对齐 moe-sticker-bot）：
- 发贴图包链接 → 确认 Yes/No 按钮
- 点 Yes → 贴图预览 + 贴图包信息 + 分阶段进度条 → success! /start
- 发贴图 → 选择「下载这张 / 下载整个包」
- 发 GIF → 转 GIF 打包发回
"""
import asyncio
import html
import logging
import os
import re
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

BOT_VERSION = "1.1.0"
GITHUB_URL = "https://github.com/deYangar/tg-sticker-bot"

logger = logging.getLogger(__name__)
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
LOCAL_API_URL = os.environ.get("LOCAL_API_URL", "").strip() or None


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
    """动态文本进度条：20 格。"""
    if total <= 0:
        return None
    filled = min(20, max(0, int(cur / total * 20)))
    bar = "[" + "=" * filled + " " * (20 - filled) + "]"
    return f"{bar}\n       {cur} of {total}"


def _flood_wait_seconds(e):
    """从异常中提取 FloodWait 的秒数，提取不到返回 None。"""
    if hasattr(e, 'retry_after') and e.retry_after:
        return int(e.retry_after)
    m = re.search(r'retry after (\d+)', str(e))
    if m:
        return int(m.group(1))
    return None


async def _retry_download_sticker(sticker, src_path, max_retries=3):
    """带重试的贴图下载，处理网络抖动和 FloodWait。"""
    for attempt in range(max_retries):
        try:
            f = await sticker.get_file()
            await f.download_to_drive(src_path)
            return
        except Exception as e:
            wait = _flood_wait_seconds(e)
            if wait is not None:
                logger.warning(f"下载遇到 FloodWait，等 {wait}s 后重试（第 {attempt+1}/{max_retries} 次）")
                await asyncio.sleep(wait + 1)
                continue
            if attempt < max_retries - 1:
                delay = 2 ** attempt  # 指数退避：1s, 2s, 4s
                logger.warning(f"下载失败（第 {attempt+1}/{max_retries} 次）：{e}，{delay}s 后重试")
                await asyncio.sleep(delay)
            else:
                raise


async def _retry_get_file(file_obj, src_path, max_retries=3):
    """带重试的文件下载（适用于 animation/document 等非 sticker 对象）。"""
    for attempt in range(max_retries):
        try:
            f = await file_obj.get_file()
            await f.download_to_drive(src_path)
            return
        except Exception as e:
            wait = _flood_wait_seconds(e)
            if wait is not None:
                logger.warning(f"下载遇到 FloodWait，等 {wait}s 后重试（第 {attempt+1}/{max_retries} 次）")
                await asyncio.sleep(wait + 1)
                continue
            if attempt < max_retries - 1:
                delay = 2 ** attempt
                logger.warning(f"下载失败（第 {attempt+1}/{max_retries} 次）：{e}，{delay}s 后重试")
                await asyncio.sleep(delay)
            else:
                raise


async def _retry_send(coro_func, *args, max_retries=3, base_delay=5, **kwargs):
    """带重试的发送操作，处理 FloodWait 和网络抖动。"""
    for attempt in range(max_retries):
        try:
            return await coro_func(*args, **kwargs)
        except Exception as e:
            wait = _flood_wait_seconds(e)
            if wait is not None:
                logger.warning(f"发送遇到 FloodWait，等 {wait}s（第 {attempt+1}/{max_retries} 次）")
                await asyncio.sleep(wait + 1)
                continue
            if attempt < max_retries - 1:
                delay = base_delay * (2 ** attempt)
                logger.warning(f"发送失败（第 {attempt+1}/{max_retries} 次）：{e}，{delay}s 后重试")
                await asyncio.sleep(delay)
            else:
                raise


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
        "A: 会自动分卷打包，分多个 zip 发回。\n\n"
        "<b>Q: ZIP 里有什么？</b>\n"
        "A: 两个文件夹：<code>original/</code>（原始格式）和 <code>converted/</code>（转换后格式）。\n\n"
        "<b>Q: 怎么加快下载速度？</b>\n"
        "A: 已开启并行下载。自建 Local Bot API Server 可进一步提升速度，设置环境变量 <code>LOCAL_API_URL</code> 即可。",
        parse_mode=ParseMode.HTML,
    )


async def changelog(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "<b>更新记录 / Changelog</b>\n\n"
        "<b>v1.1.0</b>\n"
        "• ✨ 并行下载 + 并行转换，速度提升 3~5 倍\n"
        "• ✨ 保留原始文件（zip 内 original/ + converted/ 目录）\n"
        "• ✨ 下载/上传失败自动重试 + FloodWait 退避\n"
        "• ✨ 分阶段进度条（下载/转换/打包/上传）\n"
        "• ✨ 贴图包先发缩略图预览\n"
        "• ✨ 单张/GIF 持续 chat action 不中断\n"
        "• ✨ 支持 Local Bot API Server（LOCAL_API_URL 环境变量）\n\n"
        "<b>v1.0.0</b>\n"
        "• 支持 Telegram 贴图包下载（整包 + 单张）\n"
        "• 支持 webp / tgs / webm 三种格式转换\n"
        "• 支持 GIF 转换下载\n"
        "• 超大贴图包自动分卷",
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


async def _keep_action(bot, chat_id, action):
    """持续发送 chat action（每 4 秒刷新，约 5 秒过期），直到任务被取消。"""
    try:
        while True:
            await bot.send_chat_action(chat_id, action)
            await asyncio.sleep(4)
    except asyncio.CancelledError:
        pass


# ---------- 发贴图 → 选择 ----------
async def handle_sticker(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    sticker = update.message.sticker
    logger.info(f"[{chat_id}] 收到贴图，set_name={sticker.set_name}，type={sticker_kind(sticker)}")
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
    chat_id = update.effective_chat.id
    logger.info(f"[{chat_id}] 收到 GIF，file_size={animation.file_size}")
    await update.message.reply_text("Downloading, please wait...\n正在下载, 请稍等...")

    tmpdir = Path(tempfile.mkdtemp(prefix="msb_"))
    action_task = asyncio.create_task(_keep_action(context.bot, chat_id, ChatAction.UPLOAD_DOCUMENT))
    try:
        src = tmpdir / f"animation_{animation.file_unique_id}.mp4"
        await _retry_get_file(animation, src)
        logger.info(f"[{chat_id}] GIF 下载完成，开始转换")
        dst = await asyncio.to_thread(convert.video_to_gif, src, src.with_suffix(".gif"))
        logger.info(f"[{chat_id}] GIF 转换完成，打包发送中")
        zip_path = tmpdir / f"{animation.file_unique_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(src, arcname=f"original/{src.name}")
            zf.write(dst, arcname=f"converted/{dst.name}")
        await _retry_send(
            update.message.reply_document,
            document=zip_path, filename=zip_path.name,
        )
        logger.info(f"[{chat_id}] GIF 发送完成，大小={zip_path.stat().st_size // 1024}KB")
    except Exception as e:
        logger.exception("handle_animation failed")
        await update.message.reply_text(f"转换失败：{e}")
    finally:
        action_task.cancel()
        shutil.rmtree(tmpdir, ignore_errors=True)


# ---------- 发链接 → 确认 ----------
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    chat_id = update.effective_chat.id
    if "t.me" not in text:
        await update.message.reply_text("请发送 Telegram 贴图包链接（如 https://t.me/addstickers/XXX）。")
        return
    set_name = parse_set_name(text)
    if not set_name:
        return
    logger.info(f"[{chat_id}] 收到贴图包链接：{set_name}")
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


# ---------- 单张贴图下载 ----------
async def download_single(update, context, sticker):
    chat_id = update.effective_chat.id
    kind = sticker_kind(sticker)
    logger.info(f"[{chat_id}] 开始下载单张贴图，type={kind}")

    tmpdir = Path(tempfile.mkdtemp(prefix="msb_"))
    action_task = asyncio.create_task(_keep_action(context.bot, chat_id, ChatAction.UPLOAD_DOCUMENT))
    try:
        src = tmpdir / f"{sticker.file_unique_id}.{kind}"
        await _retry_download_sticker(sticker, src)
        logger.info(f"[{chat_id}] 单张贴图下载完成，开始转换")
        dst = await asyncio.to_thread(convert.convert_sticker, src, kind)
        logger.info(f"[{chat_id}] 单张贴图转换完成，打包发送中")

        # ZIP 内放 original/ + converted/ 两个目录
        zip_path = tmpdir / f"{sticker.file_unique_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(src, arcname=f"original/{src.name}")
            zf.write(dst, arcname=f"converted/{dst.name}")

        await _retry_send(
            context.bot.send_document, chat_id,
            document=zip_path, filename=zip_path.name,
        )
        logger.info(f"[{chat_id}] 单张贴图发送完成")
    except Exception as e:
        logger.exception("download_single failed")
        await context.bot.send_message(chat_id, f"转换失败：{e}")
    finally:
        action_task.cancel()
        shutil.rmtree(tmpdir, ignore_errors=True)


# ---------- 整包下载 ----------
async def _process_one(sticker, idx, tmpdir, kind, dl_sem, conv_sem, progress_cb):
    """下载并转换单张贴图，返回 (序号, 原始文件路径, 转换后文件路径)。"""
    src = tmpdir / f"{idx:03d}.{kind}"

    # --- 下载阶段 ---
    async with dl_sem:
        await _retry_download_sticker(sticker, src)
    await progress_cb('download')

    # --- 转换阶段 ---
    async with conv_sem:
        dst = await asyncio.to_thread(convert.convert_sticker, src, kind)
    final = tmpdir / f"{idx:03d}_{safe_emoji(sticker.emoji)}{dst.suffix}"
    dst.rename(final)
    await progress_cb('convert')

    return idx, src, final


async def download_set(update, context, set_name):
    chat_id = update.effective_chat.id
    logger.info(f"[{chat_id}] 开始下载贴图包：{set_name}")
    try:
        ss = await context.bot.get_sticker_set(set_name)
    except Exception as e:
        await context.bot.send_message(chat_id, "Wrong sticker or link!\n贴图或链接错误!")
        return

    total = len(ss.stickers)
    first_sticker = ss.stickers[0] if total > 0 else None
    logger.info(f"[{chat_id}] 贴图包 {set_name} 共 {total} 张贴图，开始并发下载")

    header = (
        "Preparing stickers, please wait...\n正在准备贴图, 请稍后...\n\n"
        f"TG ID: <code>{esc(ss.name)}</code>\n"
        f"TG Title: <a href=\"https://t.me/addstickers/{esc(ss.name)}\">{esc(ss.title)}</a>\n"
        f"Stickers: <b>{total}</b>\n\n"
    )

    # 先发缩略图（第一张贴图）+ 贴图包信息
    if first_sticker:
        try:
            await context.bot.send_sticker(chat_id, sticker=first_sticker.file_id)
        except Exception:
            pass

    progress_msg = await context.bot.send_message(
        chat_id, header + "Downloading... 下载中\n<code>...</code>", parse_mode=ParseMode.HTML
    )

    tmpdir = Path(tempfile.mkdtemp(prefix="msb_"))
    action_task = asyncio.create_task(_keep_action(context.bot, chat_id, ChatAction.UPLOAD_DOCUMENT))

    # 分阶段进度计数
    dl_done = 0
    conv_done = 0
    _edit_lock = asyncio.Lock()
    _last_edit_stage = None  # 记录上次编辑的阶段文本，避免重复编辑相同内容

    async def _update_progress(force=False):
        """分阶段进度条更新。
        节流靠 progress_bar 的 5% 步长 + 文本变化检测，不用时间节流（否则小包进度条不更新）。
        """
        nonlocal dl_done, conv_done, _last_edit_stage

        if dl_done < total:
            bar = progress_bar(dl_done, total)
            text = f"Downloading... 下载中 ({dl_done}/{total})\n<code>{bar}</code>"
        elif conv_done < total:
            bar = progress_bar(conv_done, total)
            text = f"Converting... 转换中 ({conv_done}/{total})\n<code>{bar}</code>"
        else:
            text = "Packing... 打包中..."

        # 文本没变化就不编辑（防止 FloodWait）
        if not force and text == _last_edit_stage:
            return
        _last_edit_stage = text

        async with _edit_lock:
            try:
                await progress_msg.edit_text(header + text, parse_mode=ParseMode.HTML)
            except Exception:
                pass

    async def _progress_cb(stage):
        nonlocal dl_done, conv_done
        if stage == 'download':
            dl_done += 1
        elif stage == 'convert':
            conv_done += 1
        await _update_progress()

    try:
        cpu_count = os.cpu_count() or 4
        DL_CONCURRENCY = min(12, max(4, total))
        CONV_CONCURRENCY = min(cpu_count, max(2, total))
        dl_sem = asyncio.Semaphore(DL_CONCURRENCY)
        conv_sem = asyncio.Semaphore(CONV_CONCURRENCY)

        tasks = []
        for i, sticker in enumerate(ss.stickers, 1):
            kind = sticker_kind(sticker)
            tasks.append(_process_one(sticker, i, tmpdir, kind, dl_sem, conv_sem, _progress_cb))

        # 收集全部结果
        results = [None] * total
        for coro in asyncio.as_completed(tasks):
            idx, src_path, final_path = await coro
            results[idx - 1] = (src_path, final_path)

        logger.info(f"[{chat_id}] 贴图包 {set_name} 全部下载+转换完成，开始打包")

        # 按序号排序
        items = [results[i] for i in range(total) if results[i] is not None]

        # 更新到打包阶段
        await _update_progress(force=True)
        try:
            await progress_msg.edit_text(header + "Packing... 打包中...", parse_mode=ParseMode.HTML)
        except Exception:
            pass

        # 分卷打包：单卷控制在 ~45MB，避免超 50MB 上传上限
        CHUNK_LIMIT = 45 * 1024 * 1024
        chunks = []
        current = []
        current_size = 0
        for src_path, conv_path in items:
            fsize = src_path.stat().st_size + conv_path.stat().st_size
            if current and current_size + fsize > CHUNK_LIMIT:
                chunks.append(current)
                current = []
                current_size = 0
            current.append((src_path, conv_path))
            current_size += fsize
        if current:
            chunks.append(current)

        zip_paths = []
        for idx, chunk in enumerate(chunks, 1):
            zip_name = f"{set_name}.zip" if len(chunks) == 1 else f"{set_name}_part{idx}of{len(chunks)}.zip"
            zip_path = tmpdir / zip_name
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for src_path, conv_path in chunk:
                    zf.write(src_path, arcname=f"original/{src_path.name}")
                    zf.write(conv_path, arcname=f"converted/{conv_path.name}")
            zip_paths.append(zip_path)

        for idx, zip_path in enumerate(zip_paths, 1):
            size_mb = zip_path.stat().st_size / 1024 / 1024
            if len(zip_paths) > 1:
                upload_text = f"Uploading... 上传中 ({idx}/{len(zip_paths)}, {size_mb:.1f}MB)"
            else:
                upload_text = f"Uploading... 上传中 ({size_mb:.1f}MB)"
            try:
                await progress_msg.edit_text(header + upload_text, parse_mode=ParseMode.HTML)
            except Exception:
                pass

            await _retry_send(
                context.bot.send_document, chat_id,
                document=zip_path, filename=zip_path.name,
            )
            logger.info(f"[{chat_id}] 已发送 {idx}/{len(zip_paths)} 卷，大小={size_mb:.1f}MB")

        await progress_msg.edit_text(header + "✅ success! /start", parse_mode=ParseMode.HTML)
        logger.info(f"[{chat_id}] 贴图包 {set_name} 处理完成，共 {len(zip_paths)} 卷")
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

    builder = (
        Application.builder()
        .token(BOT_TOKEN)
        .connect_timeout(30)
        .read_timeout(120)
        .write_timeout(300)
        .pool_timeout(10)
        .post_init(post_init)
    )
    if LOCAL_API_URL:
        # Local Bot API Server 支持：大幅提升大文件上传下载速度
        builder = builder.base_url(f"{LOCAL_API_URL}/bot")
        builder = builder.base_file_url(f"{LOCAL_API_URL}/file/bot")
        builder = builder.local_mode(True)
        logger.info(f"使用 Local Bot API Server: {LOCAL_API_URL}")
    app = builder.build()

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
