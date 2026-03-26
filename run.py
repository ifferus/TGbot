import asyncio
import os
from datetime import datetime, timedelta
import re

import aiosqlite
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton, Contact
from aiogram.filters import Command
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ================= CONFIG =================
load_dotenv()

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID"))

bot = Bot(token=TOKEN)
dp = Dispatcher()

DB = "salon.db"

# ================= DATABASE =================
async def init_db():
    async with aiosqlite.connect(DB) as db:
        # Создаём таблицу, если её нет
        await db.execute("""
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            service TEXT,
            datetime TEXT,
            user_id INTEGER,
            phone TEXT,
            status TEXT DEFAULT 'active'
        )
        """)
        await db.commit()
        
        # Проверяем и добавляем колонку phone, если её нет
        cursor = await db.execute("PRAGMA table_info(appointments)")
        columns = await cursor.fetchall()
        column_names = [col[1] for col in columns]
        
        if 'phone' not in column_names:
            await db.execute("ALTER TABLE appointments ADD COLUMN phone TEXT")
            await db.commit()
        
        if 'status' not in column_names:
            await db.execute("ALTER TABLE appointments ADD COLUMN status TEXT DEFAULT 'active'")
            await db.commit()

# ================= FSM =================
class Booking(StatesGroup):
    service = State()
    date = State()
    time = State()
    phone = State()

class AdminEdit(StatesGroup):
    select_record = State()
    edit_field = State()
    new_value = State()

# ================= REPLY KEYBOARD =================
def reply_kb(is_admin=False):
    buttons = [
        [KeyboardButton(text="📅 Записаться"), KeyboardButton(text="📋 Мои записи")],
        [KeyboardButton(text="📞 Контакты"), KeyboardButton(text="ℹ️ О салоне")],
        [KeyboardButton(text="❌ Отменить запись")]
    ]
    
    if is_admin:
        buttons.insert(1, [KeyboardButton(text="👑 Админ-панель")])
    
    return ReplyKeyboardMarkup(
        keyboard=buttons,
        resize_keyboard=True,
        input_field_placeholder="Выберите действие..."
    )

def admin_kb():
    buttons = [
        [KeyboardButton(text="📊 Все записи"), KeyboardButton(text="✏️ Редактировать")],
        [KeyboardButton(text="📈 Статистика"), KeyboardButton(text="📢 Рассылка")],
        [KeyboardButton(text="⬅️ Главное меню")]
    ]
    return ReplyKeyboardMarkup(
        keyboard=buttons,
        resize_keyboard=True
    )

# ================= INLINE KEYBOARDS =================
def services_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="💅 Маникюр", callback_data="srv_Маникюр")
    kb.button(text="💇 Стрижка", callback_data="srv_Стрижка")
    kb.button(text="🎨 Окрашивание", callback_data="srv_Окрашивание")
    kb.button(text="💆 Массаж", callback_data="srv_Массаж")
    kb.button(text="🧖 СПА-процедуры", callback_data="srv_СПА")
    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(2)
    return kb.as_markup()

def dates_kb():
    kb = InlineKeyboardBuilder()
    today = datetime.now()
    
    for i in range(7):
        day = today + timedelta(days=i)
        # запрет на прошедшие даты (сегодняшний день разрешён)
        if day.date() >= today.date():
            kb.button(
                text=day.strftime("%d.%m (%a)"),
                callback_data=f"date_{day.strftime('%Y-%m-%d')}"
            )
    
    kb.button(text="⬅️ Назад", callback_data="back_services")
    kb.adjust(3)
    return kb.as_markup()

def time_kb():
    kb = InlineKeyboardBuilder()
    now = datetime.now()
    current_hour = now.hour
    current_minute = now.minute
    
    times = ["10:00", "11:00", "12:00", "13:00", "14:00", "15:00", 
             "16:00", "17:00", "18:00", "19:00"]
    
    # фильтруем только будущее время, если дата сегодня
    # дата будет известна позже, поэтому пока добавляем все, а проверку сделаем при выборе
    for t in times:
        kb.button(text=t, callback_data=f"time_{t}")
    
    kb.button(text="⬅️ Назад", callback_data="back_dates")
    kb.adjust(3)
    return kb.as_markup()

