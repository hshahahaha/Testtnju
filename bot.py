#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بوت تلجرام للبحث في ملفات البطاقات
يقوم بتخزين الملفات والبحث فيها بناءً على BIN محدد
مع تخزين دائم للبيانات داخل البوت
"""

import os
import json
import logging
import asyncio
import sqlite3
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# إعداد التسجيل
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# التوكن والـ ID المسموح
BOT_TOKEN = os.environ.get("BOT_TOKEN", "1698596286:AAF6FQCBFoxcwwzSOV3G1DZJBIPrS1JBM6I")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "1427023555"))

# مجلد تخزين الملفات
STORAGE_DIR = os.environ.get("STORAGE_DIR", "./storage")
DB_FILE = os.path.join(STORAGE_DIR, "cards_database.db")

# التأكد من وجود مجلد التخزين
os.makedirs(STORAGE_DIR, exist_ok=True)

# متغير لتخزين حالة انتظار الملف للتقسيم
user_split_state = {}


def init_database():
    """تهيئة قاعدة البيانات"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    # جدول الملفات
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            original_name TEXT NOT NULL,
            total_lines INTEGER DEFAULT 0,
            valid_cards INTEGER DEFAULT 0,
            added_date TEXT NOT NULL
        )
    ''')
    
    # جدول البطاقات
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id INTEGER NOT NULL,
            card_data TEXT NOT NULL,
            card_number TEXT NOT NULL,
            FOREIGN KEY (file_id) REFERENCES files (id) ON DELETE CASCADE
        )
    ''')
    
    # إنشاء فهرس للبحث السريع
    cursor.execute('''
        CREATE INDEX IF NOT EXISTS idx_card_number ON cards (card_number)
    ''')
    
    conn.commit()
    conn.close()
    logger.info("Database initialized successfully")


def is_admin(user_id: int) -> bool:
    """التحقق من أن المستخدم هو المسؤول"""
    return user_id == ADMIN_ID


def get_all_files():
    """الحصول على جميع الملفات المخزنة"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('SELECT id, original_name, total_lines, valid_cards, added_date FROM files ORDER BY id')
    files = cursor.fetchall()
    conn.close()
    return files


def add_file_to_db(original_name, total_lines, valid_cards, cards_data):
    """إضافة ملف جديد وبطاقاته إلى قاعدة البيانات"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    added_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    # إضافة الملف
    cursor.execute('''
        INSERT INTO files (original_name, total_lines, valid_cards, added_date)
        VALUES (?, ?, ?, ?)
    ''', (original_name, total_lines, valid_cards, added_date))
    
    file_id = cursor.lastrowid
    
    # إضافة البطاقات
    if cards_data:
        cursor.executemany('''
            INSERT INTO cards (file_id, card_data, card_number)
            VALUES (?, ?, ?)
        ''', [(file_id, card[0], card[1]) for card in cards_data])
    
    conn.commit()
    conn.close()
    
    return file_id


def delete_file_from_db(file_id):
    """حذف ملف وبطاقاته من قاعدة البيانات"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    # الحصول على اسم الملف أولاً
    cursor.execute('SELECT original_name FROM files WHERE id = ?', (file_id,))
    result = cursor.fetchone()
    
    if result:
        # حذف البطاقات المرتبطة
        cursor.execute('DELETE FROM cards WHERE file_id = ?', (file_id,))
        # حذف الملف
        cursor.execute('DELETE FROM files WHERE id = ?', (file_id,))
        conn.commit()
        conn.close()
        return result[0]
    
    conn.close()
    return None


def search_cards_in_db(bin_number):
    """البحث عن بطاقات تبدأ برقم معين"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    # البحث باستخدام LIKE للبطاقات التي تبدأ بالرقم المحدد
    cursor.execute('''
        SELECT DISTINCT card_data FROM cards 
        WHERE card_number LIKE ?
        ORDER BY card_number
    ''', (bin_number + '%',))
    
    results = cursor.fetchall()
    conn.close()
    
    return [r[0] for r in results]


