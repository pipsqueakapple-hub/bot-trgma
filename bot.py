import logging
import sqlite3
import asyncio
import io
import os
import sys
import time
import json
import random
import datetime
from threading import Thread

# استيراد المكتبات الأساسية لضمان استقرار العمل 24/7
try:
    from aiogram import Bot, Dispatcher, types
    from aiogram.utils import executor, exceptions
    from aiogram.dispatcher import FSMContext
    from aiogram.dispatcher.filters.state import State, StatesGroup
    from aiogram.contrib.fsm_storage.memory import MemoryStorage
    from aiogram.types import (
        InlineKeyboardMarkup, InlineKeyboardButton, 
        ReplyKeyboardMarkup, KeyboardButton, ContentType, InputFile
    )
    from googletrans import Translator, LANGUAGES
    import pytesseract
    from PIL import Image
    import docx # للتعامل مع ملفات الوورد
    import fitz # للتعامل مع ملفات PDF
except ImportError as e:
    print(f"Error: Missing library {e}. Please install requirements.")

# --- [ الإعدادات الثابتة للهوية ] ---
API_TOKEN = '8536531610:AAF1_8GBTNbskYyxtedG4V2vbjqLfEX3uWY'
ADMIN_ID = 7966495215
CHANNEL_ID = "@SSD_7"
CHANNEL_URL = "https://t.me/SSD_7"

# إعدادات اللوج الفني التفصيلي
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[logging.FileHandler("system_v6.log"), logging.StreamHandler()]
)
logger = logging.getLogger("EmpireTranslator")

# --- [ هيكلة الحالات البرمجية FSM ] ---

class BotStates(StatesGroup):
    """إدارة الجلسات والمسارات داخل البوت"""
    MAIN_MENU = State()
    SELECT_LANGUAGE = State()
    BROADCAST_PROCESS = State()
    DOCUMENT_PROCESSING = State()
    AI_ASSISTANT_MODE = State()
    USER_SUPPORT = State()
    ADMIN_BAN_SYSTEM = State()

# --- [ محرك قاعدة البيانات - SQLite Architecture ] ---

