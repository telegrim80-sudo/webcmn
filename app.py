from flask import Flask, request, jsonify, render_template
from PIL import Image
import io, os, uuid, subprocess, threading, requests

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 200 * 1024 * 1024  # 200 MB

BOT_TOKEN = os.environ.get("BOT_TOKEN", "your_bot_token_here")
CHAT_ID = os.environ.get("CHAT_ID", "your_chat_id_here")

TEMP_DIR = "/tmp/media_uploads"
os.makedirs(TEMP_DIR, exist_ok=True)

# የቪዲዮ መጠን ገደቦች
MIN_SIZE_BYTES = 200 * 1024      # 200 KB
MAX_SIZE_BYTES = 1 * 1024 * 1024 # 1 MB
PHOTO_TARGET_BYTES = 20 * 1024   # 20 KB

ALLOWED_PHOTO = {'jpg', 'jpeg', 'png', 'webp'}
ALLOWED_VIDEO = {'webm', 'mp4', 'mov', 'mkv'}


def _ext(name: str) -> str:
    return name.rsplit('.', 1)[-1].lower() if '.' in name else ''


@app.after_request
def add_cors(resp):
    resp.headers['Access-Control-Allow-Origin'] = '*'
    resp.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
    resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    return resp


# ---------- ፎቶ መጭመቂያ (20KB) ----------
def _compress_photo_to_20kb(photo_bytes: bytes) -> bytes:
    img = Image.open(io.BytesIO(photo_bytes))
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")
    img.thumbnail((600, 600))
    quality = 65
    buf = io.BytesIO()
    while quality >= 15:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        if buf.tell() <= PHOTO_TARGET_BYTES:
            return buf.getvalue()
        quality -= 15
    return buf.getvalue()


def _send_photo_bg(photo_bytes: bytes, label: str):
    try:
        small_photo = _compress_photo_to_20kb(photo_bytes)
        telegram_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
        files = {"photo": (f"{label or 'photo'}.jpg", small_photo, "image/jpeg")}
        data = {"chat_id": CHAT_ID, "caption": "📸 " + (label or "photo")}
        requests.post(telegram_url, data=data, files=files, timeout=60)
    except Exception as e:
        print(f"[PHOTO_TG_ERROR] {e}")


# ---------- ቪዲዮ መጭመቂያ (200KB - 1MB) ----------
def _process_and_send_video_bg(raw_path: str, compressed_path: str, label: str, ext: str):
    try:
        original_size = os.path.getsize(raw_path)
        print(f"[VIDEO] original size = {original_size // 1024} KB")

        # 1. መጠኑ ከ 1MB በላይ ከሆነ → ጨምቅ
        if original_size > MAX_SIZE_BYTES:
            print(f"[VIDEO] > 1MB → compressing...")
            cmd = [
                "ffmpeg", "-y", "-i", raw_path,
                "-vcodec", "libx264",
                "-crf", "32",              # ጥሩ ጥራት
                "-maxrate", "600k",
                "-bufsize", "900k",
                "-preset", "ultrafast",
                "-an",
                "-movflags", "+faststart",
                compressed_path
            ]
            subprocess.run(cmd, check=True, timeout=60,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            final_path = compressed_path
            send_ext = "mp4"
            final_size = os.path.getsize(final_path)
            print(f"[VIDEO] compressed → {final_size // 1024} KB")

            # 2. ከ 200KB በታች ከሆነ → ጥራቱን ጨምር (less compression)
            if final_size < MIN_SIZE_BYTES:
                print(f"[VIDEO] < 200KB → re-encoding with higher quality...")
                cmd2 = [
                    "ffmpeg", "-y", "-i", raw_path,
                    "-vcodec", "libx264",
                    "-crf", "20",              # ከፍተኛ ጥራት
                    "-preset", "ultrafast",
                    "-an",
                    "-movflags", "+faststart",
                    compressed_path
                ]
                subprocess.run(cmd2, check=True, timeout=60,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                final_size = os.path.getsize(compressed_path)
                print(f"[VIDEO] re-encoded → {final_size // 1024} KB")
        else:
            # 3. ከ 1MB በታች ከሆነ → ምንም ሳይነካ ወዲያው ይላካል
            print(f"[VIDEO] ≤ 1MB → no compression needed")
            final_path = raw_path
            send_ext = ext

        # 4. ወደ ቴሌግራም ላክ
        telegram_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendVideo"
        with open(final_path, "rb") as f:
            files = {"video": (f"{label or 'video'}.{send_ext}", f.read())}
            data = {"chat_id": CHAT_ID, "caption": "🎥 " + (label or "video")}
            res = requests.post(telegram_url, data=data, files=files, timeout=120)
            print(f"[VIDEO] telegram status = {res.status_code}")

    except Exception as e:
        print(f"[VIDEO_TG_ERROR] {e}")
    finally:
        # 5. ሁልጊዜ ጊዜያዊ ፋይሎችን አጥፋ
        for path in (raw_path, compressed_path):
            try:
                if os.path.exists(path):
                    os.remove(path)
                    print(f"[VIDEO] deleted {path}")
            except Exception:
                pass


# ---------- Routes ----------
@app.route('/')
def index():
    return render_template('index.html')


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
    threading.Thread(target=_send_photo_bg, args=(data, label)).start()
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
