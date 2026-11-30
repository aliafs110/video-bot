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
WARP = "socks5h://127.0.0.1:40000"
HAS_WARP = bool(shutil.which("warp-cli"))
PROXIES = [None] + ([WARP] if HAS_WARP else [])
FAILS = 0
RESTART = False

def warp(*a):
    try: return subprocess.run(["warp-cli", "--accept-tos", *a], capture_output=True, text=True, timeout=20).stdout
    except Exception as e: return str(e)

def rotate_warp():
    """گرفتن یک آدرس اینترنتی تازه از Cloudflare"""
    if not HAS_WARP: return
    warp("disconnect"); warp("registration", "delete"); warp("registration", "new")
    warp("mode", "proxy"); warp("connect"); time.sleep(6)
    try:
        t = requests.get("https://www.cloudflare.com/cdn-cgi/trace", proxies={"https": WARP}, timeout=15).text
        print("warp rotated:", [l for l in t.splitlines() if l.startswith(("ip=", "warp="))])
    except Exception as e: print("warp check fail", e)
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
    combos = [(px, c) for px in PROXIES for c in CLIENTS]
    if HAS_WARP: combos += [("ROTATE", None), (WARP, None), (WARP, "tv,web_safari")]
    for px, c in combos:
        if px == "ROTATE":
            rotate_warp(); continue
        cmd = ["yt-dlp", "--no-playlist", "--no-warnings", "--socket-timeout", "15", "--retries", "2", "-o", os.path.join(d, "%(title).80s.%(ext)s"), *fmt]
        if c: cmd += ["--extractor-args", f"youtube:player_client={c}"]
        if px: cmd += ["--proxy", px]
        if COOKIES: cmd += ["--cookies", COOKIES]
        cmd.append(url)
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
        except subprocess.TimeoutExpired:
            last = "timeout"; print("try timeout", px, c); continue
        files = [f for f in glob.glob(os.path.join(d, "*")) if not f.endswith((".part", ".ytdl"))]
        if p.returncode == 0 and files:
            return d, max(files, key=os.path.getsize), ""
        last = (p.stderr or p.stdout)[-400:]
        print("try failed", px, c, last.strip().splitlines()[-1:] if last.strip() else "")
        for f in glob.glob(os.path.join(d, "*")): os.remove(f)
    return d, None, last


UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
PIN_RE = re.compile(r"(pinterest\.[a-z.]+|pin\.it)/", re.I)

def _best_video(vl):
    """از فهرست ویدیوهای پینترست، بهترین mp4 (یا HLS) را برمی‌گرداند"""
    if not vl: return None
    mp4 = [v for v in vl.values() if isinstance(v, dict) and str(v.get("url", "")).split("?")[0].endswith(".mp4")]
    if mp4: return max(mp4, key=lambda v: v.get("width") or 0)["url"]
    hls = [v for v in vl.values() if isinstance(v, dict) and ".m3u8" in str(v.get("url", ""))]
    return hls[0]["url"] if hls else None

def _img(images):
    if not images: return None
    for k in ("orig", "originals", "1200x", "736x", "564x"):
        if images.get(k, {}).get("url"): return images[k]["url"]
    return None

