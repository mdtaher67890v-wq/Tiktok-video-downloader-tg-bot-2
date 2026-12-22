import asyncio, logging, os, re, sqlite3, tempfile, time, uuid
from pathlib import Path

import numpy as np
import onnxruntime as ort
import yt_dlp
from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps
from dotenv import load_dotenv
from telegram import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Kb, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, filters)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bot")

TOKEN = os.getenv("BOT_TOKEN")
ADMIN = int(os.getenv("ADMIN_ID") or 0)
LIMIT = int(os.getenv("RATE_LIMIT") or 15)  # jobs per user per hour
DATA = Path(os.getenv("DATA_DIR") or ".")
MAX_IN, MAX_OUT = 20 * 1024 * 1024, 50 * 1024 * 1024
LINK = re.compile(r"https?://(?:[\w-]+\.)?(?:tiktok\.com|youtube\.com|youtu\.be|"
                  r"instagram\.com|facebook\.com|fb\.watch)/\S+", re.I)
JOBS = asyncio.Semaphore(2)
PICTURES = asyncio.Semaphore(1)  # one picture at a time to limit memory
HITS = {}

TEXT = {
 "en": {"start": ("👋 What I can do:\n\n"
  "📥 Send a TikTok, YouTube, Instagram or Facebook link:\n"
  "• Video, compressed video\n• MP3 320/128, M4A, voice message\n\n"
  "🎵 Send a video or audio file:\n"
  "• Convert to MP3, M4A, voice\n• Trim, normalize, speed 1.25x/0.8x\n"
  "• Bass boost, less vocals\n• Compress video\n\n"
  "🖼 Send a picture:\n• 🚀 Pro Enhance (AI)\n• ✂️ Remove background (AI)\n• Enhance, enhance + 2x size\n• Convert to JPG, PNG, WEBP, PDF\n"
  "(Send it as a File to keep full quality)\n\n"
  "Max file: 20 MB\n/start - this menu\n/lang - change language"),
        "choose": "Choose an option:", "work": "⏳ Working...", "down": "⬇️ Downloading",
        "fail": "❌ Failed. The content may be private, blocked or unsupported.",
        "big": "❌ Too large for Telegram. Try Compress or a shorter clip.",
        "limit": "⛔ Hourly limit reached. Try again later.", "old": "Expired. Send it again.",
        "trim": "Send start and end, e.g. 0:10 0:40", "bad": "Wrong format. Example: 0:10 0:40",
        "what": "Send a link or a file.",
        "pixels": "❌ The picture has too many pixels. Send a smaller one."},
 "bn": {"start": ("👋 আমি যা করতে পারি:\n\n"
  "📥 TikTok, YouTube, Instagram বা Facebook লিংক পাঠান:\n"
  "• ভিডিও, কমপ্রেস করা ভিডিও\n• MP3 320/128, M4A, ভয়েস মেসেজ\n\n"
  "🎵 ভিডিও বা অডিও ফাইল পাঠান:\n"
  "• MP3, M4A, ভয়েসে রূপান্তর\n• Trim, Normalize, স্পিড 1.25x/0.8x\n"
  "• Bass বাড়ানো, ভোকাল কমানো\n• ভিডিও কমপ্রেস\n\n"
  "🖼 ছবি পাঠান:\n• 🚀 Pro Enhance (AI)\n• ✂️ ব্যাকগ্রাউন্ড মুছে ফেলা (AI)\n• ছবি পরিষ্কার করা, 2x বড় করা\n• JPG, PNG, WEBP, PDF-এ রূপান্তর\n"
  "(পুরো কোয়ালিটির জন্য File হিসেবে পাঠান)\n\n"
  "সর্বোচ্চ ফাইল: 20 MB\n/start - এই মেনু\n/lang - ভাষা বদলান"),
        "choose": "একটি অপশন বেছে নিন:", "work": "⏳ কাজ চলছে...", "down": "⬇️ ডাউনলোড হচ্ছে",
        "fail": "❌ ব্যর্থ হয়েছে। কনটেন্টটি প্রাইভেট, ব্লকড বা অসমর্থিত হতে পারে।",
        "big": "❌ ফাইলটি খুব বড়। Compress বা ছোট ক্লিপ চেষ্টা করুন।",
        "limit": "⛔ ঘণ্টার সীমা শেষ। পরে চেষ্টা করুন।", "old": "মেয়াদ শেষ। আবার পাঠান।",
        "trim": "শুরু ও শেষ সময় পাঠান, যেমন 0:10 0:40", "bad": "ভুল ফরম্যাট। উদাহরণ: 0:10 0:40",
        "what": "একটি লিংক বা ফাইল পাঠান।",
        "pixels": "❌ ছবির রেজোলিউশন খুব বেশি। ছোট ছবি পাঠান।"},
}

