import telebot
from telebot import types
import json
import random
import os
import threading
from datetime import datetime, timedelta

TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN', '7647103392:AAHpBrH64oLebAfZ8vgovS6lwtjqES4iZeU')
bot = telebot.TeleBot(TOKEN)

PLAYERS_FILE = 'players.txt'
USED_PAIRS_FILE = 'used_pairs.json'
SITUATIONS_FILE = 'situations.txt'
LOCATIONS_FILE = 'locations.txt'
GAME_STATE_FILE = 'game_state.json'

# ========== Типы местности для локаций ==========
LOCATION_TERRAIN = {
    "Школьная библиотека": "land",
    "Школьная столовая": "land",
    "Класс в школе": "land",
    "Спортзал школы": "land",
    "Раздевалка школы": "land",
    "Кабинет директора школы": "land",
    "Лаборантская в школе": "land",
    "Медицинский кабинет в школе": "land",
    "Причал": "water_border",
    "Берег озера": "water_border",
    "Берег реки": "water_border",
    "Озеро": "water",
    "Река": "water",
    "Подземный бассейн": "water",
}

# ========== Определения оружия ==========
WEAPON_DEFS = {
    "Flag of Command": {
        "base_damage": 50,
        "broken_damage": 10,
        "max_durability": 100,
        "skills": {
            "aoe_strike": {
                "name": "AOE Удар",
                "damage": 80,
                "has_reticule": True,
                "cooldown_seconds": 30,
                "description": "Мощный удар по площади с наведением цели.",
            }
        },
    }
}

# ========== Определения предметов ==========
ITEM_DEFS = {
    "Ghost State Paper Man": {
        "type": "consumable",
        "effect": "ghost_state",
        "duration_seconds": 300,
        "description": (
            "Превращает персонажа в призрачное состояние на 5 минут.\n"
            "• Может проходить сквозь границу воды и суши.\n"
            "• Навыки оружия (AOE reticule) скрыты.\n"
            "• После окончания — состояние сонной ходьбы."
        ),
    },
    "Paper Man": {
        "type": "weapon_slot_item",
        "buff_damage_pct": 1,
        "buff_speed_pct": 1,
        "max_buff_pct": 20,
        "description": (
            "Бумажный человек. В специальном слоте оружия Flag of Command:\n"
            "• +1% к дополнительному урону за каждого (макс. 20%)\n"
            "• +1% к скорости бега за каждого (макс. 20%)"
        ),
    },
}

SLEEPWALKING_DURATION_SEC = 10

SLEEPWALKING_FRAMES = [
    "🌙 {name} медленно бредёт, словно во сне...",
    "💤 {name} идёт, не открывая глаз, покачиваясь...",
    "🌀 {name} двигается как сомнамбула, шаркая ногами...",
    "😴 {name} бормочет во сне и плетётся вперёд...",
]

# ==============================================================
#                    ЗАГРУЗКА / СОХРАНЕНИЕ ДАННЫХ
# ==============================================================

def load_players():
    if not os.path.exists(PLAYERS_FILE):
        return []
    with open(PLAYERS_FILE, 'r', encoding='utf-8') as f:
        lines = [line.strip() for line in f if line.strip()]
        return [tuple(line.split(' ', 1)) for line in lines if ' ' in line]


def save_players(players):
    with open(PLAYERS_FILE, 'w', encoding='utf-8') as f:
        for tag, name in players:
            f.write(f"{tag} {name}\n")


