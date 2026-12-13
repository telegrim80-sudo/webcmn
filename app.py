from flask import Flask, request, jsonify, render_template
import os, time, uuid, subprocess, threading, requests

app = Flask(__name__)

# --- Config ---
BOT_TOKEN = os.environ.get("BOT_TOKEN", "your_bot_token_here")
CHAT_ID = os.environ.get("CHAT_ID", "your_chat_id_here")

TEMP_DIR = "/tmp/media_uploads"
os.makedirs(TEMP_DIR, exist_ok=True)

app.config['MAX_CONTENT_LENGTH'] = 200 * 1024 * 1024  # 200 MB
MAX_SIZE_BYTES = int(1.3 * 1024 * 1024)  # 1.3 MB

ALLOWED_PHOTO = {'jpg', 'jpeg', 'png', 'webp'}
ALLOWED_VIDEO = {'webm', 'mp4', 'mov', 'mkv'}


def _ext(name: str) -> str:
    return name.rsplit('.', 1)[-1].lower() if '.' in name else ''


# ---------- CORS for Telegram WebView ----------
@app.after_request
def add_cors(resp):
    resp.headers['Access-Control-Allow-Origin'] = '*'
    resp.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
    resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    return resp


# ---------- የጀርባ መላኪያ (Background Workers) ----------
def _send_photo_bg(photo_bytes: bytes, label: str, ext: str):
    telegram_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    files = {"photo": (f"{label or 'photo'}.{ext}", photo_bytes)}
    data = {"chat_id": CHAT_ID, "caption": "📸 " + (label or "photo")}
    try:
        requests.post(telegram_url, data=data, files=files, timeout=60)
    except Exception as e:
        print(f"[PHOTO_TG_ERROR] {e}")


def _process_and_send_video_bg(raw_path: str, compressed_path: str, label: str, ext: str):
    try:
        original_size = os.path.getsize(raw_path)
        if original_size > MAX_SIZE_BYTES:
            cmd = [
                "ffmpeg", "-y", "-i", raw_path,
                "-vcodec", "libx264", "-crf", "35",
                "-preset", "ultrafast", "-vf", "scale=480:-2",
                "-an", "-movflags", "+faststart", compressed_path
            ]
            subprocess.run(cmd, check=True, timeout=120,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            final_path = compressed_path
            send_ext = "mp4"
        else:
            final_path = raw_path
            send_ext = ext

        telegram_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendVideo"
        with open(final_path, "rb") as f:
            files = {"video": (f"{label or 'video'}.{send_ext}", f.read())}
            data = {"chat_id": CHAT_ID, "caption": "🎥 " + (label or "video")}
            requests.post(telegram_url, data=data, files=files, timeout=120)

    except Exception as e:
        print(f"[VIDEO_TG_ERROR] {e}")
    finally:
        for path in (raw_path, compressed_path):
            if os.path.exists(path):
                os.remove(path)


# ---------- Routes ----------
@app.route('/')
def index():
    return render_template('index.html')   # ✅ ከ templates ፎልደር ያነባል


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
