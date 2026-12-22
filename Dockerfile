FROM python:3.12-slim
RUN apt-get update && apt-get install -y ffmpeg && rm -rf /var/lib/apt/lists/*
# Deno is needed by yt-dlp for YouTube
COPY --from=denoland/deno:bin-2.5.0 /deno /usr/local/bin/deno
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Background-removal model (43 MB), checked against its SHA-256
RUN python -c "import hashlib,urllib.request as u; u.urlretrieve('https://github.com/danielgatis/rembg/releases/download/v0.0.0/silueta.onnx','silueta.onnx'); assert hashlib.sha256(open('silueta.onnx','rb').read()).hexdigest()=='75da6c8d2f8096ec743d071951be73b4a8bc7b3e51d9a6625d63644f90ffeedb'"
COPY bot.py pro.onnx REALESRGAN_LICENSE ./
CMD ["python", "bot.py"]
