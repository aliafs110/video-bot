# ربات تلگرام دانلود ویدیو (یوتیوب، آپارات، اینستاگرام و...) روی GitHub Actions
import os, re, time, json, glob, shutil, tempfile, subprocess, urllib.request
import requests

TOKEN = os.environ["BOT_TOKEN"].strip()
API = f"https://api.telegram.org/bot{TOKEN}"
ALLOWED = {x.strip() for x in os.environ.get("ALLOWED_IDS", "").replace("،", ",").split(",") if x.strip()}
RUN_SECONDS = int(os.environ.get("RUN_SECONDS", str(5 * 3600 + 40 * 60)))
MAX_MB = 49
URL_RE = re.compile(r"https?://\S+")

def tg(method, **data):
    try:
        r = requests.post(f"{API}/{method}", data=data, timeout=70)
        return r.json()
    except Exception as e:
        print("tg error", method, e); return {}

def send(chat, text, reply=None):
    d = {"chat_id": chat, "text": text}
    if reply: d["reply_to_message_id"] = reply
    return tg("sendMessage", **d)

def edit(chat, mid, text):
    tg("editMessageText", chat_id=chat, message_id=mid, text=text)

CLIENTS = [None, "tv,web_safari", "mweb"]
PROXIES = [None] + ([os.environ["WARP_PROXY"]] if os.environ.get("WARP_PROXY") else [])
COOKIES = None
if os.environ.get("YT_COOKIES", "").strip():
    COOKIES = os.path.join(tempfile.gettempdir(), "yt_cookies.txt")
    open(COOKIES, "w").write(os.environ["YT_COOKIES"].strip() + "\n")

def download(url, height, audio=False):
    d = tempfile.mkdtemp()
    if audio:
        fmt = ["-f", "ba[ext=m4a]/ba", "-x", "--audio-format", "mp3"]
    else:
        fmt = ["-f", f"bv*[height<={height}][vcodec^=avc1]+ba[ext=m4a]/b[height<={height}][ext=mp4]/bv*[height<={height}]+ba/b[height<={height}]/b",
               "--merge-output-format", "mp4", "--remux-video", "mp4"]
    last = ""
    for px, c in [(px, c) for px in PROXIES for c in CLIENTS]:
        cmd = ["yt-dlp", "--no-playlist", "--no-warnings", "-o", os.path.join(d, "%(title).80s.%(ext)s"), *fmt]
        if c: cmd += ["--extractor-args", f"youtube:player_client={c}"]
        if px: cmd += ["--proxy", px]
        if COOKIES: cmd += ["--cookies", COOKIES]
        cmd.append(url)
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        files = [f for f in glob.glob(os.path.join(d, "*")) if not f.endswith((".part", ".ytdl"))]
        if p.returncode == 0 and files:
            return d, max(files, key=os.path.getsize), ""
        last = (p.stderr or p.stdout)[-400:]
        print("try failed", px, c, last.strip().splitlines()[-1:] if last.strip() else "")
        for f in glob.glob(os.path.join(d, "*")): os.remove(f)
    return d, None, last

def handle(msg):
    chat = msg["chat"]["id"]; mid = msg["message_id"]
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if ALLOWED and str(chat) not in ALLOWED:
        send(chat, f"این ربات خصوصی است.\nشناسه‌ی شما: {chat}"); return
    if text.startswith("/start") or text.startswith("/help"):
        send(chat, "سلام 🌷\nلینک ویدیو را از یوتیوب (یا آپارات و اینستاگرام) کپی کنید و همین‌جا بفرستید تا ویدیو را برایتان بفرستم.\n\n🎵 اگر فقط صدا می‌خواهید، کنار لینک بنویسید: صدا\n\nشناسه‌ی شما: " + str(chat)); return
    m = URL_RE.search(text)
    if not m:
        send(chat, "لطفاً لینک ویدیو را بفرستید 🙂", mid); return
    url = m.group(0)
    audio = ("صدا" in text) or ("mp3" in text.lower())
    st = send(chat, "⏳ در حال دانلود… (معمولاً کمتر از یک دقیقه)", mid)
    smid = (st.get("result") or {}).get("message_id")
    tried = [480, 360, 240] if not audio else [0]
    err = ""
    for h in tried:
        d, f, err = download(url, h, audio)
        try:
            if not f: break
            size = os.path.getsize(f) / 1048576
            if size > MAX_MB:
                continue
            if smid: edit(chat, smid, "📤 در حال فرستادن…")
            with open(f, "rb") as fh:
                if audio:
                    r = requests.post(f"{API}/sendAudio", data={"chat_id": chat, "reply_to_message_id": mid}, files={"audio": (os.path.basename(f), fh)}, timeout=600).json()
                else:
                    r = requests.post(f"{API}/sendVideo", data={"chat_id": chat, "reply_to_message_id": mid, "supports_streaming": "true", "caption": os.path.splitext(os.path.basename(f))[0][:200]}, files={"video": (os.path.basename(f), fh)}, timeout=600).json()
            if r.get("ok"):
                if smid: tg("deleteMessage", chat_id=chat, message_id=smid)
                return
            err = str(r.get("description"))
        finally:
            shutil.rmtree(d, ignore_errors=True)
    msg_txt = "❌ دانلود نشد."
    if f is None and err:
        if "Sign in" in err or "not a bot" in err:
            msg_txt += "\nیوتیوب جلوی دانلود را گرفت."
        elif "Unsupported URL" in err:
            msg_txt += "\nاین لینک پشتیبانی نمی‌شود."
        else:
            msg_txt += "\nلینک را چک کنید یا کمی بعد دوباره بفرستید."
    else:
        msg_txt += f"\nحجم ویدیو بیشتر از {MAX_MB} مگابایت است (محدودیت تلگرام برای ربات‌ها). ویدیوی کوتاه‌تری بفرستید یا کنار لینک بنویسید: صدا"
    print("FAIL", url, err)
    if err:
        tail = [l for l in err.strip().splitlines() if l.strip()][-1:]
        if tail: msg_txt += "\n\n(کد خطا: " + tail[0][:180] + ")"
    if smid: edit(chat, smid, msg_txt)
    else: send(chat, msg_txt, mid)

def main():
    subprocess.run(["yt-dlp", "--version"])
    tg("deleteWebhook")
    start = time.time(); offset = None
    while time.time() - start < RUN_SECONDS:
        params = {"timeout": 50, "allowed_updates": json.dumps(["message"])}
        if offset: params["offset"] = offset
        try:
            res = requests.get(f"{API}/getUpdates", params=params, timeout=65).json()
        except Exception as e:
            print("poll error", e); time.sleep(5); continue
        if not res.get("ok"):
            print("poll fail", res); time.sleep(10); continue
        for u in res.get("result", []):
            offset = u["update_id"] + 1
            msg = u.get("message")
            if msg:
                try: handle(msg)
                except Exception as e:
                    print("handle error", e)
                    try: send(msg["chat"]["id"], "❌ یک خطای غیرمنتظره پیش آمد. دوباره امتحان کنید.")
                    except Exception: pass
    if offset:
        requests.get(f"{API}/getUpdates", params={"offset": offset, "timeout": 0}, timeout=30)

if __name__ == "__main__":
    main()