def get_stats():
    """الحصول على إحصائيات قاعدة البيانات"""
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    
    cursor.execute('SELECT COUNT(*) FROM files')
    total_files = cursor.fetchone()[0]
    
    cursor.execute('SELECT COUNT(*) FROM cards')
    total_cards = cursor.fetchone()[0]
    
    cursor.execute('SELECT SUM(total_lines) FROM files')
    result = cursor.fetchone()[0]
    total_lines = result if result else 0
    
    conn.close()
    
    return total_files, total_cards, total_lines


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """أمر البداية"""
    user_id = update.effective_user.id
    
    if not is_admin(user_id):
        await update.message.reply_text("⛔ عذراً، هذا البوت خاص ولا يمكنك استخدامه.")
        return
    
    welcome_message = """
🤖 **مرحباً بك في بوت البحث عن البطاقات**

📋 **الأوامر المتاحة:**

📁 **إدارة الملفات:**
• أرسل ملف txt لتخزينه
• /files - عرض الملفات المخزنة
• /delete - حذف ملف محدد

🔍 **البحث:**
• /s [BIN] - البحث السريع عن بطاقات تبدأ برقم معين
  مثال: `/s 463225`

✂️ **تقسيم الملفات:**
• /x [العدد] - تقسيم ملف إلى ملفات أصغر
  مثال: `/x 1000` ثم أرسل الملف

📊 **الإحصائيات:**
• /stats - عرض إحصائيات البوت

💡 **ملاحظة:** البوت يأخذ وقته في البحث لضمان دقة النتائج.
"""
    await update.message.reply_text(welcome_message, parse_mode='Markdown')


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة الملفات المرسلة"""
    user_id = update.effective_user.id
    
    if not is_admin(user_id):
        await update.message.reply_text("⛔ عذراً، هذا البوت خاص.")
        return
    
    document = update.message.document
    
    # التحقق من أن الملف txt
    if not document.file_name.endswith('.txt'):
        await update.message.reply_text("⚠️ يرجى إرسال ملف بصيغة .txt فقط")
        return
    
    # التحقق من وجود حالة تقسيم
    if user_id in user_split_state:
        split_count = user_split_state[user_id]
        del user_split_state[user_id]
        await split_file(update, context, document, split_count)
        return
    
    # معالجة عادية - تخزين الملف
    progress_msg = await update.message.reply_text("📥 جاري تحميل وتخزين الملف...\n⏳ يرجى الانتظار...")
    
    try:
        # تحميل الملف
        file = await context.bot.get_file(document.file_id)
        
        # تحميل محتوى الملف
        file_bytes = await file.download_as_bytearray()
        content = file_bytes.decode('utf-8', errors='ignore')
        lines = content.split('\n')
        
        # معالجة البطاقات
        cards_data = []
        processed = 0
        
        for line in lines:
            line = line.strip()
            processed += 1
            
            # تجاهل الأسطر الفارغة والعناوين
            if not line or line.startswith('-') or line.startswith('#') or '|' not in line:
                continue
            
            # استخراج رقم البطاقة
            parts = line.split('|')
            if len(parts) >= 1:
                card_number = parts[0].strip()
                
                # التحقق من أن رقم البطاقة صالح
                if card_number.isdigit() and len(card_number) >= 13:
                    cards_data.append((line, card_number))
            
            # تحديث التقدم كل 10000 سطر
            if processed % 10000 == 0:
                try:
                    await progress_msg.edit_text(
                        f"📥 جاري معالجة الملف...\n"
                        f"📊 تم معالجة: {processed:,} سطر\n"
                        f"💳 بطاقات صالحة: {len(cards_data):,}"
                    )
                except:
                    pass
        
        # حفظ في قاعدة البيانات
        await progress_msg.edit_text("💾 جاري حفظ البيانات في قاعدة البيانات...")
        
        file_id = add_file_to_db(
            document.file_name,
            len(lines),
            len(cards_data),
            cards_data
        )
        
        await progress_msg.edit_text(
            f"✅ **تم تخزين الملف بنجاح!**\n\n"
            f"📄 اسم الملف: `{document.file_name}`\n"
            f"📊 إجمالي الأسطر: {len(lines):,}\n"
            f"💳 البطاقات الصالحة: {len(cards_data):,}\n"
            f"🆔 رقم الملف: {file_id}",
            parse_mode='Markdown'
        )
        
    except Exception as e:
        logger.error(f"Error saving file: {e}")
        await progress_msg.edit_text(f"❌ حدث خطأ أثناء حفظ الملف: {str(e)}")


async def split_file(update: Update, context: ContextTypes.DEFAULT_TYPE, document, split_count):
    """تقسيم ملف إلى ملفات أصغر"""
    progress_msg = await update.message.reply_text(
        f"✂️ جاري تقسيم الملف إلى أجزاء ({split_count} بطاقة لكل ملف)...\n⏳ يرجى الانتظار..."
    )
    
    try:
        # تحميل الملف
        file = await context.bot.get_file(document.file_id)
        file_bytes = await file.download_as_bytearray()
        content = file_bytes.decode('utf-8', errors='ignore')
        lines = content.split('\n')
        
        # استخراج البطاقات الصالحة فقط
        valid_cards = []
        for line in lines:
            line = line.strip()
            if not line or line.startswith('-') or line.startswith('#') or '|' not in line:
                continue
            parts = line.split('|')
            if len(parts) >= 1:
                card_number = parts[0].strip()
                if card_number.isdigit() and len(card_number) >= 13:
                    valid_cards.append(line)
        
        if not valid_cards:
            await progress_msg.edit_text("❌ لم يتم العثور على بطاقات صالحة في الملف.")
            return
        
        # تقسيم البطاقات
        total_files = (len(valid_cards) + split_count - 1) // split_count
        
        await progress_msg.edit_text(
            f"✂️ جاري تقسيم {len(valid_cards):,} بطاقة إلى {total_files} ملف...\n⏳ يرجى الانتظار..."
        )
        
        base_name = document.file_name.replace('.txt', '')
        
        for i in range(0, len(valid_cards), split_count):
            chunk = valid_cards[i:i + split_count]
            file_num = (i // split_count) + 1
            
            # إنشاء ملف مؤقت
            result_filename = f"{base_name}_part{file_num}.txt"
            result_path = os.path.join(STORAGE_DIR, result_filename)
            
            # كتابة البطاقات فقط بدون أي ترويسة
            with open(result_path, 'w', encoding='utf-8') as f:
                for card in chunk:
                    f.write(card + "\n")
            
            # إرسال الملف
            await update.message.reply_document(
                document=open(result_path, 'rb'),
                filename=result_filename,
                caption=f"📄 الجزء {file_num}/{total_files} | {len(chunk):,} بطاقة"
            )
            
            # حذف الملف المؤقت
            try:
                os.remove(result_path)
            except:
                pass
            
            # تأخير صغير لتجنب حدود تلجرام
            await asyncio.sleep(0.5)
        
        await progress_msg.edit_text(
            f"✅ **تم تقسيم الملف بنجاح!**\n\n"
            f"💳 إجمالي البطاقات: {len(valid_cards):,}\n"
            f"📁 عدد الملفات: {total_files}\n"
            f"📊 بطاقات لكل ملف: {split_count:,}"
        )
        
    except Exception as e:
        logger.error(f"Error splitting file: {e}")
        await progress_msg.edit_text(f"❌ حدث خطأ أثناء تقسيم الملف: {str(e)}")


async def split_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """أمر تقسيم الملفات"""
    user_id = update.effective_user.id
    
    if not is_admin(user_id):
        await update.message.reply_text("⛔ عذراً، هذا البوت خاص.")
        return
    
    # التحقق من وجود العدد
    if not context.args:
        await update.message.reply_text(
            "⚠️ **يرجى تحديد عدد البطاقات لكل ملف**\n\n"
            "مثال: `/x 1000` - لتقسيم كل 1000 بطاقة في ملف\n"
            "مثال: `/x 500` - لتقسيم كل 500 بطاقة في ملف",
            parse_mode='Markdown'
        )
        return
    
    try:
        split_count = int(context.args[0])
        if split_count < 1:
            raise ValueError()
    except:
        await update.message.reply_text("⚠️ يرجى إدخال رقم صحيح أكبر من 0")
        return
    
    # حفظ حالة الانتظار
    user_split_state[user_id] = split_count
    
    await update.message.reply_text(
        f"✂️ **جاهز لتقسيم الملف**\n\n"
        f"📊 عدد البطاقات لكل ملف: {split_count:,}\n\n"
        f"📤 الآن أرسل ملف txt الذي تريد تقسيمه...",
        parse_mode='Markdown'
    )


async def list_files(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض قائمة الملفات المخزنة"""
    user_id = update.effective_user.id
    
    if not is_admin(user_id):
        await update.message.reply_text("⛔ عذراً، هذا البوت خاص.")
        return
    
    files = get_all_files()
    
    if not files:
        await update.message.reply_text("📭 لا توجد ملفات مخزنة حالياً.\n\nأرسل ملف txt لتخزينه.")
        return
    
    message = "📁 **الملفات المخزنة في قاعدة البيانات:**\n\n"
    total_cards = 0
    
    for file_info in files:
        file_id, original_name, total_lines, valid_cards, added_date = file_info
        total_cards += valid_cards
        message += (
            f"🆔 **{file_id}** - `{original_name}`\n"
            f"   💳 البطاقات: {valid_cards:,}\n"
            f"   📅 التاريخ: {added_date}\n\n"
        )
    
    message += f"━━━━━━━━━━━━━━━\n"
    message += f"📊 **الإجمالي:** {len(files)} ملف | {total_cards:,} بطاقة"
    
    await update.message.reply_text(message, parse_mode='Markdown')


