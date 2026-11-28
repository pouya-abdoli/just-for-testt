import asyncio
import hmac
import json
import os
import time
import urllib.request
import uuid

from flask import Flask, jsonify, request, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_DIR = os.path.join(BASE_DIR, "public")


def _load_dotenv(path):
    """Tiny .env loader for local development (Vercel uses its own env vars)."""
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(os.path.join(BASE_DIR, ".env"))

# Only the "public" folder is served as static files, so app.py and .env are never exposed.
app = Flask(__name__, static_folder=PUBLIC_DIR, static_url_path="")

# Vercel request bodies are limited to 4.5 MB, so uploads are capped at 4 MB.
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

# ---------------- Admin credentials (set them as environment variables) ----------------
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

# ---------------- Storage ----------------
# On Vercel: Upstash Redis (data) + Vercel Blob (images).
# Locally (no env vars): site_data.json + uploads/ folder.
def _find_env(*suffixes):
    """Find an env var by exact name or by suffix (Vercel lets you add a custom prefix)."""
    for name in suffixes:
        if os.environ.get(name):
            return os.environ[name]
    for key, value in os.environ.items():
        if value and any(key.endswith(sfx) for sfx in suffixes):
            return value
    return None


KV_URL = _find_env("KV_REST_API_URL", "UPSTASH_REDIS_REST_URL", "REST_API_URL")
KV_TOKEN = _find_env("KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_TOKEN", "REST_API_TOKEN")
ON_VERCEL = bool(os.environ.get("VERCEL"))
REDIS_URL = _find_env("REDIS_URL")  # standard redis:// connection string
_redis_client = None


def _client():
    """Lazy redis-py client (reused between requests)."""
    global _redis_client
    if _redis_client is None:
        import redis

        _redis_client = redis.from_url(REDIS_URL, decode_responses=True, socket_timeout=8, socket_connect_timeout=8)
    return _redis_client
BLOB_TOKEN = os.environ.get("BLOB_READ_WRITE_TOKEN")
DATA_KEY = "sr-web:data"

LOCAL_DATA_FILE = os.path.join(BASE_DIR, "site_data.json")
LOCAL_UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")

DEFAULT_DATA = {
    "phoneNumber": "09924080086",
    "services": [
        {
            "id": "web-pro",
            "badge": "پیشنهاد ویژه",
            "title": "طراحی وب‌سایت مدرن",
            "price": "۸,۵۰۰,۰۰۰ تومان",
            "featured": True,
            "features": [
                "طراحی کاملاً واکنش‌گرا (موبایل و دسکتاپ)",
                "سرعت بالا و رابط کاربری چشم‌نواز",
                "تحویل منظم و اصولی",
            ],
        },
        {
            "id": "brand-combo",
            "badge": "پکیج کامل",
            "title": "طراحی سایت + طراحی لوگو",
            "price": "۱۰,۰۰۰,۰۰۰ تومان",
            "featured": False,
            "features": [
                "طراحی لوگو و ست رنگ اختصاصی",
                "طراحی وب‌سایت هماهنگ با لوگو",
                "پشتیبانی و مشاوره اولیه",
            ],
        },
    ],
    "designs": [
        {
            "id": "d2",
            "category": "web",
            "categoryLabel": "طراحی سایت",
            "title": "طراحی لندینگ‌پیج استارتاپ و خدمات",
            "description": "چیدمان تمیز، دکمه‌های فراخوان واضح و نمایش تعرفه‌ها و نمونه‌کارها.",
            "image": "https://images.unsplash.com/photo-1460925895917-afdab827c52f?auto=format&fit=crop&w=800&q=80",
        },
        {
            "id": "d3",
            "category": "web",
            "categoryLabel": "طراحی سایت",
            "title": "قالب معرفی برند و نمونه کار",
            "description": "نمایش منظم پروژه‌ها با قابلیت دسته‌بندی و مشاهده بزرگ‌نمایی.",
            "image": "https://images.unsplash.com/photo-1507238691740-187a5b1d37b8?auto=format&fit=crop&w=800&q=80",
        },
        {
            "id": "d4",
            "category": "logo",
            "categoryLabel": "طراحی لوگو",
            "title": "طراحی نشان مینیمال برند شخصی",
            "description": "تمرکز بر خوانایی بالا در سایزهای کوچک مانند آواتار و سربرگ.",
            "image": "https://images.unsplash.com/photo-1626785774573-4b799315345d?auto=format&fit=crop&w=800&q=80",
        },
    ],
    "orders": [],
}