DATA.mkdir(parents=True, exist_ok=True)
db = sqlite3.connect(DATA / "bot.db")
db.execute("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, lang TEXT DEFAULT 'en')")

def t(uid, key):
    with db:
        db.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
    lang = db.execute("SELECT lang FROM users WHERE id=?", (uid,)).fetchone()[0]
    return TEXT[lang][key]

def allowed(uid):
    now = time.time()
    hits = HITS[uid] = [x for x in HITS.get(uid, []) if now - x < 3600]
    if uid != ADMIN and len(hits) >= LIMIT:
        return False
    hits.append(now)
    return True

# action -> (label, extension, ffmpeg arguments)
MP3 = ["-vn", "-c:a", "libmp3lame", "-b:a", "192k"]
def af(chain):
    return ["-af", chain, "-ar", "44100", *MP3]
ACTIONS = {
    "video": ("🎬 Video", "mp4", None),
    "small": ("🗜 Compress", "mp4", ["-vf", "scale='min(720,iw)':-2", "-c:v", "libx264", "-crf", "30",
              "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k"]),
    "mp320": ("MP3 320", "mp3", ["-vn", "-c:a", "libmp3lame", "-b:a", "320k"]),
    "mp128": ("MP3 128", "mp3", ["-vn", "-c:a", "libmp3lame", "-b:a", "128k"]),
    "m4a": ("M4A", "m4a", ["-vn", "-c:a", "aac", "-b:a", "192k"]),
    "voice": ("🎙 Voice", "ogg", ["-vn", "-c:a", "libopus", "-b:a", "64k"]),
    "trim": ("✂️ Trim", "mp3", MP3),
    "norm": ("🔊 Normalize", "mp3", af("loudnorm")),
    "fast": ("⏩ 1.25x", "mp3", af("atempo=1.25")),
    "slow": ("🐢 0.8x", "mp3", af("atempo=0.8")),
    "bass": ("🥁 Bass", "mp3", af("bass=g=8,alimiter")),
    "novoc": ("🎤 Less vocals", "mp3", af("aformat=channel_layouts=stereo,pan=stereo|c0=c0-c1|c1=c1-c0")),
}

IMAGES = {"pro": ("🚀 Pro Enhance", "jpg"), "nobg": ("✂️ Remove BG", "png"), "enh": ("✨ Enhance", "jpg"), "x2": ("🔍 Enhance 2x", "jpg"), "jpg": ("JPG", "jpg"),
          "png": ("PNG", "png"), "webp": ("WEBP", "webp"), "pdf": ("PDF", "pdf")}


class TooManyPixels(Exception):
    pass

def pro_enhance(rgb):
    """Real-ESRGAN x4, processed in tiles to save memory."""
    model = load_model("pro.onnx")
    scale = min(1.0, (1_500_000 / (rgb.width * rgb.height)) ** 0.5)
    if scale < 1:
        rgb = rgb.resize((int(rgb.width * scale), int(rgb.height * scale)), Image.LANCZOS)
    src = np.asarray(rgb, np.float32) / 255
    h, w = src.shape[:2]
    out = np.zeros((h * 4, w * 4, 3), np.uint8)
    tile, pad = 256, 10
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            top, left = max(y - pad, 0), max(x - pad, 0)
            part = src[top:y + tile + pad, left:x + tile + pad]
            res = model.run(None, {"input": part.transpose(2, 0, 1)[None]})[0][0]
            res = (res.transpose(1, 2, 0).clip(0, 1) * 255).round().astype(np.uint8)
            th, tw = min(tile, h - y) * 4, min(tile, w - x) * 4
            oy, ox = (y - top) * 4, (x - left) * 4
            out[y * 4:y * 4 + th, x * 4:x * 4 + tw] = res[oy:oy + th, ox:ox + tw]
    return Image.fromarray(out)

