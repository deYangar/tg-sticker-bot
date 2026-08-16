# tg-sticker-bot

Telegram 贴图下载/转换 Bot（精简版）。发送贴图包链接、贴图或 GIF，自动下载并转换为通用格式发回。

## 功能

- 发送贴图包链接（`https://t.me/addstickers/XXX`）→ 下载整包转换，打包 zip 发回（超大包自动分卷）
- 发送贴图 → 选择「下载这张贴图 / 下载整个贴图包」
- 发送 GIF → 转为 GIF 打包发回
- 三种贴图格式全覆盖：
  - 静态 webp → png
  - 动画 tgs → gif
  - 视频 webm → gif
- ⚡ **并行下载 + 并行转换**，整包下载速度 3~5 倍提升
- 📦 ZIP 内包含 `original/`（原始格式）+ `converted/`（转换后格式）
- 🔄 自动重试 + FloodWait 退避，网络抖动不怕断
- 📊 分阶段进度条（下载 / 转换 / 打包 / 上传）
- 🖼️ 贴图包先发缩略图预览
- 🔌 支持 Local Bot API Server，进一步提升速度

## 致谢

本项目是基于 [star-39/moe-sticker-bot](https://github.com/star-39/moe-sticker-bot) 的精简重写版，仅保留 Telegram 贴图下载/转换功能，移除了 LINE/Kakao 导入、贴图包创建/管理、MariaDB 等功能。

- 贴图转换逻辑与交互流程参考自 moe-sticker-bot
- TGS 渲染依赖 [laggykiller/rlottie-python](https://github.com/laggykiller/rlottie-python)

感谢原作者 star-39 的开源贡献。

## 技术栈

- Python + [python-telegram-bot](https://github.com/python-telegram-bot/python-telegram-bot)
- 格式转换：ffmpeg / ImageMagick / gifsicle / rlottie-python

## 部署（Docker）

1. 通过 [@BotFather](https://t.me/BotFather) 创建 bot，获取 token
2. 复制 `.env.example` 为 `.env`，填入 token：

```bash
cp .env.example .env
# 编辑 .env，填入 BOT_TOKEN=你的token
```

3. （可选）配置 Local Bot API Server 以提升速度，在 `.env` 中设置：

```
LOCAL_API_URL=http://127.0.0.1:8081
```

4. 构建并启动：

```bash
docker compose up -d --build
```

查看日志：`docker compose logs -f`

## 目录结构

```
bot.py              # 主逻辑：收链接/贴图 → 下载 → 转换 → 发回
convert.py          # 转换函数：webp→png / tgs→gif / webm→gif / video→gif
Dockerfile          # python:3.12-slim + ffmpeg + imagemagick + gifsicle
docker-compose.yml  # 一键部署
requirements.txt    # python-telegram-bot + rlottie-python
test_convert.py     # 转换功能自测脚本
```

## License

GPLv3（与 moe-sticker-bot 保持一致）
