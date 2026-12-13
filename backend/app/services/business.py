"""Тип заведения: компьютерный клуб, кофейня, барбершоп.

Игры, призы, промокоды и оформление у всех типов общие. От типа зависят только слова,
которые видит гость («администратору кофейни»), примеры и стартовый набор призов,
палитра и лимит по умолчанию. Новый тип — новая строка в BusinessType и запись в PROFILES.
"""

from dataclasses import dataclass
from enum import StrEnum


class BusinessType(StrEnum):
    COMPUTER_CLUB = "club"
    COFFEE = "coffee"
    BARBER = "barber"


DAY = 24 * 3600


@dataclass(frozen=True)
class VisitWords:
    """За что начисляется попытка: «визит» в барбершопе, «покупка» в кофейне."""
    nom: str  # «визит»
    gen: str  # «после визита»
    acc: str  # «отметить визит», «попытка за визит»
    many: str  # «отмечено визитов: 3»
    after_each: str  # «после каждого визита»
    marker: str  # кто отмечает: «мастер», «бариста»
    marker_kk: str  # он же по-казахски — для постера
    after_kk: str  # «после визита» по-казахски
    per_kk: str  # «за визит» по-казахски: «Бір келуге — бір ойын»
    marked: str  # «Визит отмечен», «Покупка отмечена»


VISIT = VisitWords("визит", "визита", "визит", "визитов", "после каждого визита", "мастер",
                   "шебер", "Келгеннен кейін", "Бір келуге",
                   "Визит отмечен")
PURCHASE = VisitWords("покупка", "покупки", "покупку", "покупок", "после каждой покупки", "бариста",
                      "бариста", "Сатып алғаннан кейін", "Бір сатып алуға",
                      "Покупка отмечена")


@dataclass(frozen=True)
class Profile:
    title: str  # «Компьютерный клуб» — в пульте
    icon: str
    genitive: str  # «Игры клуба», «администратору кофейни»
    dative: str  # «согласие кофейне …»
    prepositional: str  # «аккаунту в барбершопе»
    staff: str  # кто выдаёт приз, в дательном: «Покажите промокод бариста»
    bonuses: str  # «бонусы: …» в приветствии и описании бота
    prize_example: str  # подсказка при добавлении приза
    starter_prizes: tuple[tuple[str, str, int, bool], ...]  # (эмодзи, название, шанс, пустой)
    palette: str
    cooldown_seconds: int
    # True — играть можно только после визита (барбершоп) или покупки (кофейня): сотрудник начисляет
    # попытку (services/visits.py), лимит по времени не действует. False — игра по таймеру (cooldown_seconds).
    after_visit: bool = False
    # Слова «после визита» — у кофейни «после покупки» (решение владельца 2026-12-13: механика та же).
    visit: VisitWords | None = None
    # False — оформление меняют только суперадмин и владелец платформы, обычным админам
    # (мастерам барбершопа) кнопки «🎨 Оформление» нет.
    admins_edit_branding: bool = True
    # Вид Mini App (решение владельца 2026-12-10): "minimal" — строгий в духе iOS (барбершоп,
    # кофейня), "tiles" — тёмный игровой (ПК-клуб).
    style: str = "tiles"
    # Может ли заведение само выбрать вид в «🎨 Оформлении» (ПК-клуб: «Минимализм» или «Плитка»).
    style_choice: bool = False
    # True — при регистрации гость обязательно указывает логин в системе заведения (ПК-клуб:
    # под ним садится за компьютер), админ видит его при выдаче приза (решение владельца 2026-12-11).
    club_login: bool = False