def load_model(name):
    opts = ort.SessionOptions()
    opts.enable_cpu_mem_arena = False  # give memory back after each job
    return ort.InferenceSession(str(Path(__file__).with_name(name)), opts,
                                providers=["CPUExecutionProvider"])

def remove_background(rgb):
    """Silueta (U-2-Net) cut-out. Returns a mask: white = keep, black = remove."""
    model = load_model("silueta.onnx")  # loaded per job to save memory
    src = np.asarray(rgb.resize((320, 320), Image.LANCZOS), np.float32)
    src = src / max(src.max(), 1)
    src = (src - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    pred = model.run(None, {model.get_inputs()[0].name: src.transpose(2, 0, 1)[None].astype(np.float32)})[0][0, 0]
    pred = (pred - pred.min()) / max(float(pred.max() - pred.min()), 1e-6)
    return Image.fromarray((pred * 255).astype(np.uint8)).resize(rgb.size, Image.LANCZOS)

def edit_image(source, target, action):
    with Image.open(source) as original:
        limit = 6_000_000 if action == "x2" else 25_000_000
        if original.width * original.height > limit:
            raise TooManyPixels
        img = ImageOps.exif_transpose(original).convert("RGBA")
    alpha = img.getchannel("A")
    rgb = img.convert("RGB")
    if action == "pro":
        rgb = pro_enhance(rgb)
        alpha = alpha.resize(rgb.size, Image.LANCZOS)
    if action == "nobg":
        rgb.thumbnail((4000, 4000), Image.LANCZOS)  # keeps the PNG under Telegram's limit
        alpha = ImageChops.multiply(alpha.resize(rgb.size, Image.LANCZOS), remove_background(rgb))
    if action in ("enh", "x2"):
        if action == "x2":
            size = (rgb.width * 2, rgb.height * 2)
            rgb, alpha = rgb.resize(size, Image.LANCZOS), alpha.resize(size, Image.LANCZOS)
        rgb = ImageOps.autocontrast(rgb, cutoff=0.5, preserve_tone=True)
        rgb = ImageEnhance.Color(rgb).enhance(1.1)
        rgb = rgb.filter(ImageFilter.UnsharpMask(radius=2, percent=100, threshold=3))
    if target.suffix in (".png", ".webp"):
        rgb.putalpha(alpha)
    elif target.suffix in (".jpg", ".pdf"):
        white = Image.new("RGB", rgb.size, "white")
        white.paste(rgb, mask=alpha)
        rgb = white
    rgb.save(target, quality=95)

async def run_image(message, context, uid, job, action):
    if not allowed(uid):
        await message.reply_text(t(uid, "limit"))
        return
    status = await message.reply_text(t(uid, "work"))
    try:
        async with PICTURES:
            with tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp, "input")
                tg = await context.bot.get_file(job["file_id"])
                await tg.download_to_drive(source, read_timeout=300)
                target = Path(tmp, f"{job['name']}_{action}.{IMAGES[action][1]}")
                await asyncio.to_thread(edit_image, source, target, action)
                if target.stat().st_size > MAX_OUT:
                    await status.edit_text(t(uid, "big"))
                    return
                await message.reply_document(target, write_timeout=300)
        await status.delete()
    except TooManyPixels:
        await status.edit_text(t(uid, "pixels"))
    except Exception:
        log.exception("Image job failed")
        await status.edit_text(t(uid, "fail"))

