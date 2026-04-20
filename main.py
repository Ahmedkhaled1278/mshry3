import os
import io
import json
import re
import sqlite3
import logging
import zipfile
import threading
from datetime import datetime
from flask import Flask, request, jsonify
import google.generativeai as genai
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

# ========= ENV =========
# التوكنز بتاعتك (مؤمنة وجاهزة)
TELEGRAM_TOKEN = "8635455994:AAHSYuIyoYAcDUpKZE4rxhpIMqbGuQXuJYo"
GEMINI_API_KEY = "AIzaSyBwITv6cxANbFt4cGUQ6ZawZsSg152lDRk"

# ========= Flask & AI Setup =========
app = Flask(__name__)
genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel('gemini-1.5-flash')

# ========= Telegram Application =========
# بنجهز التطبيق بس مش هنبدأ الـ polling لأننا شغالين Webhook
application = Application.builder().token(TELEGRAM_TOKEN).build()

# ========= Database Setup =========
DB_PATH = "projects.db" # في ريندر الملف هيكون في نفس المجلد

def get_db():
    return sqlite3.connect(DB_PATH)

def init_db():
    with get_db() as conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS projects
                        (user_id INTEGER, project_name TEXT, filename TEXT, content TEXT, created_at TEXT)''')

init_db()

# ========= Globals & Logging =========
current_project = {}
logging.basicConfig(level=logging.INFO)

# ========= Utils =========
def safe_json_load(text):
    try:
        clean = re.sub(r'```json|```', '', text)
        return json.loads(clean.strip())
    except: return None

def save_file(user_id, project, filename, content):
    with get_db() as conn:
        conn.execute("INSERT INTO projects VALUES (?, ?, ?, ?, ?)",
                     (user_id, project, filename, content, datetime.now().isoformat()))

# ========= AI Logic =========
def chat_with_ai(text):
    try:
        response = model.generate_content(f"انت مساعد ذكي اسمك 'الأمير المتمرد'، رد بالمصري خفيف: {text}")
        return response.text.strip()
    except: return "حصلت مشكلة في الاتصال بالذكاء الاصطناعي 😅"

def split_code_ai(text):
    try:
        res = model.generate_content(f"Split this code into files as JSON array [{{'filename':'...','code':'...'}}]:\n\n{text[:3000]}")
        parsed = safe_json_load(res.text)
        return parsed if parsed else [{"filename": "code.txt", "code": text}]
    except: return [{"filename": "code.txt", "code": text}]

# ========= Handlers =========
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🤖 أهلاً يا تميم! أنا جاهز على Render.\nاستخدم /new [اسم] عشان نبدأ.")

async def new_project(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    name = " ".join(context.args) if context.args else None
    if not name:
        await update.message.reply_text("⚠️ اكتب اسم المشروع كدة: /new bot")
        return
    current_project[user_id] = name
    await update.message.reply_text(f"✅ المشروع الحالي: {name}\nابعت الكود دلوقتي.")

async def finalize(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    project = current_project.get(user_id)
    if not project:
        await update.message.reply_text("❌ مفيش مشروع شغال.")
        return

    with get_db() as conn:
        files = conn.execute("SELECT filename, content FROM projects WHERE user_id=? AND project_name=?", (user_id, project)).fetchall()

    if not files:
        await update.message.reply_text("📭 المشروع فاضي.")
        return

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w') as z:
        for fname, content in files:
            z.writestr(f"{project}/{fname}", content)
    zip_buffer.seek(0)

    await update.message.reply_document(document=zip_buffer, filename=f"{project}.zip", caption=f"📦 مشروع {project} جاهز!")
    current_project.pop(user_id, None)

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    user_id = update.effective_user.id

    if text.lower() in ["done", "خلصت", "/done"]:
        await finalize(update, context)
        return

    if user_id in current_project and (len(text) > 200 or "import" in text or "def " in text):
        await update.message.reply_text("🧠 جاري تحليل الكود وتقسيمه...")
        files = split_code_ai(text)
        for f in files:
            save_file(user_id, current_project[user_id], f["filename"], f["code"])
        await update.message.reply_text(f"✅ تم حفظ {len(files)} ملف.")
    else:
        reply = chat_with_ai(text)
        await update.message.reply_text(reply)

# ========= Flask Routes =========
@app.route("/webhook", methods=["POST"])
async def webhook():
    try:
        # بنستخدم الطريقة دي عشان المكتبة الحديثة بتشتغل بـ async
        update = Update.de_json(request.get_json(force=True), application.bot)
        await application.process_update(update)
        return "ok"
    except Exception as e:
        print(f"Error: {e}")
        return "error", 500

@app.route("/")
def home(): return "Bot is Online! 🚀"

# ========= Run =========
# تسجيل الـ Handlers في الـ application
application.add_handler(CommandHandler("start", start))
application.add_handler(CommandHandler("new", new_project))
application.add_handler(CommandHandler("done", finalize))
application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

if __name__ == "__main__":
    # ريندر بيدينا بورت ولازم نستخدمه
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
