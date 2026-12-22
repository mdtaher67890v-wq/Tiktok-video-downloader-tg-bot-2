# Downloader + Audio Tools Bot
Railway variables: BOT_TOKEN (required), ADMIN_ID (send /id to the bot), RATE_LIMIT (default 15/hour).
To keep users and language after redeploys: add a Volume mounted at /data and set DATA_DIR=/data.
Admin commands: /stats, /broadcast message
Local run: install FFmpeg and Deno, `pip install -r requirements.txt`, `python bot.py`.
