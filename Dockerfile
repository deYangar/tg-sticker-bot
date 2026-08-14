FROM python:3.12-slim

# 系统依赖：
#   ffmpeg      webm -> gif
#   imagemagick webp -> png
#   gifsicle    gif 压缩优化
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        imagemagick \
        gifsicle \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY convert.py bot.py ./

CMD ["python", "bot.py"]