PROFILES: dict[BusinessType, Profile] = {
    BusinessType.COMPUTER_CLUB: Profile(
        title="Компьютерный клуб", icon="🎮",
        genitive="клуба", dative="клубу", prepositional="в клубе", staff="администратору",
        bonuses="часы игры, скидки, напитки",
        prize_example="🎮 1 час игры",
        starter_prizes=(
            ("🎮", "1 час игры", 25, False),
            ("🥤", "Напиток", 20, False),
            ("💸", "Скидка 10%", 20, False),
            ("🎮", "2 часа игры", 8, False),
            ("🏆", "3 часа игры", 2, False),
            ("😔", "Повезёт в следующий раз", 25, True),
        ),
        palette="classic", cooldown_seconds=7 * DAY, style_choice=True, club_login=True,
    ),
    BusinessType.COFFEE: Profile(
        title="Кофейня", icon="☕",
        genitive="кофейни", dative="кофейне", prepositional="в кофейне", staff="бариста",
        bonuses="кофе, десерты, скидки",
        prize_example="☕ Капучино",
        starter_prizes=(
            ("💸", "Скидка 10% на заказ", 25, False),
            ("🍪", "Печенье к кофе", 20, False),
            ("☕", "Капучино", 12, False),
            ("🥐", "Круассан", 10, False),
            ("🎁", "Любой напиток бесплатно", 3, False),
            ("😔", "Повезёт в следующий раз", 30, True),
        ),
        palette="sunset", cooldown_seconds=7 * DAY, style="minimal", after_visit=True, visit=PURCHASE,
    ),
    BusinessType.BARBER: Profile(
        title="Барбершоп", icon="💈",
        genitive="барбершопа", dative="барбершопу", prepositional="в барбершопе",
        staff="мастеру или администратору",
        bonuses="скидки на стрижку, уход, подарки",
        prize_example="💈 Скидка 20% на стрижку",
        starter_prizes=(
            ("💸", "Скидка 10% на стрижку", 30, False),
            ("💈", "Скидка 20% на стрижку", 15, False),
            ("🧴", "Средство для укладки в подарок", 10, False),
            ("🧔", "Оформление бороды бесплатно", 7, False),
            ("🏆", "Стрижка бесплатно", 3, False),
            ("😔", "Повезёт в следующий раз", 35, True),
        ),
        palette="gold", cooldown_seconds=30 * DAY, after_visit=True, visit=VISIT, admins_edit_branding=False,
        style="minimal",
    ),
}

DEFAULT_TYPE = BusinessType.COMPUTER_CLUB


def business_type(value: str | None) -> BusinessType:
    """Неизвестное или пустое значение — компьютерный клуб (так работали все клубы до типов)."""
    try:
        return BusinessType(value)
    except ValueError:
        return DEFAULT_TYPE


def profile_of(club) -> Profile:
    return PROFILES[business_type(club.business_type)]


def after_visit(club) -> bool:
    """Игра только после визита (барбершоп) или покупки (кофейня)."""
    return profile_of(club).after_visit


def club_login(club) -> bool:
    """Нужен ли гостю логин в системе заведения (ПК-клуб)."""
    return profile_of(club).club_login


STYLES = ("minimal", "tiles")
STYLE_TITLES = {"minimal": "Минимализм", "tiles": "Плитка"}


def style(club) -> str:
    """Вид Mini App: выбранный в «🎨 Оформлении» (если тип разрешает выбор), иначе — по типу."""
    profile = profile_of(club)
    chosen = (club.branding or {}).get("style")
    return chosen if profile.style_choice and chosen in STYLES else profile.style


def visit_words(club) -> VisitWords:
    """«Визит» или «покупка». Для игры по таймеру — «визит» (слова там не показываются)."""
    return profile_of(club).visit or VISIT


def words(club) -> dict[str, str]:
    """Слова для Mini App: гость видит «Игры кофейни», «бариста», «после покупки»."""
    p = profile_of(club)
    v = visit_words(club)
    return {"type": business_type(club.business_type).value, "genitive": p.genitive,
            "dative": p.dative, "staff": p.staff,
            "visit": v.nom, "visit_gen": v.gen, "visit_acc": v.acc, "visits": v.many,
            "after_each": v.after_each, "marker": v.marker}