async def on_image(update: Update, context: ContextTypes.DEFAULT_TYPE):
    m, uid = update.message, update.effective_user.id
    media = m.photo[-1] if m.photo else m.document
    if (media.file_size or 0) > MAX_IN:
        await m.reply_text(t(uid, "big"))
        return
    name = re.sub(r"[^\w-]+", "_", Path(getattr(media, "file_name", None) or "photo").stem)[:50]
    await offer(m, context, uid, {"file_id": media.file_id, "name": name}, list(IMAGES))

async def ffmpeg(source, target, args, trim=None):
    cut = ["-ss", str(trim[0]), "-to", str(trim[1])] if trim else []
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", "-loglevel", "error", *cut, "-i", str(source), *args, str(target),
        stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(proc.communicate(), 900)
    except asyncio.TimeoutError:
        proc.kill()
        raise
    if proc.returncode:
        raise RuntimeError(err.decode(errors="replace"))

def download(url, folder, audio, state):
    def hook(d):
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if total:
            state["pct"] = min(100, int(d.get("downloaded_bytes", 0) * 100 / total))
    opts = {"outtmpl": f"{folder}/%(id)s.%(ext)s", "noplaylist": True, "quiet": True,
            "socket_timeout": 30, "progress_hooks": [hook],
            "max_filesize": 500 * 1024 * 1024,
            "match_filter": yt_dlp.utils.match_filter_func("!is_live & duration <=? 3600"),
            "format": "ba/b" if audio else "bv*+ba/b",
            "format_sort": ["res:1080", "vcodec:h264"], "merge_output_format": "mp4"}
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.extract_info(url, download=True)
    files = [p for p in Path(folder).iterdir() if p.suffix != ".part"]
    return max(files, key=lambda p: p.stat().st_size)