def phone_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="📱 Отправить контакт", callback_data="send_contact")
    kb.button(text="✏️ Ввести вручную", callback_data="enter_manual")
    kb.button(text="⬅️ Назад", callback_data="back_time")
    kb.adjust(1)
    return kb.as_markup()

def admin_actions_kb(record_id: int):
    kb = InlineKeyboardBuilder()
    kb.button(text="✏️ Редактировать", callback_data=f"admin_edit_{record_id}")
    kb.button(text="🗑 Удалить", callback_data=f"admin_delete_{record_id}")
    kb.button(text="✅ Завершить", callback_data=f"admin_complete_{record_id}")
    kb.button(text="⬅️ Назад", callback_data="admin_back")
    kb.adjust(2)
    return kb.as_markup()

def admin_edit_kb(record_id: int):
    kb = InlineKeyboardBuilder()
    kb.button(text="👤 Имя", callback_data=f"edit_name_{record_id}")
    kb.button(text="💅 Услуга", callback_data=f"edit_service_{record_id}")
    kb.button(text="📅 Дата/время", callback_data=f"edit_datetime_{record_id}")
    kb.button(text="📞 Телефон", callback_data=f"edit_phone_{record_id}")
    kb.button(text="⬅️ Назад", callback_data=f"admin_detail_{record_id}")
    kb.adjust(2)
    return kb.as_markup()

def confirm_kb(action: str, record_id: int):
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Да", callback_data=f"confirm_{action}_{record_id}")
    kb.button(text="❌ Нет", callback_data=f"cancel_{action}_{record_id}")
    return kb.as_markup()

# ================= HELPERS =================
def format_dt(dt_str):
    return datetime.fromisoformat(dt_str).strftime("%d.%m.%Y %H:%M")

def format_record(record):
    return f"""
📋 Запись #{record[0]}
👤 Клиент: {record[1]}
📞 Телефон: {record[5] if record[5] else 'Не указан'}
💅 Услуга: {record[2]}
⏰ Время: {format_dt(record[3])}
🆔 ID пользователя: {record[4]}
📊 Статус: {record[6]}
"""

async def return_to_main(message: Message, is_admin: bool = False):
    await message.answer(
        "🏠 Главное меню",
        reply_markup=reply_kb(is_admin)
    )

async def is_time_available(dt_str: str, exclude_record_id: int = None) -> bool:
    """Проверяет, свободно ли время. Если exclude_record_id указан, игнорирует эту запись (для редактирования)."""
    async with aiosqlite.connect(DB) as db:
        query = "SELECT id FROM appointments WHERE datetime = ? AND status = 'active'"
        params = [dt_str]
        if exclude_record_id:
            query += " AND id != ?"
            params.append(exclude_record_id)
        existing = await (await db.execute(query, params)).fetchone()
    return existing is None

# ================= COMMANDS =================
@dp.message(Command("start"))
async def start(message: Message):
    name = message.from_user.first_name
    is_admin = message.from_user.id == ADMIN_ID
    await message.answer(
        f"👋 Привет, {name}! Добро пожаловать в салон красоты 💅\n"
        f"Выберите действие:",
        reply_markup=reply_kb(is_admin)
    )

@dp.message(Command("menu"))
async def menu_cmd(message: Message):
    is_admin = message.from_user.id == ADMIN_ID
    await return_to_main(message, is_admin)

@dp.message(Command("help"))
async def help_cmd(message: Message):
    help_text = """
📚 *Доступные команды:*
/start - Запустить бота
/menu - Главное меню
/help - Помощь
/cancel - Отменить текущее действие

📱 *Основные функции:*
• 📅 Записаться - выбрать услугу и время
• 📋 Мои записи - просмотреть свои записи
• ❌ Отменить запись - удалить запись
• 📞 Контакты - контактная информация
• ℹ️ О салоне - информация о салоне
"""
    await message.answer(help_text, parse_mode="Markdown")

