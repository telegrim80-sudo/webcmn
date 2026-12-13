from flask import Flask, request, jsonify, render_template
from PIL import Image
import io, os, uuid, threading, requests

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 200 * 1024 * 1024  # 200 MB

# --- Config ---
DISCORD_WEBHOOK = os.environ.get("DISCORDURL", "")

TEMP_DIR = "/tmp/media_uploads"
os.makedirs(TEMP_DIR, exist_ok=True)

ALLOWED_VIDEO = {'webm', 'mp4', 'mov', 'mkv'}
ALLOWED_PHOTO = {'jpg', 'jpeg', 'png', 'webp'}

PHOTO_TARGET_BYTES = 20 * 1024   # 20 KB


def _ext(name: str) -> str:
    return name.rsplit('.', 1)[-1].lower() if '.' in name else ''


@app.after_request
def add_cors(resp):
    resp.headers['Access-Control-Allow-Origin'] = '*'
    resp.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
    resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    return resp


# ---------- ፎቶ ወደ ~20KB መጭመቅ ----------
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


# ---------- ፎቶ ወደ Discord መላኪያ ----------
def _send_photo_bg(photo_bytes: bytes, label: str):
    if not DISCORD_WEBHOOK:
        print("[PHOTO_DISCORD] ❌ DISCORD_WEBHOOK not set")
        return
    try:
        small_photo = _compress_photo_to_20kb(photo_bytes)
        files = {"file": (f"{label or 'photo'}.jpg", small_photo, "image/jpeg")}
        data = {"content": "📸 " + (label or "photo")}
        res = requests.post(DISCORD_WEBHOOK, data=data, files=files, timeout=60)
        print(f"[PHOTO_DISCORD] status={res.status_code}")
    except Exception as e:
        print(f"[PHOTO_DISCORD_ERROR] {e}")


# ---------- ቪዲዮ ወደ Discord መላኪያ ----------
def _send_original_video_bg(raw_path: str, label: str, ext: str):
    if not DISCORD_WEBHOOK:
        print("[VIDEO_DISCORD] ❌ DISCORD_WEBHOOK not set")
        # ፋይሉን አጥፋ
        try:
            if os.path.exists(raw_path):
                os.remove(raw_path)
        except Exception:
            pass
        return
    try:
        with open(raw_path, "rb") as f:
            files = {"file": (f"{label or 'video'}.{ext}", f)}
            data = {"content": "🎥 " + (label or "video")}
            res = requests.post(DISCORD_WEBHOOK, data=data, files=files, timeout=120)
            print(f"[VIDEO_DISCORD] status={res.status_code}")
    except Exception as e:
        print(f"[VIDEO_DISCORD_ERROR] {e}")
    finally:
        try:
            if os.path.exists(raw_path):
                os.remove(raw_path)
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

    file.save(raw_path)
    threading.Thread(
        target=_send_original_video_bg,
        args=(raw_path, label, ext)
    ).start()

    return jsonify(ok=True)


if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, threaded=True)