def pinterest_items(url):
    """فهرست عکس‌ها و ویدیوهای یک پین: [("photo"|"video", آدرس)]"""
    s = requests.Session(); s.headers["User-Agent"] = UA
    if "pin.it" in url.lower():
        url = s.get(url, allow_redirects=True, timeout=20).url
    m = re.search(r"/pin/(?:[^/?#]*?-)?(\d{6,})", url)
    if not m: return []
    pid = m.group(1)
    r = s.get("https://www.pinterest.com/resource/PinResource/get/",
              params={"source_url": f"/pin/{pid}/", "data": json.dumps({"options": {"id": pid, "field_set_key": "detailed"}, "context": {}})},
              headers={"Accept": "application/json", "X-Pinterest-PWS-Handler": "www/pin/[id].js", "X-Requested-With": "XMLHttpRequest"}, timeout=20)
    d = (r.json().get("resource_response") or {}).get("data") or {}
    out = []
    sp = d.get("story_pin_data") or {}
    for page in sp.get("pages") or []:
        for b in page.get("blocks") or []:
            v = _best_video(((b.get("video") or {}).get("video_list")))
            if v: out.append(("video", v)); continue
            i = _img((b.get("image") or {}).get("images"))
            if i: out.append(("photo", i))
    if not out:
        for slot in (d.get("carousel_data") or {}).get("carousel_slots") or []:
            i = _img(slot.get("images"))
            if i: out.append(("photo", i))
    if not out:
        v = _best_video(((d.get("videos") or {}).get("video_list")))
        if v: out.append(("video", v))
    if not out:
        i = _img(d.get("images"))
        if i: out.append(("photo", i))
    if not out:  # آخرین راه: تصویر og صفحه
        html = s.get(f"https://www.pinterest.com/pin/{pid}/", timeout=20).text
        mm = re.search(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"', html) or re.search(r'"(https://i\.pinimg\.com/originals/[^"]+)"', html)
        if mm: out.append(("photo", mm.group(1)))
    seen, res = set(), []
    for t, u in out:
        if u not in seen: seen.add(u); res.append((t, u))
    return res[:20]

def send_pinterest(chat, mid, items):
    photos = [u for t, u in items if t == "photo"]
    videos = [u for t, u in items if t == "video"]
    for i in range(0, len(photos), 10):
        grp = photos[i:i+10]
        if len(grp) == 1:
            r = tg("sendPhoto", chat_id=chat, photo=grp[0], reply_to_message_id=mid)
        else:
            r = tg("sendMediaGroup", chat_id=chat, reply_to_message_id=mid, media=json.dumps([{"type": "photo", "media": u} for u in grp]))
        if not r.get("ok"):
            for u in grp:  # اگر تلگرام نتوانست، فایل را خودمان می‌گیریم و می‌فرستیم
                try:
                    b = requests.get(u, headers={"User-Agent": UA}, timeout=60).content
                    requests.post(f"{API}/sendDocument", data={"chat_id": chat, "reply_to_message_id": mid}, files={"document": (os.path.basename(u.split("?")[0]) or "image.jpg", b)}, timeout=300)
                except Exception as e: print("pin photo fail", e)
    for u in videos:
        d = tempfile.mkdtemp(); f = os.path.join(d, "pinterest.mp4")
        try:
            if ".m3u8" in u:
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", u, "-c", "copy", "-bsf:a", "aac_adtstoasc", f], timeout=600)
            else:
                with requests.get(u, headers={"User-Agent": UA}, stream=True, timeout=60) as r, open(f, "wb") as fh:
                    for ch in r.iter_content(1 << 16): fh.write(ch)
            if os.path.exists(f) and os.path.getsize(f) / 1048576 <= MAX_MB:
                with open(f, "rb") as fh:
                    requests.post(f"{API}/sendVideo", data={"chat_id": chat, "reply_to_message_id": mid, "supports_streaming": "true"}, files={"video": ("pinterest.mp4", fh)}, timeout=600)
            else:
                send(chat, "ویدیوی پینترست بیشتر از ۵۰ مگابایت است و تلگرام اجازه‌ی فرستادنش را نمی‌دهد.", mid)
        finally:
            shutil.rmtree(d, ignore_errors=True)

def handle(msg):
    global FAILS, RESTART
    chat = msg["chat"]["id"]; mid = msg["message_id"]
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if ALLOWED and str(chat) not in ALLOWED:
        send(chat, f"این ربات خصوصی است.\nشناسه‌ی شما: {chat}"); return
    if text.startswith("/start") or text.startswith("/help"):
        send(chat, "سلام 🌷\nلینک را از یوتیوب، پینترست، آپارات یا اینستاگرام کپی کنید و همین‌جا بفرستید تا ویدیو یا عکس را برایتان بفرستم.\n\n🎵 اگر فقط صدا می‌خواهید، کنار لینک بنویسید: صدا\n\nشناسه‌ی شما: " + str(chat)); return
    m = URL_RE.search(text)
    if not m:
        send(chat, "لطفاً لینک ویدیو را بفرستید 🙂", mid); return
    url = m.group(0)
    audio = ("صدا" in text) or ("mp3" in text.lower())
    st = send(chat, "⏳ در حال دانلود… (معمولاً کمتر از یک دقیقه)", mid)
    if PIN_RE.search(url) and not audio:
        smid0 = (st.get("result") or {}).get("message_id")
        try:
            items = pinterest_items(url)
        except Exception as e:
            print("pinterest error", e); items = []
        if items:
            send_pinterest(chat, mid, items)
            if smid0: tg("deleteMessage", chat_id=chat, message_id=smid0)
            return
        # اگر نشد، با روش عمومی امتحان می‌کنیم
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
            FAILS += 1
            msg_txt += "\nیوتیوب این سرور را بست. ربات خودش سرورش را عوض می‌کند؛ ۴ دقیقه‌ی دیگر همین لینک را دوباره بفرستید 🙏"
            RESTART = True
        elif "Unsupported URL" in err:
            msg_txt += "\nاین لینک پشتیبانی نمی‌شود."
        else:
            msg_txt += "\nلینک را چک کنید یا کمی بعد دوباره بفرستید."
    else:
        msg_txt += f"\nحجم ویدیو بیشتر از {MAX_MB} مگابایت است (محدودیت تلگرام برای ربات‌ها). ویدیوی کوتاه‌تری بفرستید یا کنار لینک بنویسید: صدا"
    print("FAIL", url, err)
    if err and not RESTART:
        tail = [l for l in err.strip().splitlines() if l.strip()][-1:]
        if tail: msg_txt += "\n\n(کد خطا: " + tail[0][:120] + ")"
    if smid: edit(chat, smid, msg_txt)
    else: send(chat, msg_txt, mid)

def main():
    subprocess.run(["yt-dlp", "--version"])
    tg("deleteWebhook")
    start = time.time(); offset = None
    while time.time() - start < RUN_SECONDS and not RESTART:
        params = {"timeout": 50, "allowed_updates": json.dumps(["message"])}
        if offset: params["offset"] = offset
        try:
            res = requests.get(f"{API}/getUpdates", params=params, timeout=65).json()
        except Exception as e:
            print("poll error", e); time.sleep(5); continue
        if not res.get("ok"):
            print("poll fail", res); time.sleep(10); continue
        for u in res.get("result", []):
            if RESTART:
                msg = u.get("message")
                if msg: send(msg["chat"]["id"], "🔄 ربات در حال تعویض سرور است. این لینک را چند دقیقه‌ی دیگر خودش جواب می‌دهد.")
                break
            offset = u["update_id"] + 1
            msg = u.get("message")
            if msg:
                try: handle(msg)
                except Exception as e:
                    print("handle error", e)
                    try: send(msg["chat"]["id"], "❌ یک خطای غیرمنتظره پیش آمد. دوباره امتحان کنید.")
                    except Exception: pass
    print("exit; restart =", RESTART)
    if offset:
        requests.get(f"{API}/getUpdates", params={"offset": offset, "timeout": 0}, timeout=30)

if __name__ == "__main__":
    main()
