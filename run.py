import asyncio
import os
from datetime import datetime, timedelta

import aiosqlite
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, CallbackQuery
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
        await db.execute("""
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            service TEXT,
            datetime TEXT,
            user_id INTEGER
        )
        """)
        await db.commit()

# ================= FSM =================
class Booking(StatesGroup):
    service = State()
    date = State()
    time = State()

# ================= HELPERS =================
def format_dt(dt_str):
    dt = datetime.fromisoformat(dt_str)
    return dt.strftime("%d.%m.%Y %H:%M")

def main_kb(is_admin=False):
    kb = InlineKeyboardBuilder()
    kb.button(text="📅 Записаться", callback_data="book")
    kb.button(text="📋 Мои записи", callback_data="my")
    kb.button(text="❌ Удалить", callback_data="delete")

    if is_admin:
        kb.button(text="👑 Все записи", callback_data="all")

    kb.adjust(2)
    return kb.as_markup()

def services_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="💅 Маникюр", callback_data="srv_Маникюр")
    kb.button(text="💇 Стрижка", callback_data="srv_Стрижка")
    kb.button(text="🎨 Окрашивание", callback_data="srv_Окрашивание")
    kb.button(text="💆 Массаж", callback_data="srv_Массаж")
    kb.adjust(2)
    return kb.as_markup()

def dates_kb():
    kb = InlineKeyboardBuilder()
    today = datetime.now()

    for i in range(5):
        day = today + timedelta(days=i)
        kb.button(
            text=day.strftime("%d.%m (%a)"),
            callback_data=f"date_{day.strftime('%Y-%m-%d')}"
        )

    kb.adjust(2)
    return kb.as_markup()

def time_kb():
    kb = InlineKeyboardBuilder()

    times = [
        "10:00","11:00","12:00",
        "13:00","14:00","15:00",
        "16:00","17:00","18:00"
    ]

    for t in times:
        kb.button(text=t, callback_data=f"time_{t}")

    kb.adjust(3)
    return kb.as_markup()

# ================= COMMANDS =================
@dp.message(Command("start"))
async def start(message: Message):
    name = message.from_user.first_name
    is_admin = message.from_user.id == ADMIN_ID

    await message.answer(
        f"👋 Привет, {name}!\nДобро пожаловать в салон 💅",
        reply_markup=main_kb(is_admin)
    )

@dp.message(Command("help"))
async def help_cmd(message: Message):
    await message.answer(
        "/start — меню\n"
        "/help — помощь\n"
        "/stop — остановить"
    )

@dp.message(Command("stop"))
async def stop(message: Message):
    await message.answer("⛔ Бот остановлен. Напиши /start")

# ================= BOOK FLOW =================
@dp.callback_query(F.data == "book")
async def book(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("💅 Выберите услугу:", reply_markup=services_kb())
    await state.set_state(Booking.service)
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
    await state.update_data(date=date)

    await callback.message.answer("⏰ Выберите время:", reply_markup=time_kb())
    await state.set_state(Booking.time)
    await callback.answer()

@dp.callback_query(F.data.startswith("time_"))
async def choose_time(callback: CallbackQuery, state: FSMContext):
    time = callback.data.split("_")[1]
    data = await state.get_data()

    dt = datetime.strptime(f"{data['date']} {time}", "%Y-%m-%d %H:%M")
    name = callback.from_user.first_name

    async with aiosqlite.connect(DB) as db:
        await db.execute(
            "INSERT INTO appointments (name, service, datetime, user_id) VALUES (?, ?, ?, ?)",
            (name, data["service"], dt.isoformat(), callback.from_user.id)
        )
        await db.commit()

    await callback.message.answer(
        "✅ Запись создана!\n\n"
        f"💅 {data['service']}\n"
        f"⏰ {dt.strftime('%d.%m.%Y %H:%M')}"
    )

    await state.clear()
    await callback.answer()

# ================= MY =================
@dp.callback_query(F.data == "my")
async def my(callback: CallbackQuery):
    async with aiosqlite.connect(DB) as db:
        cursor = await db.execute(
            "SELECT id, name, service, datetime FROM appointments WHERE user_id = ?",
            (callback.from_user.id,)
        )
        rows = await cursor.fetchall()

    if not rows:
        await callback.message.answer("📭 Нет записей")
        return

    text = "📋 Ваши записи:\n\n"
    for r in rows:
        text += (
            f"🆔 {r[0]}\n"
            f"👤 {r[1]}\n"
            f"💅 {r[2]}\n"
            f"⏰ {format_dt(r[3])}\n"
            f"-----------------\n"
        )

    await callback.message.answer(text)
    await callback.answer()

# ================= DELETE =================
@dp.callback_query(F.data == "delete")
async def delete_menu(callback: CallbackQuery):
    async with aiosqlite.connect(DB) as db:
        cursor = await db.execute(
            "SELECT id, service, datetime FROM appointments WHERE user_id = ?",
            (callback.from_user.id,)
        )
        rows = await cursor.fetchall()

    if not rows:
        await callback.message.answer("Нет записей")
        return

    kb = InlineKeyboardBuilder()
    for r in rows:
        kb.button(
            text=f"{r[1]} ({format_dt(r[2])})",
            callback_data=f"del_{r[0]}"
        )

    await callback.message.answer("Выберите запись:", reply_markup=kb.as_markup())
    await callback.answer()

@dp.callback_query(F.data.startswith("del_"))
async def confirm_delete(callback: CallbackQuery):
    record_id = callback.data.split("_")[1]

    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Да", callback_data=f"yesdel_{record_id}")
    kb.button(text="❌ Нет", callback_data="cancel")

    await callback.message.answer("Удалить запись?", reply_markup=kb.as_markup())
    await callback.answer()

@dp.callback_query(F.data.startswith("yesdel_"))
async def delete_record(callback: CallbackQuery):
    record_id = int(callback.data.split("_")[1])

    async with aiosqlite.connect(DB) as db:
        await db.execute("DELETE FROM appointments WHERE id = ?", (record_id,))
        await db.commit()

    await callback.message.answer("🗑 Удалено")
    await callback.answer()

@dp.callback_query(F.data == "cancel")
async def cancel(callback: CallbackQuery):
    await callback.message.answer("❌ Отменено")
    await callback.answer()

# ================= ADMIN =================
@dp.callback_query(F.data == "all")
async def all_records(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Нет доступа ❌", show_alert=True)
        return

    async with aiosqlite.connect(DB) as db:
        cursor = await db.execute("SELECT name, service, datetime FROM appointments")
        rows = await cursor.fetchall()

    text = "👑 Все записи:\n\n"
    for r in rows:
        text += f"{r[0]} | {r[1]} | {format_dt(r[2])}\n"

    await callback.message.answer(text)
    await callback.answer()

# ================= RUN =================
async def main():
    await init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())