@dp.message(Command("cancel"))
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    is_admin = message.from_user.id == ADMIN_ID
    await message.answer("❌ Действие отменено.", reply_markup=reply_kb(is_admin))

# ================= TEXT BUTTONS =================
@dp.message(F.text == "📅 Записаться")
async def book_btn(message: Message, state: FSMContext):
    await message.answer("💅 Выберите услугу:", reply_markup=services_kb())
    await state.set_state(Booking.service)

@dp.message(F.text == "📋 Мои записи")
async def my_btn(message: Message):
    await show_my(message)

@dp.message(F.text == "📞 Контакты")
async def contacts_btn(message: Message):
    contacts = """
📞 *Контакты салона:*
📍 Адрес: ул. Красоты, 123
📱 Телефон: +7 (999) 123-45-67
🕒 Часы работы: 10:00 - 20:00
📧 Email: salon@beauty.ru
🌐 Сайт: beauty-salon.ru
"""
    await message.answer(contacts, parse_mode="Markdown")

@dp.message(F.text == "ℹ️ О салоне")
async def about_btn(message: Message):
    about = """
✨ *Салон красоты "Элегантность"*
    
Мы предлагаем:
• 💅 Маникюр и педикюр
• 💇 Стрижки и укладки
• 🎨 Окрашивание волос
• 💆 Массаж и СПА
• 🧖 Косметологические услуги
    
Наши преимущества:
✅ Профессиональные мастера
✅ Качественные материалы
✅ Уютная атмосфера
✅ Доступные цены
"""
    await message.answer(about, parse_mode="Markdown")

@dp.message(F.text == "❌ Отменить запись")
async def delete_btn(message: Message):
    await delete_menu_text(message)

@dp.message(F.text == "👑 Админ-панель")
async def admin_panel_btn(message: Message):
    if message.from_user.id == ADMIN_ID:
        await message.answer("👑 Админ-панель", reply_markup=admin_kb())
    else:
        await message.answer("Нет доступа ❌")

@dp.message(F.text == "📊 Все записи")
async def admin_all_btn(message: Message):
    if message.from_user.id == ADMIN_ID:
        await show_all_admin(message)
    else:
        await message.answer("Нет доступа ❌")

@dp.message(F.text == "✏️ Редактировать")
async def admin_edit_btn(message: Message, state: FSMContext):
    if message.from_user.id == ADMIN_ID:
        await message.answer("Введите ID записи для редактирования:")
        await state.set_state(AdminEdit.select_record)
    else:
        await message.answer("Нет доступа ❌")

@dp.message(F.text == "📈 Статистика")
async def admin_stats_btn(message: Message):
    if message.from_user.id == ADMIN_ID:
        await show_stats(message)
    else:
        await message.answer("Нет доступа ❌")

@dp.message(F.text == "📢 Рассылка")
async def admin_broadcast_btn(message: Message):
    if message.from_user.id == ADMIN_ID:
        await message.answer("Функция рассылки в разработке...")
    else:
        await message.answer("Нет доступа ❌")

@dp.message(F.text == "⬅️ Главное меню")
async def back_main_btn(message: Message):
    is_admin = message.from_user.id == ADMIN_ID
    await return_to_main(message, is_admin)