def _fresh_default():
    return json.loads(json.dumps(DEFAULT_DATA))


def _redis(command):
    """Run one Redis command through the Upstash REST API."""
    req = urllib.request.Request(
        KV_URL,
        data=json.dumps(command).encode("utf-8"),
        headers={"Authorization": f"Bearer {KV_TOKEN}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.load(resp).get("result")


def load_data():
    if ON_VERCEL and not (REDIS_URL or (KV_URL and KV_TOKEN)):
        raise RuntimeError("Database not connected: no REDIS_URL env var found.")
    if REDIS_URL:
        raw = _client().get(DATA_KEY)
        if raw:
            return json.loads(raw)
        data = _fresh_default()
        save_data(data)
        return data
    if KV_URL and KV_TOKEN:
        raw = _redis(["GET", DATA_KEY])
        if raw:
            return json.loads(raw)
        data = _fresh_default()
        save_data(data)
        return data

    if not os.path.exists(LOCAL_DATA_FILE):
        data = _fresh_default()
        save_data(data)
        return data
    with open(LOCAL_DATA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_data(data):
    if REDIS_URL:
        _client().set(DATA_KEY, json.dumps(data, ensure_ascii=False))
        return
    if KV_URL and KV_TOKEN:
        _redis(["SET", DATA_KEY, json.dumps(data, ensure_ascii=False)])
        return
    with open(LOCAL_DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def is_authorized(req):
    """Reads username/password from JSON or FormData."""
    if not ADMIN_USERNAME or not ADMIN_PASSWORD:
        return False  # credentials not configured -> nobody can log in
    data = req.get_json(silent=True) or {}
    username = str(data.get("username") or req.form.get("username") or "")
    password = str(data.get("password") or req.form.get("password") or "")
    return hmac.compare_digest(username, ADMIN_USERNAME) and hmac.compare_digest(password, ADMIN_PASSWORD)


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# ---------------- Pages ----------------
@app.route("/")
def index():
    return send_from_directory(PUBLIC_DIR, "index.html")


@app.route("/uploads/<path:filename>")
def local_uploaded_file(filename):
    """Only used in local development (on Vercel, images live in Vercel Blob)."""
    return send_from_directory(LOCAL_UPLOAD_DIR, filename)


# ---------------- API ----------------
@app.route("/api/data", methods=["GET"])
def get_public_data():
    data = load_data()
    return jsonify({
        "phoneNumber": data.get("phoneNumber", "09924080086"),
        "services": data.get("services", []),
        "designs": data.get("designs", []),
    })


@app.route("/api/login", methods=["POST"])
def admin_login():
    if not is_authorized(request):
        return jsonify({"ok": False, "error": "نام کاربری یا رمز عبور اشتباه است."}), 401
    data = load_data()
    return jsonify({
        "ok": True,
        "services": data.get("services", []),
        "designs": data.get("designs", []),
        "orders": data.get("orders", []),
    })


@app.route("/api/services", methods=["POST"])
def add_service():
    if not is_authorized(request):
        return jsonify({"ok": False, "error": "دسترسی غیرمجاز"}), 401

    body = request.get_json() or {}
    data = load_data()
    new_service = {
        "id": f"srv-{int(time.time() * 1000)}",
        "badge": str(body.get("badge", "جدید")).strip() or "جدید",
        "title": str(body.get("title", "")).strip(),
        "price": str(body.get("price", "")).strip(),
        "featured": bool(body.get("featured", False)),
        "features": body.get("features", []),
    }
    data["services"].append(new_service)
    save_data(data)
    return jsonify({"ok": True, "services": data["services"]})


@app.route("/api/services/<srv_id>", methods=["DELETE"])
def delete_service(srv_id):
    if not is_authorized(request):
        return jsonify({"ok": False, "error": "دسترسی غیرمجاز"}), 401

    data = load_data()
    data["services"] = [s for s in data["services"] if s.get("id") != srv_id]
    save_data(data)
    return jsonify({"ok": True, "services": data["services"]})


@app.route("/api/designs", methods=["POST"])
def add_design():
    if not is_authorized(request):
        return jsonify({"ok": False, "error": "دسترسی غیرمجاز"}), 401

    body = request.get_json() or {}
    data = load_data()
    category = body.get("category", "web")
    new_design = {
        "id": f"des-{int(time.time() * 1000)}",
        "category": category,
        "categoryLabel": "طراحی لوگو" if category == "logo" else "طراحی سایت",
        "title": str(body.get("title", "")).strip(),
        "description": str(body.get("description", "")).strip(),
        "image": str(body.get("image", "")).strip(),
    }
    data["designs"].insert(0, new_design)
    save_data(data)
    return jsonify({"ok": True, "designs": data["designs"]})


@app.route("/api/designs/<des_id>", methods=["DELETE"])
def delete_design(des_id):
    if not is_authorized(request):
        return jsonify({"ok": False, "error": "دسترسی غیرمجاز"}), 401

    data = load_data()
    data["designs"] = [d for d in data["designs"] if d.get("id") != des_id]
    save_data(data)
    return jsonify({"ok": True, "designs": data["designs"]})


@app.route("/api/orders", methods=["POST"])
def create_order():
    body = request.get_json() or {}
    name = str(body.get("name", "")).strip()[:100]
    phone = str(body.get("phone", "")).strip()[:30]
    service = str(body.get("service", "")).strip()[:200]
    notes = str(body.get("notes", "")).strip()[:1000]

    if not name or not phone or not service:
        return jsonify({"ok": False, "error": "نام، شماره تماس و انتخاب پکیج الزامی است."}), 400

    data = load_data()
    order = {
        "id": f"ord-{int(time.time() * 1000)}",
        "name": name,
        "phone": phone,
        "service": service,
        "notes": notes,
        "createdAt": time.strftime("%Y-%m-%d %H:%M"),
    }
    data["orders"].insert(0, order)
    save_data(data)

    print(f"[New order SR WEB] name: {name} | phone: {phone} | service: {service}")
    return jsonify({"ok": True, "message": "سفارش شما ثبت شد."})


@app.route("/api/upload-image", methods=["POST"])
def upload_image():
    if not is_authorized(request):
        return jsonify({"ok": False, "error": "دسترسی غیرمجاز"}), 401

    if "image" not in request.files:
        return jsonify({"ok": False, "error": "فایلی ارسال نشده است."}), 400

    file = request.files["image"]
    if file.filename == "":
        return jsonify({"ok": False, "error": "نام فایل خالی است."}), 400

    if not allowed_file(file.filename):
        return jsonify({"ok": False, "error": "فرمت عکس مجاز نیست (فقط PNG, JPG, JPEG, WEBP)."}), 400

    ext = file.filename.rsplit(".", 1)[1].lower()
    filename = f"{uuid.uuid4().hex}.{ext}"

    if BLOB_TOKEN:
        # Production: upload to Vercel Blob (public store) and return its URL
        from vercel import blob

        result = asyncio.run(blob.put_blob(
            f"designs/{filename}",
            file.read(),
            access="public",
            content_type=file.mimetype or "application/octet-stream",
        ))
        return jsonify({"ok": True, "url": result.url})

    # Local development: save to the uploads/ folder
    os.makedirs(LOCAL_UPLOAD_DIR, exist_ok=True)
    file.save(os.path.join(LOCAL_UPLOAD_DIR, filename))
    return jsonify({"ok": True, "url": f"/uploads/{filename}"})


@app.errorhandler(500)
def server_error(e):
    return jsonify({"ok": False, "error": "Server error. Check the Vercel logs."}), 500


@app.errorhandler(RuntimeError)
def runtime_error(e):
    return jsonify({"ok": False, "error": str(e)}), 500


@app.errorhandler(413)
def too_large(e):
    return jsonify({"ok": False, "error": "حجم عکس بیشتر از ۴ مگابایت است."}), 413


if __name__ == "__main__":
    print("SR WEB server: http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=True)
