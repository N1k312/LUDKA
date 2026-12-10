"""Бот клуба → «🎨 Оформление» → «✨ Своё оформление»: фон, цвета, шрифт, картинки игр.

Доступно суперадмину клуба и владельцу платформы. Всё меняется в черновике: гости увидят
изменения только после «✅ Опубликовать». Логика — app/services/custom_branding.py.
"""

from contextlib import suppress

from aiogram import F, Router, html
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import BaseFilter, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.admin import IsStaff, edit_or_answer
from app.bots.images import read_image
from app.bots.prize_editor import is_input, notify_platform
from app.config import get_settings
from app.models import Club
from app.services import custom_branding as custom
from app.services.branding import BrandingError
from app.services.staff import Role, can_customize_branding

PREFIX = "cu:"
MENU = "cu:menu"
BACKGROUND = "cu:bg"
COLOR = "cu:color:"
FONTS = "cu:fonts"
FONT = "cu:font:"
IMAGES = "cu:imgs"
IMAGE = "cu:img:"
REMOVE = "cu:del:"
PUBLISH = "cu:pub"
DISCARD = "cu:drop"
BRANDING_MENU = "br:menu"


class CustomEdit(StatesGroup):
    background = State()  # цвет(а) текстом или картинка
    color = State()       # data["key"]
    image = State()       # data["key"]


class CanCustomize(BaseFilter):
    async def __call__(self, event, role: Role) -> bool:
        return can_customize_branding(role)


class CannotCustomize(BaseFilter):
    async def __call__(self, event, role: Role) -> bool:
        return not can_customize_branding(role)


INPUT = (F.text.func(is_input), CanCustomize())
PICTURE = (F.photo | F.document, CanCustomize())

router = Router(name="custom-editor")
router.message.filter(F.chat.type == "private", IsStaff())
router.callback_query.filter(IsStaff())


