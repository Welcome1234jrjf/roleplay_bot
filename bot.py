import telebot
import json
import random
import os
from datetime import datetime, timedelta

TOKEN = '7647103392:AAHpBrH64oLebAfZ8vgovS6lwtjqES4iZeU'
bot = telebot.TeleBot(TOKEN)

PLAYERS_FILE = 'players.txt'
USED_PAIRS_FILE = 'used_pairs.json'
SITUATIONS_FILE = 'situations.txt'
LOCATIONS_FILE = 'locations.txt'

# ========== Загрузка данных ==========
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

# ========== Очистка каждые 24 часа ==========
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

# ========== Команда /scene ==========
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

# ========== Форматирование сцены ==========
def format_scene(people, tags_dict, trio=False):
    location = load_random_line(LOCATIONS_FILE)
    situation = load_random_line(SITUATIONS_FILE)
    formatted_people = " и ".join(f"{tags_dict.get(p, '')} {p}" for p in people)
    return f"🔺 {formatted_people}\n📍 {location}\n🎲 {situation}"

# ========== Команда /refresh_players ==========
@bot.message_handler(commands=['refresh_players'])
def handle_refresh_players(message):
    save_used_pairs([])
    bot.send_message(message.chat.id, "🔁 Все использованные пары сброшены.")

# ========== Команда /add ==========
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
    except:
        bot.send_message(message.chat.id, "❗ Используй формат: /add @тег Имя Фамилия")

# ========== Команда /remove ==========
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

# ========== Запуск ==========
print("[BOT] Бот запущен.")
bot.polling()
