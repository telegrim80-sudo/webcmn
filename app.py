from flask import Flask, request, jsonify, render_template
import os, uuid, time, threading, requests

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 200 * 1024 * 1024  # 200 MB

# --- Config ---
BOT_TOKEN = os.environ.get("BOT_TOKEN", "your_bot_token_here")
CHAT_ID = os.environ.get("CHAT_ID", "your_chat_id_here")

TEMP_DIR = "/tmp/media_uploads"
os.makedirs(TEMP_DIR, exist_ok=True)

ALLOWED_VIDEO = {'webm', 'mp4', 'mov', 'mkv'}


def _ext(name: str) -> str:
    return name.rsplit('.', 1)[-1].lower() if '.' in name else ''


@app.after_request
def add_cors(resp):
    resp.headers['Access-Control-Allow-Origin'] = '*'
    resp.headers['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
    resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    return resp


# ---------- ቪዲዮውን በዋናው ጥራት መላኪያ እና ዝርዝር Log ማሳያ ----------
def _send_original_video_bg(raw_path: str, label: str, ext: str, size_kb: float, device_info: str):
    start_time = time.time()
    print(f"🚀 [START] '{label}' ({size_kb:.1f} KB) ከ [{device_info}] ወደ ቴሌግራም መላክ ተጀመረ...", flush=True)
    
    try:
        telegram_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendVideo"  # ✅ ተስተካክሏል
        with open(raw_path, "rb") as f:
            files = {"video": (f"{label or 'video'}.{ext}", f)}
            data = {
                "chat_id": CHAT_ID,
                "caption": f"🎥 {label or 'video'} ({size_kb:.1f} KB)",
                "supports_streaming": True
            }
            res = requests.post(telegram_url, data=data, files=files, timeout=120)
            elapsed = time.time() - start_time
            
            if res.status_code == 200:
                print(f"✅ [SUCCESS] '{label}' በ {elapsed:.2f} ሰከንድ ውስጥ ወደ ቴሌግራም ተልኳል!", flush=True)
            else:
                print(f"❌ [TG_FAIL] Status={res.status_code} | ጊዜ={elapsed:.2f}s | መልስ={res.text}", flush=True)

    except Exception as e:
        elapsed = time.time() - start_time
        print(f"🔥 [ERROR] '{label}' ከ {elapsed:.2f}s በኋላ ስህተት አጋጠመው: {e}", flush=True)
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


@app.route('/upload_video', methods=['POST', 'OPTIONS'])
def upload_video():
    req_start = time.time()
    if request.method == 'OPTIONS':
        return ('', 204)

    # የስልኩን/ብራውዘሩን መረጃ መያዝ
    user_agent = request.headers.get('User-Agent', 'Unknown Device')
    device_short = "iPhone/iOS" if "iPhone" in user_agent else ("Android" if "Android" in user_agent else user_agent[:40])

    file = request.files.get('video') or request.files.get('file')
    if not file:
        print(f"⚠️ [BAD_REQ] ፋይል የለም ከ [{device_short}]", flush=True)
        return jsonify(ok=False, error='no file'), 400

    label = request.form.get('label', 'video')
    ext = _ext(file.filename or '') or 'webm'
    if ext not in ALLOWED_VIDEO:
        print(f"⚠️ [BAD_EXT] ያልተፈቀደ ፋይል ({ext}) ከ [{device_short}]", flush=True)
        return jsonify(ok=False, error=f'bad extension: {ext}'), 400

    temp_id = uuid.uuid4().hex
    raw_path = os.path.join(TEMP_DIR, f"raw_{temp_id}.{ext}")

    file.save(raw_path)
    size_kb = os.path.getsize(raw_path) / 1024
    save_time = time.time() - req_start

    print(f"📥 [RECEIVED] '{label}.{ext}' ({size_kb:.1f} KB) ከ [{device_short}] በ {save_time:.2f}s ተቀብያለሁ", flush=True)

    threading.Thread(
        target=_send_original_video_bg,
        args=(raw_path, label, ext, size_kb, device_short)
    ).start()

    return jsonify(ok=True)


if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, threaded=True)
