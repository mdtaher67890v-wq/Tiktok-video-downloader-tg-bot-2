# Downloader + Audio + Picture Tools Telegram Bot

Downloads from TikTok, YouTube, Instagram and Facebook, converts audio and video,
and edits pictures. "Remove BG" uses the Silueta (U-2-Net) model from the
[rembg](https://github.com/danielgatis/rembg) project; Docker downloads it during the build. "Pro Enhance" uses a Real-ESRGAN model (`pro.onnx`), see `REALESRGAN_LICENSE`.

## 1. Upload to GitHub
1. Unzip.
2. On GitHub: New repository (Private is fine).
3. "uploading an existing file", then drag in the **files** (not the zip, not the outer folder).
4. Commit. `Dockerfile` must be at the top level of the repository.

Never upload a `.env` file or your bot token.

## 2. Deploy on Railway
1. New Project > Deploy from GitHub repo > pick the repository. Railway uses the `Dockerfile`.
2. Service > Variables:
   - `BOT_TOKEN` (required, from @BotFather)
   - `ADMIN_ID` (optional; send `/id` to the bot to get it)
   - `RATE_LIMIT` (optional, default 15 per hour)
   - `DATA_DIR` = `/data` (only with the volume below)
3. Optional: add a Volume mounted at `/data` to keep users and language settings.
4. Deploy. The log should show `Bot started`.

No public domain or port is needed (the bot uses polling).
Run only one copy of the bot per token.

## Memory
Running background removal and Pro Enhance repeatedly on 12 MP photos peaked at about 810 MB
in testing. Pictures are processed one at a time. Use at least 1 GB of RAM; video jobs running
at the same time need more, so 2 GB is safer. Railway's Free plan (0.5 GB) is not enough.

## Admin commands
`/stats`, `/broadcast message`

## Run locally
Install FFmpeg and Deno, then `pip install -r requirements.txt`, copy `.env.example` to `.env`,
download
[silueta.onnx](https://github.com/danielgatis/rembg/releases/download/v0.0.0/silueta.onnx)
next to `bot.py`, and `python bot.py`.
