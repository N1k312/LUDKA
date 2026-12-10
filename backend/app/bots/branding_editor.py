"""Бот клуба → «🎨 Оформление»: палитра, префикс промокодов и логотип своего клуба.

Доступно всем сотрудникам клуба и владельцу платформы. Клуб — только по боту, права проверяются
на сервере при каждом действии; логика — в app/services/branding.py, она общая с пультом.
Роутер подключён раньше админского: пока идёт ввод, текст — это префикс, а не промокод.
"""

from contextlib import suppress

from aiogram import F, Router, html
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import BaseFilter, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.admin import BRAND_BUTTON, IsStaff, edit_or_answer
from app.bots.images import read_image
from app.bots.prize_editor import is_input, notify_platform
from app.models import Club
from app.services import branding, business
from app.services import custom_branding as custom
from app.services.staff import Role, can_customize_branding, can_edit_branding

PREFIX = "br:"
MENU = "br:menu"
PALETTES = "br:pals"
PALETTE = "br:pal:"
STYLES = "br:styles"
STYLE = "br:style:"
CODE_PREFIX = "br:prefix"
LOGO = "br:logo"
RESET_ASK = "br:reset"
RESET_YES = "br:reset_yes"
RESET_ALL_ASK = "br:all"
RESET_ALL_YES = "br:all_yes"
CUSTOM_MENU = "cu:menu"


class BrandEdit(StatesGroup):
    prefix = State()
    logo = State()


class CanBrand(BaseFilter):
    async def __call__(self, event, role: Role, club: Club) -> bool:
        return can_edit_branding(role, club)


class CannotBrand(BaseFilter):
    async def __call__(self, event, role: Role, club: Club) -> bool:
        return not can_edit_branding(role, club)


router = Router(name="branding-editor")
router.message.filter(F.chat.type == "private", IsStaff())
router.callback_query.filter(IsStaff())


def button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def kb(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=list(rows))


BACK = [button("⬅️ Оформление", MENU)]


def menu_view(club: Club, role: Role) -> tuple[str, InlineKeyboardMarkup]:
    lines = [f"🎨 <b>Оформление</b> · {html.quote(club.name)}", "", *branding.summary(club)]
    if custom.published(club):
        lines.append("✨ Своё оформление включено" + (
            " — свой цвет кнопок важнее палитры"
            if custom.published(club).get("accent") and branding.palette_matters(club) else ""))
    if custom.draft(club) is not None and can_customize_branding(role):
        lines.append("✏️ Есть неопубликованный черновик")
    lines += ["", "Гости увидят изменения при следующем открытии Mini App."]
    first = [button("🎨 Палитра", PALETTES)] if branding.palette_matters(club) else []
    view = [[button("🧩 Вид", STYLES)]] if branding.can_choose_style(club) else []
    rows = [*view, [*first, button("🖼 Логотип", LOGO)],
            [button("🏷 Префикс кодов", CODE_PREFIX), button("↩️ Сбросить", RESET_ASK)]]
    if can_customize_branding(role):
        rows.append([button("✨ Своё оформление", CUSTOM_MENU), button("🧹 Сбросить всё", RESET_ALL_ASK)])
    return "\n".join(lines), kb(*rows)


# --- Выход из ввода и права (раньше остальных обработчиков) ------------------------------------


@router.message(StateFilter(BrandEdit), F.text)
async def leave_input(message: Message, state: FSMContext, role: Role, club: Club) -> None:
    if is_input(message.text) and can_edit_branding(role, club):
        raise SkipHandler
    await state.clear()
    if (message.text.split() or [""])[0].split("@")[0] == "/cancel":
        await message.answer("Отменено. Оформление не изменено.")
        return
    raise SkipHandler  # кнопка меню или команда — пусть выполнится как обычно


@router.callback_query(F.data.startswith(PREFIX), CannotBrand())
async def denied(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer("Оформление меняет владелец заведения (суперадмин)", show_alert=True)


@router.message(F.text == BRAND_BUTTON, CannotBrand())
async def denied_menu(message: Message) -> None:
    await message.answer("Оформление меняет владелец заведения (суперадмин). Откройте /admin — там ваши кнопки.")


# --- Экраны ----------------------------------------------------------------------------------


@router.message(F.text == BRAND_BUTTON)
async def open_menu(message: Message, club: Club, state: FSMContext, role: Role) -> None:
    await state.clear()
    text, markup = menu_view(club, role)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data == MENU)
async def show_menu(callback: CallbackQuery, club: Club, state: FSMContext, role: Role) -> None:
    await state.clear()
    await edit_or_answer(callback, *menu_view(club, role))


@router.callback_query(F.data == PALETTES)
async def show_palettes(callback: CallbackQuery, club: Club, state: FSMContext) -> None:
    await state.clear()
    current = branding.resolved(club)["palette"]
    rows = [[button(f"{'✅ ' if key == current else ''}{p['title']}", f"{PALETTE}{key}")]
            for key, p in branding.PALETTES.items()]
    await edit_or_answer(callback, "🎨 Палитра — цвет кнопок и подсветки, обод колеса и конфетти в Mini App. "
                                   "Выберите:", kb(*rows, BACK))


@router.callback_query(F.data == STYLES)
async def show_styles(callback: CallbackQuery, club: Club, state: FSMContext) -> None:
    await state.clear()
    if not branding.can_choose_style(club):
        await callback.answer("У этого заведения вид постоянный", show_alert=True)
        return
    current = business.style(club)
    rows = [[button(f"{'✅ ' if key == current else ''}{title}", f"{STYLE}{key}")]
            for key, title in business.STYLE_TITLES.items()]
    await edit_or_answer(callback, branding.STYLE_ASK, kb(*rows, BACK))