def button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def kb(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


BACK = [button("⬅️ Своё оформление", MENU)]


def menu_view(club: Club, bot_id: int) -> tuple[str, InlineKeyboardMarkup]:
    has_draft = custom.draft(club) is not None
    note = ("✏️ <b>Есть черновик</b>: гости его пока не видят. Посмотрите и опубликуйте."
            if has_draft else "Изменения попадают в черновик: гости увидят их после публикации.")
    preview = InlineKeyboardButton(
        text="👁 Предпросмотр", web_app=WebAppInfo(url=f"{get_settings().webapp_url_for(bot_id)}&preview=1"))
    if custom.minimal(club):  # «Минимализм»: фон и обод постоянные — только то, что видно гостю
        rows = [
            [button("🎯 Цвет кнопок", f"{COLOR}accent"), button("🔤 Шрифт", FONTS)],
            [button("🖼 Картинки игр", IMAGES), preview],
        ]
    else:
        rows = [
            [button("🌄 Фон", BACKGROUND), button("🎯 Цвет кнопок", f"{COLOR}accent")],
            [button("⭕ Обод колеса", f"{COLOR}rim"), button("🔤 Шрифт", FONTS)],
            [button("🖼 Картинки игр", IMAGES), preview],
        ]
    if has_draft:
        rows.append([button("✅ Опубликовать", PUBLISH), button("✖️ Отменить черновик", DISCARD)])
    rows.append([button("⬅️ Оформление", BRANDING_MENU)])
    text = "\n".join([f"✨ <b>Своё оформление</b> · {html.quote(club.name)}", "", *custom.summary(club), "", note])
    return text, kb(*rows)


# --- Выход из ввода и права (раньше остальных обработчиков) ------------------------------------


@router.message(StateFilter(CustomEdit), F.text)
async def leave_input(message: Message, state: FSMContext, role: Role) -> None:
    if is_input(message.text) and can_customize_branding(role):
        raise SkipHandler
    await state.clear()
    if (message.text.split() or [""])[0].split("@")[0] == "/cancel":
        await message.answer("Отменено. Оформление не изменено.")
        return
    raise SkipHandler  # кнопка меню или команда — пусть выполнится как обычно


@router.callback_query(F.data.startswith(PREFIX), CannotCustomize())
async def denied(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer("Своё оформление может менять только суперадмин", show_alert=True)


# --- Экраны ----------------------------------------------------------------------------------


@router.callback_query(F.data == MENU)
async def show_menu(callback: CallbackQuery, club: Club, state: FSMContext) -> None:
    await state.clear()
    await edit_or_answer(callback, *menu_view(club, callback.bot.id))


@router.callback_query(F.data == BACKGROUND)
async def ask_background(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(CustomEdit.background)
    await edit_or_answer(
        callback,
        "🌄 <b>Фон</b>\n\nОтправьте картинку (фото или файл JPG, PNG, WebP до 5 МБ, лучше вертикальную) "
        "или цвет: <code>#1a0b2e</code>. Два цвета через пробел дают плавный переход: "
        "<code>#1a0b2e #0b1a2e</code>.\n\nЦвет должен быть тёмным. Картинку приложение само немного затемнит, "
        "чтобы текст читался.\n/cancel — отменить.",
        kb([button("🗑 Убрать фон", f"{REMOVE}background")], BACK),
    )


@router.callback_query(F.data.startswith(COLOR))
async def ask_color(callback: CallbackQuery, club: Club, state: FSMContext) -> None:
    key = callback.data.removeprefix(COLOR)
    if key not in custom.COLORS:
        await callback.answer("Кнопка устарела", show_alert=True)
        return
    await state.set_state(CustomEdit.color)
    await state.set_data({"key": key})
    if key != "accent":
        hint = "Любой цвет: это кольцо вокруг колеса."
    elif custom.minimal(club):
        hint = "Он заменит белый цвет кнопок. Тёмный цвет не подойдёт: кнопки сольются с чёрным фоном."
    else:
        hint = "Он важнее палитры. Тёмный цвет не подойдёт: кнопки сольются с фоном."
    reset = "🗑 Вернуть белый" if custom.minimal(club) and key == "accent" else "🗑 Вернуть из палитры"
    await edit_or_answer(
        callback,
        f"🎯 <b>{custom.COLORS[key]}</b>\n\nОтправьте цвет, например <code>#ff4d00</code>. {hint}\n/cancel — отменить.",
        kb([button(reset, f"{REMOVE}{key}")], BACK),
    )


@router.callback_query(F.data == FONTS)
async def show_fonts(callback: CallbackQuery, club: Club, state: FSMContext) -> None:
    await state.clear()
    current = custom.editing(club).get("font") or "default"
    rows = [[button(f"{'✅ ' if key == current else ''}{title}", f"{FONT}{key}")]
            for key, title in {"default": "Стандартный", **custom.FONTS}.items()]
    await edit_or_answer(callback, "🔤 Шрифт Mini App:", kb(*rows, BACK))


@router.callback_query(F.data == IMAGES)
async def show_images(callback: CallbackQuery, club: Club, state: FSMContext) -> None:
    await state.clear()
    current = custom.editing(club)
    rows = [[button(f"{'✅' if current.get(key) else '▫️'} {title}", f"{IMAGE}{key}")]
            for key, (title, _) in custom.images_for(club).items()]
    await edit_or_answer(
        callback, "🖼 <b>Картинки игр</b>\n\n✅ — своя, ▫️ — стандартная. Лучше всего PNG с прозрачным фоном, "
                  "отправленный файлом: фото Telegram прозрачность не сохраняет.", kb(*rows, BACK))


@router.callback_query(F.data.startswith(IMAGE))
async def ask_image(callback: CallbackQuery, state: FSMContext) -> None:
    key = callback.data.removeprefix(IMAGE)
    if key not in custom.IMAGES:
        await callback.answer("Кнопка устарела", show_alert=True)
        return
    await state.set_state(CustomEdit.image)
    await state.set_data({"key": key})
    await edit_or_answer(
        callback,
        f"🖼 <b>{custom.IMAGES[key][0]}</b>\n\nОтправьте картинку: файлом (PNG с прозрачностью) или фото, до 5 МБ."
        "\n/cancel — отменить.",
        kb([button("🗑 Вернуть стандартную", f"{REMOVE}{key}")], [button("⬅️ Картинки игр", IMAGES)]),
    )


# --- Изменение черновика ---------------------------------------------------------------------


async def saved_callback(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await db.commit()  # сначала база, потом Telegram
    custom.cleanup_files(club)
    await state.clear()
    text, markup = menu_view(club, callback.bot.id)
    await edit_or_answer(callback, f"✅ Сохранено в черновик.\n\n{text}", markup)


async def saved_message(message: Message, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await db.commit()
    custom.cleanup_files(club)
    await state.clear()
    text, markup = menu_view(club, message.bot.id)
    await message.answer(f"✅ Сохранено в черновик.\n\n{text}", reply_markup=markup)


async def refuse(message: Message, error: BrandingError) -> None:
    await message.answer(f"⛔ {html.quote(str(error))}. Отправьте ещё раз или /cancel.")


@router.callback_query(F.data.startswith(FONT))
async def save_font(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    try:
        custom.set_font(club, callback.data.removeprefix(FONT))
    except BrandingError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await saved_callback(callback, club, db, state)


@router.callback_query(F.data.startswith(REMOVE))
async def remove_value(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    try:
        custom.remove(club, callback.data.removeprefix(REMOVE))
    except BrandingError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await saved_callback(callback, club, db, state)


@router.message(CustomEdit.background, *INPUT)
async def save_background_color(message: Message, club: Club, db: AsyncSession, state: FSMContext) -> None:
    try:
        custom.set_background_color(club, message.text)
    except BrandingError as e:
        await refuse(message, e)
        return
    await saved_message(message, club, db, state)


@router.message(CustomEdit.color, *INPUT)
async def save_color(message: Message, club: Club, db: AsyncSession, state: FSMContext) -> None:
    try:
        custom.set_color(club, (await state.get_data()).get("key", ""), message.text)
    except BrandingError as e:
        await refuse(message, e)
        return
    await saved_message(message, club, db, state)


@router.message(StateFilter(CustomEdit.background, CustomEdit.image), *PICTURE)
async def save_picture(message: Message, club: Club, db: AsyncSession, state: FSMContext) -> None:
    key = (await state.get_data()).get("key", custom.BG_IMAGE)
    if await state.get_state() == CustomEdit.background.state:
        key = custom.BG_IMAGE
    try:
        await custom.set_image(club, key, await read_image(message))
    except BrandingError as e:
        await refuse(message, e)
        return
    await saved_message(message, club, db, state)


@router.message(CustomEdit.image, *INPUT)
async def image_expected(message: Message) -> None:
    await message.answer("Жду картинку: фото или файл JPG, PNG, WebP. /cancel — отменить.")


# --- Публикация ------------------------------------------------------------------------------


@router.callback_query(F.data == PUBLISH)
async def publish(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext, role: Role) -> None:
    await state.clear()
    if not custom.publish(club):
        await callback.answer("Черновика нет — публиковать нечего", show_alert=True)
        return
    await db.commit()
    custom.cleanup_files(club)
    text, markup = menu_view(club, callback.bot.id)
    await edit_or_answer(callback, f"✅ Опубликовано. Гости увидят при следующем открытии Mini App.\n\n{text}", markup)
    await notify_platform(club, role, callback.from_user, "опубликовано своё оформление", "оформление")


@router.callback_query(F.data == DISCARD)
async def discard(callback: CallbackQuery, club: Club, db: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    if not custom.discard(club):
        await callback.answer("Черновика нет", show_alert=True)
        return
    await db.commit()
    custom.cleanup_files(club)
    text, markup = menu_view(club, callback.bot.id)
    await edit_or_answer(callback, f"✖️ Черновик отменён.\n\n{text}", markup)


@router.callback_query(F.data.startswith(PREFIX))
async def stale_button(callback: CallbackQuery) -> None:
    with suppress(TelegramAPIError):
        await callback.answer("Кнопка устарела. Откройте «🎨 Оформление» заново.", show_alert=True)
