FROM python:3.12-slim
RUN apt-get update && apt-get install -y ffmpeg && rm -rf /var/lib/apt/lists/*
# Deno is needed by yt-dlp for YouTube
COPY --from=denoland/deno:bin-2.5.0 /deno /usr/local/bin/deno
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bot.py pro.onnx REALESRGAN_LICENSE ./
CMD ["python", "bot.py"]
