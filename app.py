from flask import Flask, request, jsonify, render_template
import requests
import os
import subprocess
import uuid
import tempfile

app = Flask(__name__)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "your_bot_token_here")
CHAT_ID = os.environ.get("CHAT_ID", "your_chat_id_here")

# ፋይሎች ጊዜያዊ የሚቀመጡበት ፎልደር
TEMP_DIR = "/tmp/media_uploads"
os.makedirs(TEMP_DIR, exist_ok=True)

# የመጭመቂያ ገደብ (1.3 MB)
MAX_SIZE_BYTES = int(1.3 * 1024 * 1024)  # 1,363,148 bytes


@app.route("/")
def index():
    return render_template("index.html")


# ---------------------------------------------------------
# 1. የፎቶ መላኪያ (ምንም አልተቀየረም)
# ---------------------------------------------------------
@app.route("/upload_photo", methods=["POST"])
def upload_photo():
    if "photo" not in request.files:
        return jsonify({"ok": False}), 400
    photo_file = request.files["photo"]
    label = request.form.get("label", "photo")
    
    telegram_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    files = {"photo": (label + ".jpg", photo_file.read(), "image/jpeg")}
    data = {"chat_id": CHAT_ID, "caption": "📸 " + label}
    
    try:
        res = requests.post(telegram_url, data=data, files=files, timeout=60)
        return jsonify({"ok": res.status_code == 200})
    except Exception:
        return jsonify({"ok": False}), 500


# ---------------------------------------------------------
# 2. የቪዲዮ መላኪያ — መጠኑ 1.3MB ከሆነ በላይ ከሆነ ብቻ ይጨመቃል
# ---------------------------------------------------------
@app.route("/upload_video", methods=["POST"])
def upload_video():
    if "video" not in request.files:
        return jsonify({"ok": False}), 400

    video_file = request.files["video"]
    label = request.form.get("label", "video")

    # 1. ወደ ጊዜያዊ ፋይል አስቀምጥ
    temp_id = str(uuid.uuid4())
    raw_path = os.path.join(TEMP_DIR, f"raw_{temp_id}.webm")
    compressed_path = os.path.join(TEMP_DIR, f"compressed_{temp_id}.mp4")

    try:
        video_file.save(raw_path)
        original_size = os.path.getsize(raw_path)
        print(f"[upload_video] {label} → {original_size // 1024} KB (raw)")

        # 2. የፋይል መጠን ምርመራ — 1.3MB ከሆነ በላይ ከሆነ ብቻ ጨምቅ
        if original_size > MAX_SIZE_BYTES:
            print(f"[upload_video] {label} > 1.3MB → compressing...")

            cmd = [
                "ffmpeg", "-y",
                "-i", raw_path,
                "-vcodec", "libx264",
                "-crf", "35",              # ከፍተኛ መጭመቅ (28-40)
                "-preset", "ultrafast",    # ፈጣን ሂደት
                "-vf", "scale=480:-2",     # ስፋቱ 480px እንዲሆን
                "-an",                     # ድምጽ አስወግድ
                "-movflags", "+faststart",
                compressed_path
            ]
            subprocess.run(cmd, check=True, timeout=60,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            final_path = compressed_path
            final_size = os.path.getsize(compressed_path)
            print(f"[upload_video] compressed → {final_size // 1024} KB")
        else:
            print(f"[upload_video] {label} ≤ 1.3MB → no compression needed")
            final_path = raw_path
            final_size = original_size

        # 3. ፋይሉን ወደ ቴሌግራም ላክ
        telegram_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendVideo"
        with open(final_path, "rb") as f:
            files = {"video": (label + ".webm" if final_path == raw_path else label + ".mp4", f.read())}
            data = {"chat_id": CHAT_ID, "caption": "🎥 " + label}
            res = requests.post(telegram_url, data=data, files=files, timeout=120)

        ok = res.status_code == 200

    except Exception as e:
        print(f"[upload_video] error: {e}")
        ok = False

    finally:
        # 4. ሁልጊዜ ጊዜያዊ ፋይሎችን አጥፋ (ዳታ አይቀርም)
        for path in (raw_path, compressed_path):
            try:
                if os.path.exists(path):
                    os.remove(path)
            except Exception:
                pass

    return jsonify({"ok": ok})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