def load_used_pairs():
    if os.path.exists(USED_PAIRS_FILE):
        with open(USED_PAIRS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return []


def save_used_pairs(pairs):
    with open(USED_PAIRS_FILE, 'w', encoding='utf-8') as f:
        json.dump(pairs, f, ensure_ascii=False, indent=2)


def load_random_line(file_path):
    if not os.path.exists(file_path):
        return '...'
    with open(file_path, 'r', encoding='utf-8') as f:
        lines = [line.strip() for line in f if line.strip()]
        return random.choice(lines) if lines else '...'


def normalize_pair(a, b):
    return sorted([a, b])


def clean_invalid_pairs(used_pairs, valid_names):
    return [pair for pair in used_pairs if all(p in valid_names for p in pair)]


# ========== Игровое состояние ==========

def load_game_state():
    if os.path.exists(GAME_STATE_FILE):
        with open(GAME_STATE_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def save_game_state(state):
    with open(GAME_STATE_FILE, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _default_player_state():
    return {
        "location": "Школьная библиотека",
        "weapon": None,
        "inventory": [],
        "effects": {
            "ghost_state": {"active": False, "expires_at": None},
            "sleepwalking": {"active": False, "expires_at": None},
        },
    }


def get_player_state(state, player_name):
    if player_name not in state:
        state[player_name] = _default_player_state()
    ps = state[player_name]
    ps.setdefault("effects", {})
    ps["effects"].setdefault("ghost_state", {"active": False, "expires_at": None})
    ps["effects"].setdefault("sleepwalking", {"active": False, "expires_at": None})
    ps.setdefault("inventory", [])
    ps.setdefault("weapon", None)
    ps.setdefault("location", "Школьная библиотека")
    ps.setdefault("skill_cooldowns", {})
    return ps


# ==============================================================
#                    СИСТЕМА ЭФФЕКТОВ
# ==============================================================

def tick_effects(ps, player_name):
    """Обновить истёкшие эффекты. Возвращает список сообщений."""
    msgs = []
    now = datetime.now()
    effects = ps.get("effects", {})

    ghost = effects.get("ghost_state", {})
    if ghost.get("active") and ghost.get("expires_at"):
        if now >= datetime.fromisoformat(ghost["expires_at"]):
            ghost["active"] = False
            ghost["expires_at"] = None
            # --- FIX 2: активируем сонную ходьбу ---
            sw_expires = (now + timedelta(seconds=SLEEPWALKING_DURATION_SEC)).isoformat()
            effects["sleepwalking"] = {"active": True, "expires_at": sw_expires}
            anim = random.choice(SLEEPWALKING_FRAMES).format(name=player_name)
            msgs.append(f"👻 Эффект Ghost State закончился!\n{anim}")

    sw = effects.get("sleepwalking", {})
    if sw.get("active") and sw.get("expires_at"):
        if now >= datetime.fromisoformat(sw["expires_at"]):
            sw["active"] = False
            sw["expires_at"] = None
            msgs.append(f"😊 {player_name} наконец проснулся и чувствует себя нормально.")

    ps["effects"] = effects
    return msgs


def has_ghost_state(ps):
    return ps.get("effects", {}).get("ghost_state", {}).get("active", False)


def has_sleepwalking(ps):
    return ps.get("effects", {}).get("sleepwalking", {}).get("active", False)


# ==============================================================
#                    СИСТЕМА ОРУЖИЯ
# ==============================================================

def is_weapon_broken(ps):
    w = ps.get("weapon")
    return w is not None and w.get("durability", 100) <= 0


def get_weapon_damage(ps):
    """Рассчитать урон оружия с учётом прочности и бафов Paper Man."""
    w = ps.get("weapon")
    if not w:
        return 5  # Голые руки

    wdef = WEAPON_DEFS.get(w.get("name", ""), {})

    if w.get("durability", 100) <= 0:
        return wdef.get("broken_damage", 10)

    base = wdef.get("base_damage", 10)

    slot = w.get("special_slot", [])
    pm_count = slot.count("Paper Man")
    pm_def = ITEM_DEFS["Paper Man"]
    buff_pct = min(pm_count * pm_def["buff_damage_pct"], pm_def["max_buff_pct"])

    return int(base * (1 + buff_pct / 100))


def get_speed_buff(ps):
    """Рассчитать бафф скорости от Paper Man (0 если оружие сломано)."""
    w = ps.get("weapon")
    if not w or w.get("durability", 100) <= 0:
        return 0
    slot = w.get("special_slot", [])
    pm_count = slot.count("Paper Man")
    pm_def = ITEM_DEFS["Paper Man"]
    return min(pm_count * pm_def["buff_speed_pct"], pm_def["max_buff_pct"])


def can_use_skills(ps):
    """Можно ли использовать навыки оружия."""
    w = ps.get("weapon")
    if not w:
        return False
    # --- FIX 6: сломанное — нельзя навыки ---
    if w.get("durability", 100) <= 0:
        return False
    # --- FIX 3: в Ghost State — нельзя навыки ---
    if has_ghost_state(ps):
        return False
    return True


def should_show_reticule(ps):
    """Показывать ли AOE reticule."""
    return can_use_skills(ps)


def is_skill_on_cooldown(ps, skill_id):
    """Проверить, находится ли навык на кулдауне."""
    cds = ps.get("skill_cooldowns", {})
    exp = cds.get(skill_id)
    if not exp:
        return False
    return datetime.now() < datetime.fromisoformat(exp)


def get_skill_cooldown_remaining(ps, skill_id):
    """Оставшееся время кулдауна в секундах (0 если не на кулдауне)."""
    cds = ps.get("skill_cooldowns", {})
    exp = cds.get(skill_id)
    if not exp:
        return 0
    remaining = (datetime.fromisoformat(exp) - datetime.now()).total_seconds()
    return max(0, int(remaining))


def tick_cooldowns(ps):
    """Очистить истёкшие кулдауны."""
    cds = ps.get("skill_cooldowns", {})
    now = datetime.now()
    expired = [sid for sid, exp in cds.items()
               if now >= datetime.fromisoformat(exp)]
    for sid in expired:
        del cds[sid]


def _schedule_cooldown_notification(chat_id, player_name, skill_name, delay_seconds):
    """Запланировать автоматическое открытие слота оружия после окончания кулдауна."""
    def notify():
        try:
            state = load_game_state()
            ps = get_player_state(state, player_name)
            tick_cooldowns(ps)
            save_game_state(state)
            markup = build_weapon_slot_markup(ps)
            bot.send_message(
                chat_id,
                f"⏰ Кулдаун навыка «{skill_name}» закончился!\n"
                "Навык снова доступен.",
                reply_markup=markup,
            )
        except Exception as e:
            print(f"[ERROR] cooldown notification: {e}")

    timer = threading.Timer(delay_seconds, notify)
    timer.daemon = True
    timer.start()


# ==============================================================
#                    СИСТЕМА ЛОКАЦИЙ
# ==============================================================

def get_terrain(location):
    return LOCATION_TERRAIN.get(location, "land")


def can_cross_terrain(from_loc, to_loc, ps):
    """Ghost State позволяет пересечь границу воды/суши."""
    ft = get_terrain(from_loc)
    tt = get_terrain(to_loc)

    if ft == tt:
        return True
    # water_border ↔ land: всегда можно (подойти к берегу)
    # water_border ↔ water: только в Ghost State (пересечь границу)
    if "water_border" in (ft, tt):
        other = tt if ft == "water_border" else ft
        if other == "water":
            return has_ghost_state(ps)
        return True
    # Прямое перемещение вода↔суша — только Ghost State
    if {ft, tt} == {"water", "land"}:
        return has_ghost_state(ps)
    return True


def get_all_locations():
    return list(LOCATION_TERRAIN.keys())


# ==============================================================
#                    UI: СЛОТ ОРУЖИЯ (Inline Keyboard)
# ==============================================================

def build_weapon_slot_markup(ps):
    """--- FIX 4: строим inline-клавиатуру слота оружия ---"""
    markup = types.InlineKeyboardMarkup(row_width=1)
    w = ps.get("weapon")

    if not w:
        markup.add(types.InlineKeyboardButton("⚔️ Нет оружия — экипируйте через /equip", callback_data="no_weapon"))
        return markup

    dur = w.get("durability", 100)
    dur_label = "💔 Сломано (0%)" if dur <= 0 else f"❤️ Прочность: {dur}%"
    markup.add(types.InlineKeyboardButton(
        f"⚔️ {w['name']} [{dur_label}]",
        callback_data="weapon_info",
    ))

    # Спец. слот
    slot = w.get("special_slot", [])
    pm_count = slot.count("Paper Man")
    markup.add(types.InlineKeyboardButton(
        f"📜 Спец. слот: Paper Man ×{pm_count}",
        callback_data="special_slot_info",
    ))

    # Навыки
    if can_use_skills(ps):
        wdef = WEAPON_DEFS.get(w["name"], {})
        for sid, sdata in wdef.get("skills", {}).items():
            cd_remaining = get_skill_cooldown_remaining(ps, sid)
            if cd_remaining > 0:
                markup.add(types.InlineKeyboardButton(
                    f"⏳ {sdata['name']} (кулдаун: {cd_remaining} сек)",
                    callback_data=f"skill_{sid}",
                ))
            else:
                prefix = "🎯 " if should_show_reticule(ps) and sdata.get("has_reticule") else ""
                markup.add(types.InlineKeyboardButton(
                    f"{prefix}{sdata['name']} (урон: {sdata['damage']})",
                    callback_data=f"skill_{sid}",
                ))
    else:
        reason = ""
        if dur <= 0:
            reason = " (оружие сломано)"
        elif has_ghost_state(ps):
            reason = " (Ghost State — AOE reticule скрыт)"
        markup.add(types.InlineKeyboardButton(
            f"🚫 Навыки недоступны{reason}",
            callback_data="no_skills",
        ))

    # Действия
    markup.add(types.InlineKeyboardButton("🔨 Ударить (базовый)", callback_data="basic_attack"))
    markup.add(types.InlineKeyboardButton("📦 Добавить Paper Man в слот", callback_data="add_paper_man"))

    return markup


def format_buff_description(ps):
    """Описание бафов от Paper Man в спец. слоте."""
    w = ps.get("weapon")
    if not w:
        return "Нет экипированного оружия."

    slot = w.get("special_slot", [])
    pm_count = slot.count("Paper Man")

    if pm_count == 0:
        return "📜 Специальный слот пуст.\nПоместите Paper Man через /slot_add для получения бафов."

    broken = w.get("durability", 100) <= 0
    pm_def = ITEM_DEFS["Paper Man"]
    total_dmg_pct = min(pm_count * pm_def["buff_damage_pct"], pm_def["max_buff_pct"])
    total_spd_pct = min(pm_count * pm_def["buff_speed_pct"], pm_def["max_buff_pct"])

    lines = [f"📜 Paper Man в спец. слоте оружия {w['name']}: ×{pm_count}"]
    lines.append(f"За каждого Paper Man: +{pm_def['buff_damage_pct']}% к доп. урону, "
                 f"+{pm_def['buff_speed_pct']}% к скорости бега (макс. {pm_def['max_buff_pct']}%)")

    if broken:
        lines.append("⚠️ Оружие сломано — бафы от Paper Man НЕ действуют!")
        lines.append(f"  ├ +{total_dmg_pct}% к доп. урону (НЕ АКТИВНО)")
        lines.append(f"  └ +{total_spd_pct}% к скорости бега (НЕ АКТИВНО)")
    else:
        lines.append(f"  ├ +{total_dmg_pct}% к доп. урону")
        lines.append(f"  └ +{total_spd_pct}% к скорости бега")

    for i in range(pm_count):
        if broken:
            lines.append(f"  [{i+1}] Paper Man — {pm_def['description']} (НЕ АКТИВНО)")
        else:
            lines.append(f"  [{i+1}] Paper Man — {pm_def['description']}")

    return "\n".join(lines)


def format_status(ps, player_name):
    """Полный статус персонажа."""
    lines = [f"👤 {player_name}"]
    lines.append(f"📍 Локация: {ps.get('location', '?')} ({get_terrain(ps.get('location', ''))})")

    # Эффекты
    if has_ghost_state(ps):
        exp = ps["effects"]["ghost_state"].get("expires_at", "?")
        lines.append(f"👻 Ghost State (до {exp[:19]})")
    if has_sleepwalking(ps):
        anim = random.choice(SLEEPWALKING_FRAMES).format(name=player_name)
        lines.append(f"😴 Сонная ходьба: {anim}")

    # Оружие
    w = ps.get("weapon")
    if w:
        dur = w.get("durability", 100)
        dmg = get_weapon_damage(ps)
        spd = get_speed_buff(ps)
        dur_label = "💔 СЛОМАНО" if dur <= 0 else f"{dur}%"
        lines.append(f"⚔️ {w['name']} | Прочность: {dur_label} | Урон: {dmg}")
        if spd > 0:
            lines.append(f"🏃 Бафф скорости: +{spd}%")
        lines.append(format_buff_description(ps))
    else:
        lines.append("⚔️ Оружие: нет")

    # Инвентарь
    inv = ps.get("inventory", [])
    if inv:
        lines.append("🎒 Инвентарь: " + ", ".join(inv))
    else:
        lines.append("🎒 Инвентарь: пуст")

    return "\n".join(lines)


# ==============================================================
#                    ОЧИСТКА ПАР (24ч)
# ==============================================================

def auto_clear_used_pairs():
    try:
        if not os.path.exists(USED_PAIRS_FILE):
            return
        stat = os.stat(USED_PAIRS_FILE)
        last_modified = datetime.fromtimestamp(stat.st_mtime)
        if datetime.now() - last_modified > timedelta(days=1):
            save_used_pairs([])
    except Exception as e:
        print(f"[ERROR] auto_clear_used_pairs: {e}")


# ==============================================================
#                    КОМАНДЫ СЦЕН (существующие)
# ==============================================================

@bot.message_handler(commands=['scene'])
def handle_scene(message):
    try:
        auto_clear_used_pairs()
        players = load_players()

        if len(players) < 2:
            bot.send_message(message.chat.id, "❗ Недостаточно персонажей для генерации сцен.")
            return

        tags_dict = {}
        names = []
        for tag, name in players:
            tags_dict[name] = tag
            names.append(name)

        used_pairs = clean_invalid_pairs(load_used_pairs(), names)
        used_in_this_run = set()
        scenes = []

        random.shuffle(names)
        available_names = set(names)

        while len(available_names - used_in_this_run) >= 2:
            remaining = list(available_names - used_in_this_run)

            if len(remaining) == 3:
                trio = remaining
                used_in_this_run.update(trio)
                scene = format_scene(trio, tags_dict, trio=True)
                scenes.append(scene)
                break

            for i in range(len(remaining)):
                for j in range(i + 1, len(remaining)):
                    pair = normalize_pair(remaining[i], remaining[j])
                    if pair not in used_pairs:
                        used_pairs.append(pair)
                        used_in_this_run.update(pair)
                        scene = format_scene(pair, tags_dict)
                        scenes.append(scene)
                        break
                else:
                    continue
                break
            else:
                break

        save_used_pairs(used_pairs)

        if scenes:
            response = "🎭 Список сцен:\n\n" + "\n\n".join(scenes)
        else:
            response = "🔁 Все возможные пары уже использованы. Используйте /refresh_players для сброса."

        bot.send_message(message.chat.id, response)

    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")
        print(f"[ERROR] /scene: {e}")


def format_scene(people, tags_dict, trio=False):
    location = load_random_line(LOCATIONS_FILE)
    situation = load_random_line(SITUATIONS_FILE)
    formatted_people = " и ".join(f"{tags_dict.get(p, '')} {p}" for p in people)
    return f"🔺 {formatted_people}\n📍 {location}\n🎲 {situation}"


@bot.message_handler(commands=['refresh_players'])
def handle_refresh_players(message):
    save_used_pairs([])
    bot.send_message(message.chat.id, "🔁 Все использованные пары сброшены.")


@bot.message_handler(commands=['add'])
def handle_add(message):
    try:
        content = message.text.replace('/add', '').strip()
        if not content.startswith('@') or ' ' not in content:
            raise ValueError
        tag, name = content.split(' ', 1)
        players = load_players()
        players.append((tag.strip(), name.strip()))
        save_players(players)
        bot.send_message(message.chat.id, f"✅ Добавлен: {tag} {name}")
    except Exception:
        bot.send_message(message.chat.id, "❗ Используй формат: /add @тег Имя Фамилия")


@bot.message_handler(commands=['remove'])
def handle_remove(message):
    try:
        name_to_remove = message.text.replace('/remove', '').strip()
        players = load_players()
        updated = [p for p in players if p[1] != name_to_remove]
        if len(players) == len(updated):
            bot.send_message(message.chat.id, f"🚫 Персонаж '{name_to_remove}' не найден.")
        else:
            save_players(updated)
            bot.send_message(message.chat.id, f"🗑️ Удалён: {name_to_remove}")
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка при удалении: {e}")


# ==============================================================
#            ИГРОВЫЕ КОМАНДЫ: СТАТУС / ИНВЕНТАРЬ
# ==============================================================

def _resolve_player_name(message):
    """Определить имя персонажа по Telegram username."""
    username = message.from_user.username
    if not username:
        return None
    tag = f"@{username}"
    players = load_players()
    for ptag, pname in players:
        if ptag.lower() == tag.lower():
            return pname
    return None


def _send_effect_messages(chat_id, msgs):
    for m in msgs:
        bot.send_message(chat_id, m)


@bot.message_handler(commands=['status'])
def handle_status(message):
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден. Добавьте через /add @тег Имя.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        effect_msgs = tick_effects(ps, player_name)
        save_game_state(state)

        _send_effect_messages(message.chat.id, effect_msgs)
        txt = format_status(ps, player_name)
        bot.send_message(message.chat.id, txt)
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


@bot.message_handler(commands=['inventory'])
def handle_inventory(message):
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        inv = ps.get("inventory", [])

        if not inv:
            bot.send_message(message.chat.id, "🎒 Инвентарь пуст.")
            return

        lines = ["🎒 Инвентарь:"]
        for i, item_name in enumerate(inv, 1):
            desc = ITEM_DEFS.get(item_name, {}).get("description", "")
            lines.append(f"  {i}. {item_name}")
            if desc:
                lines.append(f"      {desc.splitlines()[0]}")

        bot.send_message(message.chat.id, "\n".join(lines))
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


# ==============================================================
#            ИГРОВЫЕ КОМАНДЫ: ПРЕДМЕТЫ
# ==============================================================

@bot.message_handler(commands=['give'])
def handle_give(message):
    """Выдать предмет персонажу. /give Имя Фамилия | Предмет"""
    try:
        content = message.text.replace('/give', '').strip()
        if '|' not in content:
            bot.send_message(message.chat.id, "❗ Формат: /give Имя Фамилия | Название предмета")
            return

        name_part, item_part = content.split('|', 1)
        player_name = name_part.strip()
        item_name = item_part.strip()

        if item_name not in ITEM_DEFS and item_name not in WEAPON_DEFS:
            known = list(ITEM_DEFS.keys()) + list(WEAPON_DEFS.keys())
            bot.send_message(message.chat.id, f"❗ Неизвестный предмет. Доступные: {', '.join(known)}")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        ps["inventory"].append(item_name)
        save_game_state(state)

        bot.send_message(message.chat.id, f"✅ {player_name} получил: {item_name}")
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


@bot.message_handler(commands=['use'])
def handle_use(message):
    """Использовать предмет. /use Ghost State Paper Man"""
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден.")
            return

        item_name = message.text.replace('/use', '').strip()
        if not item_name:
            bot.send_message(message.chat.id, "❗ Формат: /use Название предмета")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        effect_msgs = tick_effects(ps, player_name)

        inv = ps.get("inventory", [])
        if item_name not in inv:
            bot.send_message(message.chat.id, f"❗ У вас нет предмета «{item_name}».")
            _send_effect_messages(message.chat.id, effect_msgs)
            return

        item_def = ITEM_DEFS.get(item_name)
        if not item_def:
            bot.send_message(message.chat.id, f"❗ Предмет «{item_name}» нельзя использовать напрямую.")
            return

        if item_def["type"] == "consumable":
            effect_key = item_def["effect"]
            duration = item_def.get("duration_seconds", 300)
            expires = (datetime.now() + timedelta(seconds=duration)).isoformat()

            ps["effects"][effect_key] = {"active": True, "expires_at": expires}
            inv.remove(item_name)

            save_game_state(state)
            _send_effect_messages(message.chat.id, effect_msgs)
            bot.send_message(
                message.chat.id,
                f"✨ {player_name} использовал «{item_name}»!\n"
                f"Эффект: {effect_key} активен до {expires[:19]}.",
            )

            if effect_key == "ghost_state":
                bot.send_message(
                    message.chat.id,
                    "👻 Вы в призрачном состоянии!\n"
                    "• Можете проходить сквозь границу воды и суши.\n"
                    "• Навыки оружия (AOE reticule) скрыты.\n"
                    "• После окончания — состояние сонной ходьбы (10 сек).",
                )
                if ps.get("weapon"):
                    markup = build_weapon_slot_markup(ps)
                    bot.send_message(
                        message.chat.id,
                        "🔒 Слот оружия обновлён — навыки и AOE reticule скрыты:",
                        reply_markup=markup,
                    )
        elif item_def["type"] == "weapon_slot_item":
            bot.send_message(
                message.chat.id,
                f"❗ «{item_name}» — предмет для спец. слота оружия.\n"
                "Используйте /slot_add чтобы поместить его в слот.",
            )
        else:
            bot.send_message(message.chat.id, f"❗ Предмет «{item_name}» нельзя использовать таким образом.")
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


# ==============================================================
#            ИГРОВЫЕ КОМАНДЫ: ОРУЖИЕ И СЛОТЫ
# ==============================================================

@bot.message_handler(commands=['equip'])
def handle_equip(message):
    """Экипировать оружие. /equip Flag of Command"""
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден.")
            return

        weapon_name = message.text.replace('/equip', '').strip()
        if not weapon_name:
            available = ", ".join(WEAPON_DEFS.keys())
            bot.send_message(message.chat.id, f"❗ Формат: /equip Название\nДоступные: {available}")
            return

        if weapon_name not in WEAPON_DEFS:
            bot.send_message(message.chat.id, f"❗ Неизвестное оружие: «{weapon_name}»")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        effect_msgs = tick_effects(ps, player_name)

        inv = ps.get("inventory", [])
        if weapon_name not in inv:
            bot.send_message(message.chat.id, f"❗ У вас нет «{weapon_name}» в инвентаре.")
            _send_effect_messages(message.chat.id, effect_msgs)
            return

        wdef = WEAPON_DEFS[weapon_name]
        inv.remove(weapon_name)
        old_weapon = ps.get("weapon")
        if old_weapon:
            inv.append(old_weapon["name"])

        ps["weapon"] = {
            "name": weapon_name,
            "durability": wdef["max_durability"],
            "special_slot": [],
        }
        save_game_state(state)

        _send_effect_messages(message.chat.id, effect_msgs)

        # --- FIX 4: автоматически открываем слот оружия ---
        markup = build_weapon_slot_markup(ps)
        bot.send_message(
            message.chat.id,
            f"⚔️ {player_name} экипировал «{weapon_name}»!\n\n"
            f"{format_buff_description(ps)}",
            reply_markup=markup,
        )
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


@bot.message_handler(commands=['weapon'])
def handle_weapon(message):
    """Показать оружие и автоматически открыть слот."""
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        effect_msgs = tick_effects(ps, player_name)
        save_game_state(state)

        _send_effect_messages(message.chat.id, effect_msgs)

        w = ps.get("weapon")
        if not w:
            bot.send_message(message.chat.id, "⚔️ Оружие не экипировано.\nИспользуйте /equip для экипировки.")
            return

        dur = w.get("durability", 100)
        dmg = get_weapon_damage(ps)
        spd = get_speed_buff(ps)

        dur_label = "💔 СЛОМАНО (0%)" if dur <= 0 else f"❤️ {dur}%"

        lines = [
            f"⚔️ {w['name']}",
            f"Прочность: {dur_label}",
            f"Урон: {dmg}",
        ]
        if spd > 0:
            lines.append(f"🏃 Скорость: +{spd}%")
        if dur <= 0:
            lines.append("\n⚠️ Оружие сломано, но остаётся в руках!")
            lines.append("• Урон: 10 (фиксированный)")
            lines.append("• Навыки недоступны")
            lines.append("• Бафы от Paper Man не действуют")

        lines.append("")
        lines.append(format_buff_description(ps))

        # --- FIX 4: автоматически открываем слот оружия ---
        markup = build_weapon_slot_markup(ps)
        bot.send_message(message.chat.id, "\n".join(lines), reply_markup=markup)
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


@bot.message_handler(commands=['slot_add'])
def handle_slot_add(message):
    """Добавить Paper Man в спец. слот оружия. /slot_add"""
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        effect_msgs = tick_effects(ps, player_name)

        w = ps.get("weapon")
        if not w:
            bot.send_message(message.chat.id, "❗ Нет экипированного оружия.")
            _send_effect_messages(message.chat.id, effect_msgs)
            return

        inv = ps.get("inventory", [])
        if "Paper Man" not in inv:
            bot.send_message(message.chat.id, "❗ У вас нет Paper Man в инвентаре.")
            _send_effect_messages(message.chat.id, effect_msgs)
            return

        inv.remove("Paper Man")
        w.setdefault("special_slot", []).append("Paper Man")
        save_game_state(state)

        _send_effect_messages(message.chat.id, effect_msgs)

        # --- FIX 4: автоматически открываем обновлённый слот ---
        markup = build_weapon_slot_markup(ps)
        bot.send_message(
            message.chat.id,
            f"✅ Paper Man добавлен в спец. слот оружия!\n\n{format_buff_description(ps)}",
            reply_markup=markup,
        )
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


@bot.message_handler(commands=['slot_remove'])
def handle_slot_remove(message):
    """Убрать Paper Man из спец. слота. /slot_remove"""
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)

        w = ps.get("weapon")
        if not w:
            bot.send_message(message.chat.id, "❗ Нет экипированного оружия.")
            return

        slot = w.get("special_slot", [])
        if "Paper Man" not in slot:
            bot.send_message(message.chat.id, "❗ В спец. слоте нет Paper Man.")
            return

        slot.remove("Paper Man")
        ps["inventory"].append("Paper Man")
        save_game_state(state)

        markup = build_weapon_slot_markup(ps)
        bot.send_message(
            message.chat.id,
            f"✅ Paper Man убран из спец. слота в инвентарь.\n\n{format_buff_description(ps)}",
            reply_markup=markup,
        )
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


# ==============================================================
#            ИГРОВЫЕ КОМАНДЫ: ПЕРЕМЕЩЕНИЕ
# ==============================================================

@bot.message_handler(commands=['move'])
def handle_move(message):
    """Переместиться в локацию. /move Название локации"""
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден.")
            return

        target_loc = message.text.replace('/move', '').strip()
        if not target_loc:
            locs = "\n".join(f"  • {loc} ({get_terrain(loc)})" for loc in get_all_locations())
            bot.send_message(message.chat.id, f"📍 Доступные локации:\n{locs}\n\nФормат: /move Название")
            return

        if target_loc not in LOCATION_TERRAIN:
            bot.send_message(message.chat.id, f"❗ Неизвестная локация: «{target_loc}»\nИспользуйте /move для списка.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        effect_msgs = tick_effects(ps, player_name)

        current_loc = ps.get("location", "Школьная библиотека")

        if current_loc == target_loc:
            bot.send_message(message.chat.id, f"📍 Вы уже находитесь в «{target_loc}».")
            _send_effect_messages(message.chat.id, effect_msgs)
            return

        # --- FIX 1: проверка границы воды/суши ---
        if not can_cross_terrain(current_loc, target_loc, ps):
            from_t = get_terrain(current_loc)
            to_t = get_terrain(target_loc)
            bot.send_message(
                message.chat.id,
                f"🚫 Нельзя перейти из «{current_loc}» ({from_t}) в «{target_loc}» ({to_t})!\n"
                "Граница воды и суши непроходима.\n"
                "💡 Используйте Ghost State Paper Man, чтобы пройти сквозь неё.",
            )
            _send_effect_messages(message.chat.id, effect_msgs)
            return

        ps["location"] = target_loc
        save_game_state(state)

        _send_effect_messages(message.chat.id, effect_msgs)

        ghost_note = ""
        if has_ghost_state(ps):
            from_t = get_terrain(current_loc)
            to_t = get_terrain(target_loc)
            if {from_t, to_t} == {"water", "land"} or "water_border" in (from_t, to_t):
                ghost_note = "\n👻 Вы прошли сквозь границу в призрачном состоянии!"

        sleepwalk_note = ""
        if has_sleepwalking(ps):
            sleepwalk_note = "\n" + random.choice(SLEEPWALKING_FRAMES).format(name=player_name)

        bot.send_message(
            message.chat.id,
            f"📍 {player_name} переместился в «{target_loc}» ({get_terrain(target_loc)}){ghost_note}{sleepwalk_note}",
        )
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


# ==============================================================
#            ИГРОВЫЕ КОМАНДЫ: АТАКА
# ==============================================================

@bot.message_handler(commands=['attack'])
def handle_attack(message):
    """Атаковать цель. /attack Имя Цели"""
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден.")
            return

        target_name = message.text.replace('/attack', '').strip()
        if not target_name:
            bot.send_message(message.chat.id, "❗ Формат: /attack Имя Цели")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        effect_msgs = tick_effects(ps, player_name)

        dmg = get_weapon_damage(ps)
        w = ps.get("weapon")

        lines = [f"⚔️ {player_name} атакует {target_name}!"]

        if w:
            broken = w.get("durability", 100) <= 0
            if broken:
                lines.append(f"💔 Оружие сломано — фиксированный урон: {dmg}")
                lines.append("⚔️ Оружие остаётся в руках персонажа")
                lines.append("🚫 Навыки недоступны")
                lines.append("🚫 Бафы от Paper Man не действуют")
            else:
                lines.append(f"⚔️ Урон: {dmg} ({w['name']})")
                pm_count = w.get("special_slot", []).count("Paper Man")
                if pm_count > 0:
                    pm_def = ITEM_DEFS["Paper Man"]
                    buff_pct = min(pm_count * pm_def["buff_damage_pct"], pm_def["max_buff_pct"])
                    lines.append(f"📜 Бафф Paper Man: +{buff_pct}% к урону")

                w["durability"] = max(0, w["durability"] - 5)
                if w["durability"] <= 0:
                    lines.append("\n💔 Оружие сломалось!")
                    lines.append("⚔️ Оружие остаётся в руках — 10 урона, без навыков, без бафов.")
        else:
            lines.append(f"👊 Урон голыми руками: {dmg}")

        save_game_state(state)
        _send_effect_messages(message.chat.id, effect_msgs)
        bot.send_message(message.chat.id, "\n".join(lines))
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


@bot.message_handler(commands=['skill'])
def handle_skill(message):
    """Использовать навык оружия. /skill aoe_strike"""
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден.")
            return

        skill_id = message.text.replace('/skill', '').strip()
        if not skill_id:
            bot.send_message(message.chat.id, "❗ Формат: /skill название_навыка")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        effect_msgs = tick_effects(ps, player_name)

        # --- FIX 3 + FIX 6: проверка доступности навыков ---
        if not can_use_skills(ps):
            reasons = []
            if is_weapon_broken(ps):
                reasons.append("оружие сломано (0%)")
            if has_ghost_state(ps):
                reasons.append("активен Ghost State")
            if not ps.get("weapon"):
                reasons.append("нет оружия")
            bot.send_message(
                message.chat.id,
                f"🚫 Навыки недоступны! Причина: {', '.join(reasons)}",
            )
            _send_effect_messages(message.chat.id, effect_msgs)
            return

        w = ps["weapon"]
        wdef = WEAPON_DEFS.get(w["name"], {})
        skills = wdef.get("skills", {})

        if skill_id not in skills:
            available = ", ".join(skills.keys()) if skills else "нет"
            bot.send_message(message.chat.id, f"❗ Навык «{skill_id}» не найден. Доступные: {available}")
            return

        sdata = skills[skill_id]

        if is_skill_on_cooldown(ps, skill_id):
            remaining = get_skill_cooldown_remaining(ps, skill_id)
            bot.send_message(
                message.chat.id,
                f"⏳ Навык «{sdata['name']}» на кулдауне! Осталось: {remaining} сек.",
            )
            _send_effect_messages(message.chat.id, effect_msgs)
            return

        dmg = sdata["damage"]

        pm_count = w.get("special_slot", []).count("Paper Man")
        pm_def = ITEM_DEFS["Paper Man"]
        buff_pct = min(pm_count * pm_def["buff_damage_pct"], pm_def["max_buff_pct"])
        pm_buff = int(dmg * buff_pct / 100)
        total_dmg = dmg + pm_buff

        lines = [f"💥 {player_name} использует «{sdata['name']}»!"]

        if sdata.get("has_reticule") and should_show_reticule(ps):
            lines.append("🎯 AOE Reticule — наведение на цель...")

        lines.append(f"⚔️ Урон: {total_dmg} (база: {dmg} + бафф: {pm_buff})")

        w["durability"] = max(0, w["durability"] - 10)
        if w["durability"] <= 0:
            lines.append("\n💔 Оружие сломалось после использования навыка!")
            lines.append("⚔️ Оружие остаётся в руках — 10 урона, без навыков, без бафов.")

        cooldown_sec = sdata.get("cooldown_seconds", 0)
        if cooldown_sec > 0:
            cd_expires = (datetime.now() + timedelta(seconds=cooldown_sec)).isoformat()
            ps.setdefault("skill_cooldowns", {})[skill_id] = cd_expires
            lines.append(f"\n⏳ Кулдаун навыка: {cooldown_sec} сек.")

        save_game_state(state)
        _send_effect_messages(message.chat.id, effect_msgs)
        bot.send_message(message.chat.id, "\n".join(lines))

        if cooldown_sec > 0:
            _schedule_cooldown_notification(
                message.chat.id, player_name, sdata["name"], cooldown_sec,
            )
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


# ==============================================================
#            ИГРОВЫЕ КОМАНДЫ: РЕМОНТ
# ==============================================================

@bot.message_handler(commands=['repair'])
def handle_repair(message):
    """Починить оружие. /repair"""
    try:
        player_name = _resolve_player_name(message)
        if not player_name:
            bot.send_message(message.chat.id, "❗ Ваш персонаж не найден.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)

        w = ps.get("weapon")
        if not w:
            bot.send_message(message.chat.id, "❗ Нет экипированного оружия.")
            return

        if w.get("durability", 100) >= 100:
            bot.send_message(message.chat.id, "✅ Оружие уже в отличном состоянии (100%).")
            return

        wdef = WEAPON_DEFS.get(w["name"], {})
        w["durability"] = wdef.get("max_durability", 100)
        save_game_state(state)

        markup = build_weapon_slot_markup(ps)
        bot.send_message(
            message.chat.id,
            f"🔧 Оружие «{w['name']}» починено! Прочность: 100%\n\n{format_buff_description(ps)}",
            reply_markup=markup,
        )
    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Ошибка: {e}")


# ==============================================================
#            CALLBACK HANDLERS (inline кнопки)
# ==============================================================

@bot.callback_query_handler(func=lambda call: call.data == "weapon_info")
def cb_weapon_info(call):
    try:
        player_name = _resolve_player_name_from_callback(call)
        if not player_name:
            bot.answer_callback_query(call.id, "Персонаж не найден.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)

        w = ps.get("weapon")
        if not w:
            bot.answer_callback_query(call.id, "Оружие не экипировано.")
            return

        wdef = WEAPON_DEFS.get(w["name"], {})
        dur = w.get("durability", 100)
        dmg = get_weapon_damage(ps)

        text = (
            f"⚔️ {w['name']}\n"
            f"Прочность: {'💔 СЛОМАНО' if dur <= 0 else f'{dur}%'}\n"
            f"Базовый урон: {wdef.get('base_damage', '?')}\n"
            f"Текущий урон (с бафами): {dmg}\n"
        )
        if dur <= 0:
            text += f"Урон сломанного: {wdef.get('broken_damage', 10)} (фиксированный)\n"

        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, text)
    except Exception as e:
        bot.answer_callback_query(call.id, f"Ошибка: {e}")


@bot.callback_query_handler(func=lambda call: call.data == "special_slot_info")
def cb_special_slot_info(call):
    """--- FIX 5: показать описание бафов от Paper Man ---"""
    try:
        player_name = _resolve_player_name_from_callback(call)
        if not player_name:
            bot.answer_callback_query(call.id, "Персонаж не найден.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)

        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, format_buff_description(ps))
    except Exception as e:
        bot.answer_callback_query(call.id, f"Ошибка: {e}")


@bot.callback_query_handler(func=lambda call: call.data.startswith("skill_"))
def cb_use_skill(call):
    try:
        skill_id = call.data.replace("skill_", "")
        player_name = _resolve_player_name_from_callback(call)
        if not player_name:
            bot.answer_callback_query(call.id, "Персонаж не найден.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        tick_effects(ps, player_name)

        if not can_use_skills(ps):
            bot.answer_callback_query(call.id, "Навыки недоступны!")
            return

        w = ps["weapon"]
        wdef = WEAPON_DEFS.get(w["name"], {})
        sdata = wdef.get("skills", {}).get(skill_id)
        if not sdata:
            bot.answer_callback_query(call.id, "Навык не найден.")
            return

        if is_skill_on_cooldown(ps, skill_id):
            remaining = get_skill_cooldown_remaining(ps, skill_id)
            bot.answer_callback_query(
                call.id, f"Кулдаун! Осталось: {remaining} сек.",
            )
            return

        dmg = sdata["damage"]
        pm_count = w.get("special_slot", []).count("Paper Man")
        pm_def = ITEM_DEFS["Paper Man"]
        buff_pct = min(pm_count * pm_def["buff_damage_pct"], pm_def["max_buff_pct"])
        pm_buff = int(dmg * buff_pct / 100)
        total = dmg + pm_buff

        lines = [f"💥 {player_name} использует «{sdata['name']}»!"]
        if sdata.get("has_reticule") and should_show_reticule(ps):
            lines.append("🎯 AOE Reticule — наведение на цель...")
        lines.append(f"⚔️ Урон: {total}")

        w["durability"] = max(0, w["durability"] - 10)
        if w["durability"] <= 0:
            lines.append("\n💔 Оружие сломалось!")
            lines.append("⚔️ Оружие остаётся в руках — 10 урона, без навыков, без бафов.")

        cooldown_sec = sdata.get("cooldown_seconds", 0)
        if cooldown_sec > 0:
            cd_expires = (datetime.now() + timedelta(seconds=cooldown_sec)).isoformat()
            ps.setdefault("skill_cooldowns", {})[skill_id] = cd_expires
            lines.append(f"\n⏳ Кулдаун: {cooldown_sec} сек.")

        save_game_state(state)
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "\n".join(lines))

        if cooldown_sec > 0:
            _schedule_cooldown_notification(
                call.message.chat.id, player_name, sdata["name"], cooldown_sec,
            )
    except Exception as e:
        bot.answer_callback_query(call.id, f"Ошибка: {e}")


@bot.callback_query_handler(func=lambda call: call.data == "basic_attack")
def cb_basic_attack(call):
    try:
        player_name = _resolve_player_name_from_callback(call)
        if not player_name:
            bot.answer_callback_query(call.id, "Персонаж не найден.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)
        tick_effects(ps, player_name)

        dmg = get_weapon_damage(ps)
        w = ps.get("weapon")

        lines = [f"⚔️ {player_name} наносит базовый удар!"]
        lines.append(f"Урон: {dmg}")

        if w:
            broken = w.get("durability", 100) <= 0
            if broken:
                lines.append("💔 Оружие сломано — фиксированный урон.")
                lines.append("⚔️ Оружие остаётся в руках персонажа.")
            else:
                w["durability"] = max(0, w["durability"] - 5)
                if w["durability"] <= 0:
                    lines.append("\n💔 Оружие сломалось!")
                    lines.append("⚔️ Оружие остаётся в руках — 10 урона, без навыков, без бафов.")

        save_game_state(state)
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "\n".join(lines))
    except Exception as e:
        bot.answer_callback_query(call.id, f"Ошибка: {e}")


@bot.callback_query_handler(func=lambda call: call.data == "add_paper_man")
def cb_add_paper_man(call):
    try:
        player_name = _resolve_player_name_from_callback(call)
        if not player_name:
            bot.answer_callback_query(call.id, "Персонаж не найден.")
            return

        state = load_game_state()
        ps = get_player_state(state, player_name)

        inv = ps.get("inventory", [])
        if "Paper Man" not in inv:
            bot.answer_callback_query(call.id, "Нет Paper Man в инвентаре!")
            return

        w = ps.get("weapon")
        if not w:
            bot.answer_callback_query(call.id, "Нет оружия!")
            return

        inv.remove("Paper Man")
        w.setdefault("special_slot", []).append("Paper Man")
        save_game_state(state)

        bot.answer_callback_query(call.id, "Paper Man добавлен!")

        markup = build_weapon_slot_markup(ps)
        bot.send_message(
            call.message.chat.id,
            f"✅ Paper Man добавлен в спец. слот!\n\n{format_buff_description(ps)}",
            reply_markup=markup,
        )
    except Exception as e:
        bot.answer_callback_query(call.id, f"Ошибка: {e}")


@bot.callback_query_handler(func=lambda call: call.data in ("no_weapon", "no_skills"))
def cb_noop(call):
    bot.answer_callback_query(call.id, "Действие недоступно.")


def _resolve_player_name_from_callback(call):
    username = call.from_user.username
    if not username:
        return None
    tag = f"@{username}"
    players = load_players()
    for ptag, pname in players:
        if ptag.lower() == tag.lower():
            return pname
    return None


# ==============================================================
#            КОМАНДА ПОМОЩИ
# ==============================================================

@bot.message_handler(commands=['help'])
def handle_help(message):
    text = (
        "📖 Команды бота:\n\n"
        "🎭 Сцены:\n"
        "/scene — сгенерировать сцены\n"
        "/refresh_players — сбросить пары\n"
        "/add @тег Имя — добавить персонажа\n"
        "/remove Имя — удалить персонажа\n"
        "\n⚔️ Игра:\n"
        "/status — статус персонажа\n"
        "/inventory — инвентарь\n"
        "/weapon — оружие и слот (автооткрытие)\n"
        "/equip Оружие — экипировать оружие\n"
        "/use Предмет — использовать предмет\n"
        "/slot_add — добавить Paper Man в слот\n"
        "/slot_remove — убрать Paper Man из слота\n"
        "/move Локация — переместиться\n"
        "/attack Имя — атаковать\n"
        "/skill навык — использовать навык оружия\n"
        "/repair — починить оружие\n"
        "/give Имя | Предмет — выдать предмет\n"
        "\n💡 Механики:\n"
        "• Ghost State Paper Man — призрачное состояние\n"
        "  (проход сквозь воду/сушу, скрытие AOE)\n"
        "• Paper Man в слоте — бафы к урону и скорости\n"
        "• Сломанное оружие (0%) — 10 урона, без навыков/бафов\n"
    )
    bot.send_message(message.chat.id, text)


# ========== Запуск ==========
print("[BOT] Бот запущен.")
bot.polling()
