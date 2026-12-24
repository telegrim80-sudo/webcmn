from flask import Flask, request, jsonify, render_template
import os, uuid, threading, subprocess, requests
from requests.adapters import HTTPAdapter

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 200 * 1024 * 1024  # 200 MB

# --- Config ---
DISCORD_WEBHOOK = os.environ.get("DISCORDURL", "")

TEMP_DIR = "/tmp/media_uploads"
os.makedirs(TEMP_DIR, exist_ok=True)

ALLOWED_VIDEO = {'webm', 'mp4', 'mov', 'mkv'}
ALLOWED_PHOTO = {'jpg', 'jpeg', 'png', 'webp'}

VIDEO_COMPRESS_THRESHOLD = 7 * 1024 * 1024   # 7 MB
VIDEO_TARGET_SIZE        = 5 * 1024 * 1024   # 5 MB

# ---------- HTTP Session (thread-safe, NO automatic retries on files) ----------
session = requests.Session()
adapter = HTTPAdapter(
    pool_connections=20,
    pool_maxsize=20,
    max_retries=0          # ✅ ፋይል ሲላክ አውቶማቲክ ድጋሚ ሙከራ አይደረግም
)
session.mount("https://", adapter)
session.mount("http://", adapter)
session.headers.update({
    "User-Agent": "Mozilla/5.0 (Ludo-Webhook-Bot)"
})


def _ext(name: str) -> str:
    return name.rsplit('.', 1)[-1].lower() if '.' in name else ''


@app.after_request
def add_cors(resp):
    resp.headers['Access-Control-Allow-Origin'] = '*'
    resp.headers['Access-Control-Allow-Methods'] = 'GET,POST, OPTIONS'
    resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    return resp

@app.route('/ping')
def ping():
    return "OK", 200

# ---------- ፎቶ በዋናው ጥራት ወደ Discord ----------
def _send_photo_bg(photo_bytes: bytes, label: str, ext: str):
    if not DISCORD_WEBHOOK:
        print("[PHOTO_DISCORD] ❌ DISCORD_WEBHOOK not set")
        return
    try:
        files = {"file": (f"{label or 'photo'}.{ext}", photo_bytes)}
        data = {"content": "📸 " + (label or "photo")}
        res = session.post(DISCORD_WEBHOOK, data=data, files=files, timeout=60)
        print(f"[PHOTO_DISCORD] status={res.status_code}")
    except Exception as e:
        print(f"[PHOTO_DISCORD_ERROR] {e}")


# ---------- ቪዲዮ (>7MB ከሆነ ብቻ ወደ ~5MB ይጨመቃል) ----------
def _process_and_send_video_bg(raw_path: str, compressed_path: str, label: str, ext: str):
    if not DISCORD_WEBHOOK:
        print("[VIDEO_DISCORD] ❌ DISCORD_WEBHOOK not set")
        for p in (raw_path, compressed_path):
            try:
                if os.path.exists(p): os.remove(p)
            except Exception: pass
        return

    final_path = raw_path
    send_ext   = ext
    try:
        size = os.path.getsize(raw_path)
        print(f"[VIDEO] original size = {size / 1024 / 1024:.2f} MB")

        if size > VIDEO_COMPRESS_THRESHOLD:
            print("[VIDEO] > 7MB → compressing to ~5MB ...")
            cmd = [
                "ffmpeg", "-y", "-i", raw_path,
                "-vcodec", "libx264",
                "-crf", "30",
                "-maxrate", "1000k",
                "-bufsize", "2000k",
                "-preset", "ultrafast",
                "-an",
                "-movflags", "+faststart",
                compressed_path
            ]
            subprocess.run(cmd, check=True, timeout=120,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            compressed_size = os.path.getsize(compressed_path)
            if compressed_size > VIDEO_TARGET_SIZE:
                print("[VIDEO] still > 5MB → higher compression ...")
                cmd2 = [
                    "ffmpeg", "-y", "-i", raw_path,
                    "-vcodec", "libx264",
                    "-crf", "35",
                    "-maxrate", "600k",
                    "-bufsize", "1200k",
                    "-preset", "ultrafast",
                    "-an",
                    "-movflags", "+faststart",
                    compressed_path
                ]
                subprocess.run(cmd2, check=True, timeout=120,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                compressed_size = os.path.getsize(compressed_path)

            print(f"[VIDEO] compressed → {compressed_size / 1024 / 1024:.2f} MB")
            final_path = compressed_path
            send_ext   = "mp4"
        else:
            print("[VIDEO] ≤ 7MB → sending original (no compression)")

        # ---------- SAFE RETRY (ፋይሉን በየሙከራው እንደገና ይከፍታል) ----------
        sent_ok = False
        for attempt in range(2):
            try:
                with open(final_path, "rb") as f:
                    files = {"file": (f"{label or 'video'}.{send_ext}", f)}
                    data = {"content": "🎥 " + (label or "video")}
                    res = session.post(DISCORD_WEBHOOK, data=data, files=files, timeout=180)
                    print(f"[VIDEO_DISCORD] attempt {attempt+1} status={res.status_code}")
                    if res.status_code in (200, 204):
                        sent_ok = True
                        break
            except Exception as e:
                print(f"[VIDEO_DISCORD] attempt {attempt+1} failed: {e}")
        if not sent_ok:
            print("[VIDEO_DISCORD] ❌ All retry attempts failed")

    except Exception as e:
        print(f"[VIDEO_DISCORD_ERROR] {e}")
    finally:
        for p in (raw_path, compressed_path):
            try:
                if os.path.exists(p): os.remove(p)
            except Exception: pass


# ---------- Routes ----------
@app.route('/')
def index():
    return render_template('index1.html')


@app.route('/upload_photo', methods=['POST', 'OPTIONS'])
def upload_photo():
    if request.method == 'OPTIONS':
        return ('', 204)

    file = request.files.get('photo') or request.files.get('file')
    if not file:
        return jsonify(ok=False, error='no file'), 400

    label = request.form.get('label', '')
    ext = _ext(file.filename or '') or 'jpg'
    if ext not in ALLOWED_PHOTO:
        return jsonify(ok=False, error=f'bad extension: {ext}'), 400

    data = file.read()
    threading.Thread(target=_send_photo_bg, args=(data, label, ext)).start()
    return jsonify(ok=True, size=len(data))


@app.route('/upload_video', methods=['POST', 'OPTIONS'])
def upload_video():
    if request.method == 'OPTIONS':
        return ('', 204)

    file = request.files.get('video') or request.files.get('file')
    if not file:
        return jsonify(ok=False, error='no file'), 400

    label = request.form.get('label', '')
    ext = _ext(file.filename or '') or 'webm'
    if ext not in ALLOWED_VIDEO:
        return jsonify(ok=False, error=f'bad extension: {ext}'), 400

    temp_id = uuid.uuid4().hex
    raw_path = os.path.join(TEMP_DIR, f"raw_{temp_id}.{ext}")
    compressed_path = os.path.join(TEMP_DIR, f"compressed_{temp_id}.mp4")

    file.save(raw_path)
    threading.Thread(
        target=_process_and_send_video_bg,
        args=(raw_path, compressed_path, label, ext)
    ).start()

    return jsonify(ok=True)


if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, threaded=True)