async def progress(status, state, label):
    last = None
    while True:
        await asyncio.sleep(3)
        pct = state.get("pct", 0)
        if pct != last:
            last = pct
            bar = "█" * (pct // 10) + "░" * (10 - pct // 10)
            try:
                await status.edit_text(f"{label}\n{bar} {pct}%")
            except Exception:
                pass

async def run(message, context, uid, job, action, trim=None):
    if not allowed(uid):
        await message.reply_text(t(uid, "limit"))
        return
    status = await message.reply_text(t(uid, "work"))
    _, ext, args = ACTIONS[action]
    try:
        async with JOBS:
            with tempfile.TemporaryDirectory() as tmp:
                if "url" in job:
                    state = {}
                    bar = asyncio.create_task(progress(status, state, t(uid, "down")))
                    try:
                        source = await asyncio.to_thread(
                            download, job["url"], tmp, ext != "mp4", state)
                    finally:
                        bar.cancel()
                    await status.edit_text(t(uid, "work"))
                else:
                    source = Path(tmp, "input")
                    tg = await context.bot.get_file(job["file_id"])
                    await tg.download_to_drive(source, read_timeout=300)
                target = source
                if args:
                    target = Path(tmp, f"{job['name']}_{action}.{ext}")
                    await ffmpeg(source, target, args, trim)
                if target.stat().st_size > MAX_OUT:
                    await status.edit_text(t(uid, "big"))
                    return
                if ext == "mp4":
                    await message.reply_document(target, write_timeout=300)
                elif action == "voice":
                    await message.reply_voice(target, write_timeout=300)
                else:
                    await message.reply_audio(target, write_timeout=300)
        await status.delete()
    except Exception:
        log.exception("Job failed")
        await status.edit_text(t(uid, "fail"))

async def offer(message, context, uid, job, actions):
    key = uuid.uuid4().hex[:10]
    jobs = context.user_data.setdefault("jobs", {})
    jobs[key] = job
    while len(jobs) > 20:
        jobs.pop(next(iter(jobs)))
    buttons = [Btn((ACTIONS.get(a) or IMAGES[a])[0], callback_data=f"j:{key}:{a}") for a in actions]
    await message.reply_text(t(uid, "choose"), reply_markup=Kb(
        [buttons[i:i + 3] for i in range(0, len(buttons), 3)]))

async def on_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    m, uid = update.message, update.effective_user.id
    media = m.video or m.audio or m.voice or m.video_note or m.animation or m.document
    if (media.file_size or 0) > MAX_IN:
        await m.reply_text(t(uid, "big"))
        return
    mime = getattr(media, "mime_type", "") or ""
    is_video = bool(m.video or m.video_note or m.animation or mime.startswith("video"))
    name = re.sub(r"[^\w-]+", "_", Path(getattr(media, "file_name", None) or "audio").stem)[:50]
    actions = [a for a in ACTIONS if a != "video" and (is_video or a != "small")]
    await offer(m, context, uid, {"file_id": media.file_id, "name": name}, actions)

def seconds(value):
    total = 0.0
    for part in value.split(":"):
        total = total * 60 + float(part)
    return total

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    m, uid = update.message, update.effective_user.id
    match = LINK.search(m.text)
    if match:
        context.user_data.pop("trim", None)
        await offer(m, context, uid, {"url": match.group(0), "name": "audio"},
                    ["video", "small", "mp320", "mp128", "m4a", "voice"])
    elif job := context.user_data.get("trim"):
        if not re.fullmatch(r"\s*\d+(:\d+){0,2}(\.\d+)?\s+\d+(:\d+){0,2}(\.\d+)?\s*", m.text):
            await m.reply_text(t(uid, "bad"))
            return
        start_at, end_at = map(seconds, m.text.split())
        if end_at <= start_at:
            await m.reply_text(t(uid, "bad"))
            return
        context.user_data.pop("trim")
        await run(m, context, uid, job, "trim", (start_at, end_at))
    else:
        await m.reply_text(t(uid, "what"))

async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q, uid = update.callback_query, update.effective_user.id
    await q.answer()
    if q.data.startswith("lang:"):
        t(uid, "start")
        with db:
            db.execute("UPDATE users SET lang=? WHERE id=?", (q.data[5:], uid))
        await q.edit_message_text(t(uid, "start"))
        return
    _, key, action = q.data.split(":")
    job = context.user_data.get("jobs", {}).get(key)
    if not job:
        await q.edit_message_text(t(uid, "old"))
    elif action == "trim":
        context.user_data["trim"] = job
        await q.message.reply_text(t(uid, "trim"))
    elif action in IMAGES:
        await run_image(q.message, context, uid, job, action)
    else:
        await run(q.message, context, uid, job, action)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(t(update.effective_user.id, "start"))

async def lang(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Language / ভাষা", reply_markup=Kb(
        [[Btn("English", callback_data="lang:en"), Btn("বাংলা", callback_data="lang:bn")]]))

async def my_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(str(update.effective_user.id))

async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id == ADMIN:
        users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        active = sum(1 for h in HITS.values() if h and time.time() - h[-1] < 3600)
        await update.message.reply_text(
            f"Users: {users}\nActive (1h): {active}\n/broadcast your message")

async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    parts = update.message.text.split(maxsplit=1)
    if update.effective_user.id != ADMIN or len(parts) < 2:
        return
    sent = 0
    for (uid,) in db.execute("SELECT id FROM users").fetchall():
        try:
            await context.bot.send_message(uid, parts[1])
            sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    await update.message.reply_text(f"Sent to {sent} users.")

def main():
    if not TOKEN:
        raise SystemExit("Set BOT_TOKEN")
    app = Application.builder().token(TOKEN).concurrent_updates(True).build()
    for name, fn in [("start", start), ("help", start), ("lang", lang), ("id", my_id),
                     ("stats", stats), ("broadcast", broadcast)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(on_button, pattern=r"^(j|lang):"))
    app.add_handler(MessageHandler(filters.VIDEO | filters.AUDIO | filters.VOICE | filters.VIDEO_NOTE |
                                   filters.ANIMATION | filters.Document.VIDEO | filters.Document.AUDIO, on_media))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, on_image))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("Bot started")
    app.run_polling()

if __name__ == "__main__":
    main()