# ================= BOOK FLOW =================
@dp.callback_query(F.data == "back_main")
async def back_main_callback(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    is_admin = callback.from_user.id == ADMIN_ID
    await callback.message.answer("🏠 Главное меню", reply_markup=reply_kb(is_admin))
    await callback.answer()

@dp.callback_query(F.data == "back_services")
async def back_services_callback(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("💅 Выберите услугу:", reply_markup=services_kb())
    await state.set_state(Booking.service)
    await callback.answer()

@dp.callback_query(F.data == "back_dates")
async def back_dates_callback(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("📅 Выберите дату:", reply_markup=dates_kb())
    await state.set_state(Booking.date)
    await callback.answer()

@dp.callback_query(F.data == "back_time")
async def back_time_callback(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("⏰ Выберите время:", reply_markup=time_kb())
    await state.set_state(Booking.time)
    await callback.answer()

@dp.callback_query(F.data.startswith("srv_"))
async def choose_service(callback: CallbackQuery, state: FSMContext):
    service = callback.data.split("_")[1]
    await state.update_data(service=service)
    await callback.message.answer("📅 Выберите дату:", reply_markup=dates_kb())
    await state.set_state(Booking.date)
    await callback.answer()

@dp.callback_query(F.data.startswith("date_"))
async def choose_date(callback: CallbackQuery, state: FSMContext):
    date = callback.data.split("_")[1]
    # Проверка, что дата не раньше сегодня
    today = datetime.now().date()
    selected_date = datetime.strptime(date, "%Y-%m-%d").date()
    if selected_date < today:
        await callback.answer("❌ Нельзя выбрать прошедшую дату!", show_alert=True)
        return
    await state.update_data(date=date)
    await callback.message.answer("⏰ Выберите время:", reply_markup=time_kb())
    await state.set_state(Booking.time)
    await callback.answer()

@dp.callback_query(F.data.startswith("time_"))
async def choose_time(callback: CallbackQuery, state: FSMContext):
    time = callback.data.split("_")[1]
    data = await state.get_data()
    dt_str = f"{data['date']} {time}"
    
    # Проверка, что выбранное время не прошло (если дата сегодня)
    selected_dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M")
    if selected_dt < datetime.now():
        await callback.answer("❌ Это время уже прошло, выберите другое!", show_alert=True)
        return
    
    # Проверка доступности
    if not await is_time_available(selected_dt.isoformat()):
        await callback.answer("⏰ Это время уже занято! Выберите другое.", show_alert=True)
        return
    
    await state.update_data(time=time)
    await callback.message.answer(
        "📞 Пожалуйста, укажите ваш номер телефона для связи:",
        reply_markup=phone_kb()
    )
    await state.set_state(Booking.phone)
    await callback.answer()

@dp.callback_query(F.data == "send_contact")
async def send_contact_callback(callback: CallbackQuery):
    await callback.message.answer("📱 Пожалуйста, отправьте ваш контакт через кнопку '📎' → 'Контакт'")
    await callback.answer()

@dp.callback_query(F.data == "enter_manual")
async def enter_manual_callback(callback: CallbackQuery):
    await callback.message.answer("✏️ Введите номер телефона в формате +79991234567 или 89123456789:")
    await callback.answer()

# Обработка контакта
@dp.message(Booking.phone, F.contact)
async def process_contact(message: Message, state: FSMContext):
    phone = message.contact.phone_number
    await state.update_data(phone=phone)
    await finish_booking(message, state)

# Обработка ручного ввода номера
@dp.message(Booking.phone, F.text)
async def process_manual_phone(message: Message, state: FSMContext):
    phone = message.text.strip()
    # Простая проверка: номер должен содержать хотя бы 5 цифр
    if len(re.findall(r'\d', phone)) < 5:
        await message.answer("❌ Введите корректный номер телефона (не менее 5 цифр):")
        return
    await state.update_data(phone=phone)
    await finish_booking(message, state)

async def finish_booking(message: Message, state: FSMContext):
    data = await state.get_data()
    dt = datetime.strptime(f"{data['date']} {data['time']}", "%Y-%m-%d %H:%M")
    
    # Ещё раз проверяем доступность (на случай, если время заняли во время ввода телефона)
    if not await is_time_available(dt.isoformat()):
        await message.answer(
            "⏰ Это время уже занято. Пожалуйста, выберите другое время:",
            reply_markup=time_kb()
        )
        await state.set_state(Booking.time)
        return
    
    async with aiosqlite.connect(DB) as db:
        await db.execute(
            """INSERT INTO appointments (name, service, datetime, user_id, phone, status) 
               VALUES (?, ?, ?, ?, ?, ?)""",
            (message.from_user.first_name, data["service"], dt.isoformat(),
             message.from_user.id, data["phone"], "active")
        )
        await db.commit()
    
    await message.answer(
        f"✅ *Запись успешно создана!*\n\n"
        f"💅 *Услуга:* {data['service']}\n"
        f"⏰ *Дата и время:* {dt.strftime('%d.%m.%Y %H:%M')}\n"
        f"📞 *Телефон:* {data['phone']}\n\n"
        f"Мы ждем вас в салоне! 🎉",
        parse_mode="Markdown"
    )
    
    await state.clear()
    is_admin = message.from_user.id == ADMIN_ID
    await return_to_main(message, is_admin)

# ================= SHOW RECORDS =================
async def show_my(message: Message):
    async with aiosqlite.connect(DB) as db:
        rows = await (await db.execute(
            """SELECT id, name, service, datetime, phone, status 
               FROM appointments 
               WHERE user_id = ? AND status = 'active' 
               ORDER BY datetime""",
            (message.from_user.id,)
        )).fetchall()
    
    if not rows:
        await message.answer("📭 У вас нет активных записей")
        return
    
    text = "📋 *Ваши активные записи:*\n\n"
    for r in rows:
        text += f"#{r[0]} | {r[2]} | {format_dt(r[3])} | 📞 {r[4]}\n"
    
    await message.answer(text, parse_mode="Markdown")

# ================= DELETE =================
async def delete_menu_text(message: Message):
    async with aiosqlite.connect(DB) as db:
        rows = await (await db.execute(
            "SELECT id, service, datetime FROM appointments WHERE user_id = ? AND status = 'active'",
            (message.from_user.id,)
        )).fetchall()
    
    if not rows:
        await message.answer("📭 Нет активных записей для удаления")
        return
    
    kb = InlineKeyboardBuilder()
    for r in rows:
        kb.button(
            text=f"{r[1]} - {format_dt(r[2])}",
            callback_data=f"del_{r[0]}"
        )
    
    kb.button(text="⬅️ Назад", callback_data="back_main")
    kb.adjust(1)
    
    await message.answer("Выберите запись для отмены:", reply_markup=kb.as_markup())

@dp.callback_query(F.data.startswith("del_"))
async def confirm_delete(callback: CallbackQuery):
    record_id = callback.data.split("_")[1]
    
    async with aiosqlite.connect(DB) as db:
        record = await (await db.execute(
            "SELECT service, datetime FROM appointments WHERE id = ?",
            (record_id,)
        )).fetchone()
    
    if not record:
        await callback.message.answer("Запись не найдена")
        await callback.answer()
        return
    
    await callback.message.answer(
        f"❓ *Подтвердите отмену записи:*\n\n"
        f"💅 Услуга: {record[0]}\n"
        f"⏰ Время: {format_dt(record[1])}\n\n"
        f"Вы уверены, что хотите отменить запись?",
        reply_markup=confirm_kb("delete", record_id),
        parse_mode="Markdown"
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("confirm_delete_"))
async def delete_record(callback: CallbackQuery):
    record_id = int(callback.data.split("_")[2])
    
    async with aiosqlite.connect(DB) as db:
        await db.execute(
            "UPDATE appointments SET status = 'cancelled' WHERE id = ?",
            (record_id,)
        )
        await db.commit()
    
    await callback.message.answer("✅ Запись отменена")
    is_admin = callback.from_user.id == ADMIN_ID
    await return_to_main(callback.message, is_admin)
    await callback.answer()

@dp.callback_query(F.data.startswith("cancel_delete_"))
async def cancel_delete(callback: CallbackQuery):
    await callback.message.answer("❌ Отмена удаления")
    is_admin = callback.from_user.id == ADMIN_ID
    await return_to_main(callback.message, is_admin)
    await callback.answer()

# ================= ADMIN FUNCTIONS =================
async def show_all_admin(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("Нет доступа ❌")
        return
    
    async with aiosqlite.connect(DB) as db:
        rows = await (await db.execute(
            """SELECT id, name, service, datetime, user_id, phone, status 
               FROM appointments 
               ORDER BY datetime DESC 
               LIMIT 50"""
        )).fetchall()
    
    if not rows:
        await message.answer("📭 Нет записей")
        return
    
    text = "👑 *Все записи (последние 50):*\n\n"
    for r in rows:
        status_icon = "✅" if r[6] == "active" else "❌" if r[6] == "cancelled" else "🏁"
        text += f"{status_icon} #{r[0]} | {r[1]} | {r[2]} | {format_dt(r[3])}\n"
    
    await message.answer(text, parse_mode="Markdown")

async def show_stats(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("Нет доступа ❌")
        return
    
    async with aiosqlite.connect(DB) as db:
        total = await (await db.execute("SELECT COUNT(*) FROM appointments")).fetchone()
        active = await (await db.execute("SELECT COUNT(*) FROM appointments WHERE status = 'active'")).fetchone()
        cancelled = await (await db.execute("SELECT COUNT(*) FROM appointments WHERE status = 'cancelled'")).fetchone()
        completed = await (await db.execute("SELECT COUNT(*) FROM appointments WHERE status = 'completed'")).fetchone()
        
        services = await (await db.execute(
            "SELECT service, COUNT(*) as count FROM appointments GROUP BY service ORDER BY count DESC"
        )).fetchall()
        
        today = datetime.now().date()
        today_start = datetime.combine(today, datetime.min.time()).isoformat()
        today_end = datetime.combine(today, datetime.max.time()).isoformat()
        today_count = await (await db.execute(
            "SELECT COUNT(*) FROM appointments WHERE datetime BETWEEN ? AND ? AND status = 'active'",
            (today_start, today_end)
        )).fetchone()
    
    stats_text = f"""
📊 *Статистика салона:*

📈 *Общая статистика:*
• Всего записей: {total[0]}
• Активные: {active[0]}
• Отмененные: {cancelled[0]}
• Завершенные: {completed[0]}

📅 *Сегодня:*
• Записей на сегодня: {today_count[0]}

💅 *Популярные услуги:*
"""
    if services:
        for service in services:
            stats_text += f"• {service[0]}: {service[1]} записей\n"
    else:
        stats_text += "Нет данных\n"
    
    await message.answer(stats_text, parse_mode="Markdown")

# ================= ADMIN EDIT FLOW =================
@dp.message(AdminEdit.select_record)
async def admin_select_record(message: Message, state: FSMContext):
    try:
        record_id = int(message.text)
        async with aiosqlite.connect(DB) as db:
            record = await (await db.execute(
                "SELECT * FROM appointments WHERE id = ?",
                (record_id,)
            )).fetchone()
        if not record:
            await message.answer("❌ Запись не найдена")
            await state.clear()
            return
        
        await state.update_data(record_id=record_id)
        await message.answer(
            format_record(record),
            reply_markup=admin_edit_kb(record_id),
            parse_mode="Markdown"
        )
        await state.set_state(AdminEdit.edit_field)
    except ValueError:
        await message.answer("❌ Введите числовой ID записи")

@dp.callback_query(F.data.startswith("edit_"))
async def admin_choose_field(callback: CallbackQuery, state: FSMContext):
    parts = callback.data.split("_")
    field = parts[1]
    record_id = int(parts[2])
    await state.update_data(field=field, record_id=record_id)
    
    field_names = {
        "name": "имя клиента",
        "service": "услугу",
        "datetime": "дату и время (формат: ГГГГ-ММ-ДД ЧЧ:ММ)",
        "phone": "номер телефона"
    }
    await callback.message.answer(f"Введите новое значение для {field_names[field]}:")
    await state.set_state(AdminEdit.new_value)
    await callback.answer()

@dp.message(AdminEdit.new_value)
async def admin_save_edit(message: Message, state: FSMContext):
    data = await state.get_data()
    record_id = data["record_id"]
    field = data["field"]
    new_value = message.text
    
    # Допустимые поля
    allowed_fields = {"name", "service", "datetime", "phone"}
    if field not in allowed_fields:
        await message.answer("❌ Некорректное поле")
        await state.clear()
        return
    
    # Валидация даты и проверка доступности
    if field == "datetime":
        try:
            new_dt = datetime.strptime(new_value, "%Y-%m-%d %H:%M")
        except ValueError:
            await message.answer("❌ Неверный формат даты. Используйте: ГГГГ-ММ-ДД ЧЧ:ММ")
            return
        
        # Проверка, что время не прошло
        if new_dt < datetime.now():
            await message.answer("❌ Нельзя установить прошедшую дату/время")
            return
        
        # Проверка, свободно ли время (исключая текущую запись)
        if not await is_time_available(new_dt.isoformat(), exclude_record_id=record_id):
            await message.answer("❌ Это время уже занято другой активной записью")
            return
        
        new_value = new_dt.isoformat()
    
    # Обновление в БД
    async with aiosqlite.connect(DB) as db:
        await db.execute(f"UPDATE appointments SET {field} = ? WHERE id = ?", (new_value, record_id))
        await db.commit()
        record = await (await db.execute("SELECT * FROM appointments WHERE id = ?", (record_id,))).fetchone()
    
    await message.answer(
        f"✅ Поле успешно обновлено!\n\n{format_record(record)}",
        parse_mode="Markdown"
    )
    await state.clear()
    await return_to_main(message, True)

# ================= ADMIN ACTIONS =================
@dp.callback_query(F.data.startswith("admin_detail_"))
async def admin_detail(callback: CallbackQuery):
    record_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB) as db:
        record = await (await db.execute("SELECT * FROM appointments WHERE id = ?", (record_id,))).fetchone()
    if not record:
        await callback.message.answer("❌ Запись не найдена")
        await callback.answer()
        return
    await callback.message.answer(
        format_record(record),
        reply_markup=admin_actions_kb(record_id),
        parse_mode="Markdown"
    )
    await callback.answer()

@dp.callback_query(F.data == "admin_back")
async def admin_back(callback: CallbackQuery):
    await callback.message.answer("👑 Админ-панель", reply_markup=admin_kb())
    await callback.answer()

@dp.callback_query(F.data.startswith("admin_delete_"))
async def admin_delete(callback: CallbackQuery):
    record_id = int(callback.data.split("_")[2])
    await callback.message.answer(
        f"❓ Вы уверены, что хотите удалить запись #{record_id}?",
        reply_markup=confirm_kb("admin_delete", record_id)
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("confirm_admin_delete_"))
async def admin_confirm_delete(callback: CallbackQuery):
    record_id = int(callback.data.split("_")[3])
    async with aiosqlite.connect(DB) as db:
        await db.execute("DELETE FROM appointments WHERE id = ?", (record_id,))
        await db.commit()
    await callback.message.answer(f"✅ Запись #{record_id} удалена")
    await return_to_main(callback.message, True)
    await callback.answer()

@dp.callback_query(F.data.startswith("admin_complete_"))
async def admin_complete(callback: CallbackQuery):
    record_id = int(callback.data.split("_")[2])
    async with aiosqlite.connect(DB) as db:
        await db.execute("UPDATE appointments SET status = 'completed' WHERE id = ?", (record_id,))
        await db.commit()
    await callback.message.answer(f"✅ Запись #{record_id} отмечена как завершенная")
    await return_to_main(callback.message, True)
    await callback.answer()

# ================= RUN =================
async def main():
    await init_db()
    print("🤖 Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    # Используем asyncio.run, но если возникает конфликт с именем run,
    # можно импортировать как async_run, как показано ниже
    # from asyncio import run as async_run
    # async_run(main())
    asyncio.run(main())