async def delete_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """حذف ملف محدد"""
    user_id = update.effective_user.id
    
    if not is_admin(user_id):
        await update.message.reply_text("⛔ عذراً، هذا البوت خاص.")
        return
    
    files = get_all_files()
    
    if not files:
        await update.message.reply_text("📭 لا توجد ملفات لحذفها.")
        return
    
    # إنشاء أزرار للملفات
    keyboard = []
    for file_info in files:
        file_id, original_name, _, _, _ = file_info
        keyboard.append([
            InlineKeyboardButton(
                f"🗑 {original_name}",
                callback_data=f"delete_{file_id}"
            )
        ])
    keyboard.append([InlineKeyboardButton("❌ إلغاء", callback_data="cancel_delete")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(
        "🗑 **اختر الملف الذي تريد حذفه:**",
        reply_markup=reply_markup,
        parse_mode='Markdown'
    )


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """معالجة الأزرار"""
    query = update.callback_query
    user_id = query.from_user.id
    
    if not is_admin(user_id):
        await query.answer("⛔ غير مصرح لك", show_alert=True)
        return
    
    await query.answer()
    
    if query.data == "cancel_delete":
        await query.edit_message_text("✅ تم إلغاء عملية الحذف.")
        return
    
    if query.data.startswith("delete_"):
        file_id = int(query.data.replace("delete_", ""))
        
        deleted_name = delete_file_from_db(file_id)
        
        if deleted_name:
            await query.edit_message_text(
                f"✅ تم حذف الملف: `{deleted_name}`\n"
                f"🗑 تم حذف جميع البطاقات المرتبطة به من قاعدة البيانات.",
                parse_mode='Markdown'
            )
        else:
            await query.edit_message_text("❌ لم يتم العثور على الملف.")


async def search_cards(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """البحث عن بطاقات تبدأ برقم معين"""
    user_id = update.effective_user.id
    
    if not is_admin(user_id):
        await update.message.reply_text("⛔ عذراً، هذا البوت خاص.")
        return
    
    # التحقق من وجود رقم البحث
    if not context.args:
        await update.message.reply_text(
            "⚠️ **يرجى تحديد رقم BIN للبحث**\n\n"
            "مثال: `/s 463225`\n"
            "أو: `/s 4632`",
            parse_mode='Markdown'
        )
        return
    
    bin_number = context.args[0].strip()
    
    # التحقق من صحة الرقم
    if not bin_number.isdigit():
        await update.message.reply_text("⚠️ يرجى إدخال أرقام فقط.")
        return
    
    if len(bin_number) < 1 or len(bin_number) > 16:
        await update.message.reply_text("⚠️ يرجى إدخال رقم BIN صحيح (1-16 رقم).")
        return
    
    total_files, total_cards, _ = get_stats()
    
    if total_files == 0:
        await update.message.reply_text("📭 لا توجد ملفات مخزنة للبحث فيها.\n\nأرسل ملف txt أولاً.")
        return
    
    # إرسال رسالة البحث
    search_msg = await update.message.reply_text(
        f"🔍 **جاري البحث عن البطاقات التي تبدأ بـ:** `{bin_number}`\n\n"
        f"📊 البحث في {total_cards:,} بطاقة...\n"
        f"⏳ يرجى الانتظار... البوت يبحث بدقة...",
        parse_mode='Markdown'
    )
    
    # البحث في قاعدة البيانات
    found_cards = search_cards_in_db(bin_number)
    
    # تحديث رسالة البحث
    await search_msg.edit_text(
        f"✅ **اكتمل البحث!**\n\n"
        f"🔍 BIN المطلوب: `{bin_number}`\n"
        f"📊 إجمالي البطاقات المفحوصة: {total_cards:,}\n"
        f"💳 البطاقات المطابقة: {len(found_cards):,}",
        parse_mode='Markdown'
    )
    
    if not found_cards:
        await update.message.reply_text(
            f"😔 لم يتم العثور على بطاقات تبدأ بـ `{bin_number}`",
            parse_mode='Markdown'
        )
        return
    
    # إنشاء ملف النتائج
    result_filename = f"{bin_number}.txt"
    result_path = os.path.join(STORAGE_DIR, result_filename)
    
    # كتابة البطاقات فقط بدون أي ترويسة
    with open(result_path, 'w', encoding='utf-8') as f:
        for card in found_cards:
            f.write(card + "\n")
    
    # إرسال الملف
    await update.message.reply_document(
        document=open(result_path, 'rb'),
        filename=result_filename,
        caption=f"💳 {len(found_cards):,} بطاقة"
    )
    
    # حذف ملف النتائج المؤقت
    try:
        os.remove(result_path)
    except:
        pass


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """عرض إحصائيات البوت"""
    user_id = update.effective_user.id
    
    if not is_admin(user_id):
        await update.message.reply_text("⛔ عذراً، هذا البوت خاص.")
        return
    
    total_files, total_cards, total_lines = get_stats()
    
    # حساب حجم قاعدة البيانات
    db_size = 0
    if os.path.exists(DB_FILE):
        db_size = os.path.getsize(DB_FILE)
    
    size_str = f"{db_size / 1024 / 1024:.2f} MB" if db_size > 1024*1024 else f"{db_size / 1024:.2f} KB"
    
    await update.message.reply_text(
        f"📊 **إحصائيات البوت**\n\n"
        f"📁 عدد الملفات: {total_files}\n"
        f"💳 إجمالي البطاقات: {total_cards:,}\n"
        f"📝 إجمالي الأسطر: {total_lines:,}\n"
        f"💾 حجم قاعدة البيانات: {size_str}\n\n"
        f"🤖 حالة البوت: ✅ يعمل",
        parse_mode='Markdown'
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """أمر المساعدة"""
    user_id = update.effective_user.id
    
    if not is_admin(user_id):
        await update.message.reply_text("⛔ عذراً، هذا البوت خاص.")
        return
    
    help_text = """
📖 **دليل استخدام البوت**

**1️⃣ إضافة ملفات:**
• أرسل أي ملف txt يحتوي على بطاقات
• التنسيق المدعوم: `رقم_البطاقة|الشهر|السنة|CVV`

**2️⃣ البحث:**
• `/s [BIN]` - البحث عن بطاقات تبدأ برقم معين
• مثال: `/s 463225`

**3️⃣ تقسيم الملفات:**
• `/x [العدد]` - تقسيم ملف إلى أجزاء
• مثال: `/x 1000` ثم أرسل الملف

**4️⃣ إدارة الملفات:**
• `/files` - عرض جميع الملفات المخزنة
• `/delete` - حذف ملف محدد

**5️⃣ الإحصائيات:**
• `/stats` - عرض إحصائيات البوت
"""
    await update.message.reply_text(help_text, parse_mode='Markdown')


def main():
    """تشغيل البوت"""
    # تهيئة قاعدة البيانات
    init_database()
    
    # إنشاء التطبيق
    application = Application.builder().token(BOT_TOKEN).build()
    
    # إضافة المعالجات
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("files", list_files))
    application.add_handler(CommandHandler("delete", delete_file))
    application.add_handler(CommandHandler("search", search_cards))
    application.add_handler(CommandHandler("s", search_cards))
    application.add_handler(CommandHandler("x", split_command))
    application.add_handler(CommandHandler("stats", stats))
    
    # معالج الملفات
    application.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    
    # معالج الأزرار
    application.add_handler(CallbackQueryHandler(handle_callback))
    
    # تشغيل البوت
    logger.info("Bot is starting...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