@router.callback_query(F.data.startswith(STYLE))
async def save_style(callback: CallbackQuery, club: Club, db: AsyncSession, role: Role) -> None:
    try:
        branding.set_style(club, callback.data.removeprefix(STYLE))
    except branding.BrandingError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await db.commit()  # сначала база, потом Telegram
    text, markup = menu_view(club, role)
    await edit_or_answer(callback, f"✅ Вид сохранён.\n\n{text}", markup)
    title = business.STYLE_TITLES[business.style(club)]
    await notify_platform(club, role, callback.from_user, f"вид «{title}»", "оформление")


@router.callback_query(F.data == CODE_PREFIX)
async def ask_prefix(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BrandEdit.prefix)
    await edit_or_answer(callback, f"{branding.PREFIX_ASK}\n/cancel — отменить.", kb(BACK))


@router.callback_query(F.data == LOGO)
async def ask_logo(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(BrandEdit.logo)
    await edit_or_answer(callback, f"{branding.LOGO_ASK}\n/cancel — отменить.", kb(BACK))


@router.callback_query(F.data == RESET_ASK)
async def ask_reset(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await edit_or_answer(callback, branding.RESET_ASK,
                         kb([button("Да, сбросить", RESET_YES), button("Нет", MENU)]))


# --- Изменение ------------------------------------------------------------------------------


@router.callback_query(F.data.startswith(PALETTE))
async def save_palette(callback: CallbackQuery, club: Club, db: AsyncSession, role: Role) -> None:
    try:
        branding.set_palette(club, callback.data.removeprefix(PALETTE))
    except branding.BrandingError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await db.commit()  # сначала база, потом Telegram
    text, markup = menu_view(club, role)
    await edit_or_answer(callback, f"✅ Палитра сохранена.\n\n{text}", markup)
    title = branding.PALETTES[branding.resolved(club)["palette"]]["title"]
    await notify_platform(club, role, callback.from_user, f"палитра «{title}»", "оформление")


@router.callback_query(F.data == RESET_YES)
async def confirm_reset(callback: CallbackQuery, club: Club, db: AsyncSession, role: Role) -> None:
    branding.reset(club)
    await db.commit()
    text, markup = menu_view(club, role)
    await edit_or_answer(callback, f"✅ Оформление сброшено.\n\n{text}", markup)
    await notify_platform(club, role, callback.from_user, "палитра и логотип сброшены", "оформление")


class CanCustomize(BaseFilter):
    async def __call__(self, event, role: Role) -> bool:
        return can_customize_branding(role)


@router.callback_query(F.data == RESET_ALL_ASK, CanCustomize())
async def ask_reset_all(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await edit_or_answer(callback, branding.RESET_ALL_ASK,
                         kb([button("Да, сбросить всё", RESET_ALL_YES), button("Нет", MENU)]))


@router.callback_query(F.data == RESET_ALL_YES, CanCustomize())
async def confirm_reset_all(callback: CallbackQuery, club: Club, db: AsyncSession, role: Role) -> None:
    branding.reset(club, everything=True)
    await db.commit()
    custom.cleanup_files(club)
    text, markup = menu_view(club, role)
    await edit_or_answer(callback, f"✅ Всё оформление сброшено.\n\n{text}", markup)
    await notify_platform(club, role, callback.from_user, "всё сброшено к стандартному", "оформление")


async def saved(message: Message, club: Club, db: AsyncSession, state: FSMContext, role: Role, change: str) -> None:
    await db.commit()
    await state.clear()
    text, markup = menu_view(club, role)
    await message.answer(f"✅ Сохранено.\n\n{text}", reply_markup=markup)
    await notify_platform(club, role, message.from_user, change, "оформление")


@router.message(BrandEdit.prefix, F.text.func(is_input), CanBrand())
async def save_prefix(message: Message, club: Club, db: AsyncSession, state: FSMContext, role: Role) -> None:
    before = branding.code_prefix(club)
    try:
        branding.set_code_prefix(club, message.text)
    except branding.BrandingError as e:
        await message.answer(f"⛔ {html.quote(str(e))}. Отправьте ещё раз или /cancel.")
        return
    await saved(message, club, db, state, role, f"префикс промокодов {before} → {branding.code_prefix(club)}")


@router.message(BrandEdit.logo, F.photo | F.document, CanBrand())
async def save_logo(message: Message, club: Club, db: AsyncSession, state: FSMContext, role: Role) -> None:
    try:
        branding.set_image(club, "logo", await read_image(message))
    except branding.BrandingError as e:
        await message.answer(f"⛔ {html.quote(str(e))}. Отправьте ещё раз или /cancel.")
        return
    await saved(message, club, db, state, role, "новый логотип")


@router.message(BrandEdit.logo, F.text.func(is_input), CanBrand())
async def logo_not_image(message: Message) -> None:
    await message.answer("Жду картинку: фото или файл JPG, PNG. /cancel — отменить.")


@router.callback_query(F.data.startswith(PREFIX))
async def stale_button(callback: CallbackQuery) -> None:
    with suppress(TelegramAPIError):
        await callback.answer("Кнопка устарела. Откройте «🎨 Оформление» заново.", show_alert=True)