class GlobalDatabase:
    """إدارة البيانات الضخمة للمستخدمين والعمليات"""
    def __init__(self, db_name="empire_data_v6.db"):
        self.connection = sqlite3.connect(db_name, check_same_thread=False)
        self.cursor = self.connection.connection.cursor()
        self._initialize_system()

    def _initialize_system(self):
        # إنشاء جدول المستخدمين العملاق
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS users (
            u_id INTEGER PRIMARY KEY,
            username TEXT,
            fullname TEXT,
            target_lang TEXT DEFAULT 'ar',
            total_req INTEGER DEFAULT 0,
            join_date TEXT,
            is_banned INTEGER DEFAULT 0,
            is_premium INTEGER DEFAULT 0,
            last_seen TEXT
        )''')
        # جدول القاموس الشخصي لكل مستخدم
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS dictionary (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            u_id INTEGER,
            original TEXT,
            translated TEXT,
            timestamp TEXT
        )''')
        # جدول سجلات الأخطاء والعمليات
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS system_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            u_id INTEGER,
            action_type TEXT,
            status TEXT,
            created_at TEXT
        )''')
        # جدول الإعدادات العامة
        self.cursor.execute('''CREATE TABLE IF NOT EXISTS config (
            key TEXT PRIMARY KEY,
            value TEXT
        )''')
        self.connection.commit()

    def register_user(self, uid, user, name):
        date = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        self.cursor.execute(
            "INSERT OR IGNORE INTO users (u_id, username, fullname, join_date, last_seen) VALUES (?, ?, ?, ?, ?)",
            (uid, user, name, date, date)
        )
        self.connection.commit()

    def get_user_data(self, uid):
        self.cursor.execute("SELECT * FROM users WHERE u_id = ?", (uid,))
        return self.cursor.fetchone()

    def update_language(self, uid, lang_code):
        self.cursor.execute("UPDATE users SET target_lang = ? WHERE u_id = ?", (lang_code, uid))
        self.connection.commit()

    def log_activity(self, uid, action):
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.cursor.execute("UPDATE users SET total_req = total_req + 1, last_seen = ? WHERE u_id = ?", (now, uid))
        self.cursor.execute("INSERT INTO system_logs (u_id, action_type, status, created_at) VALUES (?, ?, ?, ?)", 
                            (uid, action, "SUCCESS", now))
        self.connection.commit()

    def add_word_to_dict(self, uid, orig, trans):
        now = datetime.datetime.now().strftime("%Y-%m-%d")
        self.cursor.execute("INSERT INTO dictionary (u_id, original, translated, timestamp) VALUES (?, ?, ?, ?)", 
                            (uid, orig, trans, now))
        self.connection.commit()

    def get_dict_entries(self, uid):
        self.cursor.execute("SELECT original, translated FROM dictionary WHERE u_id = ? ORDER BY id DESC LIMIT 20", (uid,))
        return self.cursor.fetchall()

    def get_global_stats(self):
        self.cursor.execute("SELECT COUNT(*) FROM users")
        total_users = self.cursor.fetchone()[0]
        self.cursor.execute("SELECT SUM(total_req) FROM users")
        total_reqs = self.cursor.fetchone()[0] or 0
        return total_users, total_reqs

    def ban_user_id(self, uid):
        self.cursor.execute("UPDATE users SET is_banned = 1 WHERE u_id = ?", (uid,))
        self.connection.commit()

    def get_all_active_ids(self):
        self.cursor.execute("SELECT u_id FROM users WHERE is_banned = 0")
        return [row[0] for row in self.cursor.fetchall()]

# تهيئة المحركات
db = GlobalDatabase()
bot = Bot(token=API_TOKEN, parse_mode=types.ParseMode.MARKDOWN)
dp = Dispatcher(bot, storage=MemoryStorage())
translator = Translator()

# --- [ أنظمة واجهة المستخدم (Keyboards) ] ---

def get_main_menu_kb():
    """لوحة المفاتيح الرئيسية"""
    markup = ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    markup.add(KeyboardButton("🌐 لغة الترجمة"), KeyboardButton("📈 إحصائياتي"))
    markup.add(KeyboardButton("📸 ترجمة صورة"), KeyboardButton("📂 ترجمة مستندات"))
    markup.add(KeyboardButton("📚 قاموسي الذهبي"), KeyboardButton("🤖 مساعد AI"))
    markup.add(KeyboardButton("⚙️ الإدارة العليا"), KeyboardButton("🆘 مساعدة"))
    return markup

def get_file_options_kb():
    """لوحة خيارات الملفات"""
    markup = InlineKeyboardMarkup(row_width=2)
    markup.add(
        InlineKeyboardButton("📄 ملف PDF", callback_data="type_pdf"),
        InlineKeyboardButton("📝 ملف Word", callback_data="type_docx"),
        InlineKeyboardButton("📑 نص TXT", callback_data="type_txt")
    )
    return markup

def get_lang_pages_kb(page=0):
    """نظام صفحات اللغات الديناميكي"""
    markup = InlineKeyboardMarkup(row_width=3)
    langs = list(LANGUAGES.items())
    # عرض 21 لغة في كل صفحة لضمان احترافية الواجهة
    start, end = page * 21, (page + 1) * 21
    for code, name in langs[start:end]:
        markup.insert(InlineKeyboardButton(text=name.capitalize(), callback_data=f"langset_{code}"))
    
    navigation = []
    if page > 0: navigation.append(InlineKeyboardButton("⬅️ السابق", callback_data=f"navpg_{page-1}"))
    navigation.append(InlineKeyboardButton("❌ إغلاق", callback_data="close_all"))
    if end < len(langs): navigation.append(InlineKeyboardButton("التالي ➡️", callback_data=f"navpg_{page+1}"))
    markup.row(*navigation)
    return markup

# --- [ أنظمة الحماية والفلترة ] ---

async def validate_subscription(user_id):
    """التحقق الصارم من الاشتراك في القناة"""
    if user_id == ADMIN_ID: return True
    try:
        member = await bot.get_chat_member(CHANNEL_ID, user_id)
        if member.status in ["member", "administrator", "creator"]:
            return True
        return False
    except:
        return False

async def send_sub_required_msg(message: types.Message):
    """رسالة التنبيه للاشتراك"""
    kb = InlineKeyboardMarkup().add(InlineKeyboardButton("📢 قناة المطور", url=CHANNEL_URL))
    kb.add(InlineKeyboardButton("✅ تم الاشتراك، فعل البوت", callback_data="verify_user_sub"))
    await message.answer(f"⚠️ **تنبيه أمني!**\n\nيجب عليك الاشتراك في القناة الرسمية للمطور لتتمكن من الوصول لخدمات الترجمة والذكاء الاصطناعي.\n\nالقناة: {CHANNEL_ID}", reply_markup=kb)

# --- [ معالجات الأحداث والمنطق البرمجي ] ---

@dp.message_handler(commands=['start'])
async def start_handler(message: types.Message):
    """بداية التفاعل مع البوت"""
    db.register_user(message.from_user.id, message.from_user.username, message.from_user.full_name)
    if not await validate_subscription(message.from_user.id):
        return await send_sub_required_msg(message)
    
    welcome_text = (
        f"🚀 **أهلاً بك يا {message.from_user.first_name} في النظام الإمبراطوري!**\n\n"
        "هذا البوت ليس مجرد مترجم، بل هو نظام متكامل يعالج النصوص، الصور، والملفات باستخدام أقوى محركات الذكاء الاصطناعي.\n\n"
        "💡 **ماذا يمكنني أن أفعل؟**\n"
        "• ترجمة فورية لأكثر من 100 لغة.\n"
        "• استخراج النصوص من الصور (OCR).\n"
        "• ترجمة ملفات PDF و Word و TXT.\n"
        "• حفظ كلماتك في قاموس خاص.\n\n"
        "استخدم القائمة بالأسفل للبدء."
    )
    await message.answer(welcome_text, reply_markup=get_main_menu_kb())

@dp.callback_query_handler(text="verify_user_sub")
async def verify_sub_callback(call: types.CallbackQuery):
    """التحقق بعد ضغط زر تم الاشتراك"""
    if await validate_subscription(call.from_user.id):
        await call.message.delete()
        await bot.send_message(call.from_user.id, "✅ تم تفعيل حسابك بنجاح! استمتع بالخدمات.", reply_markup=get_main_menu_kb())
    else:
        await call.answer("❌ عذراً، لم تشترك في القناة بعد!", show_alert=True)

# --- [ محرك الترجمة الأساسي - Core Engine ] ---

@dp.message_handler(content_types=['text'])
async def process_text_actions(message: types.Message):
    """معالجة جميع النصوص والأوامر"""
    if message.text.startswith('/'): return
    if not await validate_subscription(message.from_user.id): return await send_sub_required_msg(message)

    # نظام إدارة القوائم
    if message.text == "🌐 لغة الترجمة":
        return await message.answer("قم باختيار اللغة التي ترغب في الترجمة إليها من القائمة الذكية:", reply_markup=get_lang_pages_kb())
    
    elif message.text == "📈 إحصائياتي":
        u_data = db.get_user_data(message.from_user.id)
        stat_text = (
            f"📊 **تقرير حسابك الشخصي:**\n\n"
            f"• اللغة المختارة: `{LANGUAGES[u_data[3]].upper()}`\n"
            f"• إجمالي العمليات: `{u_data[4]}`\n"
            f"• تاريخ التسجيل: `{u_data[5]}`\n"
            f"• رتبة الحساب: `VIP`"
        )
        return await message.answer(stat_text)

    elif message.text == "📚 قاموسي الذهبي":
        entries = db.get_dict_entries(message.from_user.id)
        if not entries:
            return await message.answer("📭 قاموسك فارغ حالياً. سأقوم بحفظ الكلمات التي تترجمها هنا آلياً.")
        dict_text = "📚 **أحدث الكلمات في قاموسك:**\n\n"
        for original, trans in entries:
            dict_text += f"• `{original}` ➜ `{trans}`\n"
        return await message.answer(dict_text)

    elif message.text == "📂 ترجمة مستندات":
        return await message.answer("يرجى تحديد نوع الملف الذي تريد رفعه لترجمته:", reply_markup=get_file_options_kb())

    elif message.text == "⚙️ الإدارة العليا" and message.from_user.id == ADMIN_ID:
        u_count, l_count = db.get_global_stats()
        admin_text = (
            f"👑 **لوحة تحكم الآدمن:**\n\n"
            f"• إجمالي المشتركين: `{u_count}`\n"
            f"• إجمالي العمليات المنفذة: `{l_count}`\n"
            f"• حالة الخادم: `مستقر (Online)`\n\n"
            f"استخدم /broadcast لإرسال رسالة للكل."
        )
        return await message.answer(admin_text)

    # تنفيذ عملية الترجمة الفعلية
    user_settings = db.get_user_data(message.from_user.id)
    target_language = user_settings[3]
    
    wait_msg = await message.reply("📡 **جاري المعالجة...**")
    
    try:
        # استخدام معالجة غير متزامنة لمنع تجمد البوت
        loop = asyncio.get_event_loop()
        translation_result = await loop.run_in_executor(None, lambda: translator.translate(message.text, dest=target_language))
        
        # تسجيل العمليات في القاعدة
        db.log_activity(message.from_user.id, f"TRANSLATE_{translation_result.src}_TO_{target_language}")
        db.add_word_to_dict(message.from_user.id, message.text[:15], translation_result.text[:15])
        
        response_text = (
            f"✅ **تمت الترجمة بنجاح!**\n\n"
            f"🔹 **من:** `{LANGUAGES[translation_result.src].title()}`\n"
            f"🔸 **إلى:** `{LANGUAGES[target_language].title()}`\n\n"
            f"📝 **النص:**\n`{translation_result.text}`"
        )
        await wait_msg.edit_text(response_text)
        
    except Exception as error:
        logger.error(f"Execution Error: {error}")
        await wait_msg.edit_text("❌ عذراً، حدث خطأ فني أثناء الترجمة. يرجى المحاولة لاحقاً.")

# --- [ محرك الوسائط والملفات - Media Engine ] ---

@dp.message_handler(content_types=['photo'])
async def handle_image_translation(message: types.Message):
    """استخراج النص من الصور وترجمته"""
    if not await validate_subscription(message.from_user.id): return
    
    status_msg = await message.answer("🔍 **جاري فحص الصورة واستخراج النصوص (OCR)...**")
    
    try:
        # تحميل الصورة في الذاكرة
        image_stream = io.BytesIO()
        await message.photo[-1].download(destination=image_stream)
        image_stream.seek(0)
        
        # معالجة الصورة باستخدام Tesseract
        opened_img = Image.open(image_stream)
        raw_text = pytesseract.image_to_string(opened_img)
        
        if not raw_text.strip():
            return await status_msg.edit_text("⚠️ لم يتم العثور على أي نص قابل للقراءة في هذه الصورة.")
            
        # ترجمة النص المستخرج
        user_lang = db.get_user_data(message.from_user.id)[3]
        translated_ocr = translator.translate(raw_text, dest=user_lang)
        
        result_msg = (
            f"🖼 **نتائج استخراج النص:**\n\n"
            f"📝 **النص الأصلي:**\n`{raw_text[:500]}...`\n\n"
            f"✅ **الترجمة:**\n`{translated_ocr.text}`"
        )
        await status_msg.edit_text(result_msg)
        db.log_activity(message.from_user.id, "OCR_TRANSLATION")
        
    except Exception as ocr_err:
        logger.error(f"OCR Error: {ocr_err}")
        await status_msg.edit_text("❌ ميزة ترجمة الصور تتطلب تهيئة محرك Tesseract على السيرفر.")

@dp.message_handler(content_types=['document'])
async def handle_document_processing(message: types.Message):
    """ترجمة محتوى الملفات المرفوعة"""
    if not await validate_subscription(message.from_user.id): return
    
    file_name = message.document.file_name.lower()
    processing_msg = await message.answer(f"📄 **جاري تحليل الملف: {file_name}**")
    
    try:
        file_obj = await bot.get_file(message.document.file_id)
        downloaded = await bot.download_file(file_obj.file_path)
        
        user_lang = db.get_user_data(message.from_user.id)[3]
        content_text = ""

        if file_name.endswith('.txt'):
            content_text = downloaded.read().decode('utf-8')
        elif file_name.endswith('.docx'):
            word_doc = docx.Document(downloaded)
            content_text = "\n".join([p.text for p in word_doc.paragraphs])
        else:
            return await processing_msg.edit_text("⚠️ التنسيق غير مدعوم حالياً. يرجى إرسال ملفات TXT أو Docx فقط.")
            
        # الترجمة (بحد أقصى 4000 حرف للملف لضمان الاستقرار)
        translated_file = translator.translate(content_text[:4000], dest=user_lang)
        
        final_file_text = f"📑 **ترجمة محتوى المستند:**\n\n{translated_file.text}"
        await processing_msg.edit_text(final_file_text)
        db.log_activity(message.from_user.id, "FILE_TRANSLATION")
        
    except Exception as file_err:
        logger.error(f"File Error: {file_err}")
        await processing_msg.edit_text("❌ فشل في معالجة الملف. تأكد من أن الملف نصي سليم.")

# --- [ لوحة التحكم الإدارية - Admin Features ] ---

@dp.message_handler(commands=['broadcast'], user_id=ADMIN_ID)
async def admin_broadcast_init(message: types.Message):
    """بدء عملية الإذاعة"""
    await message.answer("🗣 **أهلاً أيها المدير.**\n\nقم بإرسال الرسالة (نص، صورة، فيديو) التي تريد تعميمها على جميع المشتركين الآن:")
    await BotStates.BROADCAST_PROCESS.set()

@dp.message_handler(state=BotStates.BROADCAST_PROCESS, user_id=ADMIN_ID, content_types=ContentType.ANY)
async def admin_broadcast_execute(message: types.Message, state: FSMContext):
    """تنفيذ الإذاعة لآلاف المستخدمين"""
    all_users = db.get_all_active_ids()
    success_count, fail_count = 0, 0
    
    progress_msg = await message.answer(f"⏳ جاري الإرسال إلى `{len(all_users)}` مشترك...")
    
    for user_id in all_users:
        try:
            await bot.copy_message(user_id, message.chat.id, message.message_id)
            success_count += 1
            await asyncio.sleep(0.05) # حماية من حظر التليجرام (Flood)
        except:
            fail_count += 1
            
    await progress_msg.edit_text(
        f"✅ **اكتملت عملية الإذاعة!**\n\n"
        f"• نجاح: `{success_count}`\n"
        f"• فشل: `{fail_count}`\n"
        f"• الإجمالي: `{len(all_users)}`"
    )
    await state.finish()

# --- [ نظام الـ Callbacks والتحكم في الواجهات ] ---

@dp.callback_query_handler(lambda c: c.data.startswith('langset_'))
async def callback_language_setting(call: types.CallbackQuery):
    """تغيير لغة المستخدم"""
    new_lang = call.data.split('_')[1]
    db.update_language(call.from_user.id, new_lang)
    await call.answer(f"🎯 تم الضبط: {LANGUAGES[new_lang].title()}", show_alert=False)
    await call.message.edit_text(f"✅ **تم تحديث تفضيلاتك!**\n\nاللغة الحالية للترجمة هي: **{LANGUAGES[new_lang].title()}**\nيمكنك الآن البدء بإرسال النصوص.")

@dp.callback_query_handler(lambda c: c.data.startswith('navpg_'))
async def callback_pagination(call: types.CallbackQuery):
    """التنقل بين صفحات اللغات"""
    target_page = int(call.data.split('_')[1])
    await call.message.edit_reply_markup(reply_markup=get_lang_pages_kb(target_page))

@dp.callback_query_handler(text="close_all")
async def callback_close(call: types.CallbackQuery):
    """إغلاق القوائم العائمة"""
    await call.message.delete()

# --- [ نظام الاستمرارية - Zero Downtime Engine ] ---

async def on_startup_notify(dispatcher):
    """تنبيه عند إقلاع النظام"""
    logger.info("The Empire Translation System is now ONLINE.")
    try:
        await bot.send_message(ADMIN_ID, "🛡 **تنبيه الإقلاع:**\n\nنظام الترجمة الإمبراطوري يعمل الآن بنجاح على السيرفر (Production Mode).")
    except:
        pass

if __name__ == '__main__':
    # حلقة التشغيل الفولاذية لضمان عمل البوت للأبد
    while True:
        try:
            print(">>> System Booting Up (Version 6.0)...")
            executor.start_polling(dp, skip_updates=True, on_startup=on_startup_notify)
        except exceptions.NetworkError:
            print("Network error detected. Retrying in 10 seconds...")
            time.sleep(10)
        except Exception as global_error:
            logger.critical(f"Global Crash Detected: {global_error}")
            time.sleep(10) # انتظار لضمان عدم تكرار الخطأ بسرعة
# ... (ابقِ كل الكود السابق كما هو دون تغيير في الأعلى) ...

# --- [ الإضافة الجديدة لضمان تشغيل 24 ساعة ] ---
from aiohttp import web
import threading

async def keep_alive_handler(request):
    """هذا المسار سيقوم بالرد على موقع Cron-job لإبقاء السيرفر مستيقظاً"""
    return web.Response(text="The Empire System is Awake and Running!")

def start_web_server():
    """تشغيل سيرفر ويب مصغر بجانب البوت"""
    app = web.Application()
    app.router.add_get("/", keep_alive_handler)
    # بورت 8080 هو البورت القياسي لموقع Render
    web.run_app(app, port=8080)

# تشغيل سيرفر الويب في خيط منفصل (Background Thread)
# لكي لا يتداخل مع عمل البوت الأساسي
threading.Thread(target=start_web_server, daemon=True).start()

# --- [ نهاية الإضافة ] ---

if __name__ == '__main__':
    # حلقة التشغيل الفولاذية لضمان عمل البوت للأبد
    while True:
        try:
            print(">>> System Booting Up (Version 6.0)...")
            # تنبيه: skip_updates=True تضمن أن البوت لا يعالج رسائل قديمة عند إعادة التشغيل
            executor.start_polling(dp, skip_updates=True, on_startup=on_startup_notify)
        except exceptions.NetworkError:
            print("Network error detected. Retrying in 10 seconds...")
            time.sleep(10)
        except Exception as global_error:
            logger.critical(f"Global Crash Detected: {global_error}")
            time.sleep(10) 
