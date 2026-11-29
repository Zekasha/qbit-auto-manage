import os
import re
import time
import shutil
import logging
import qbittorrentapi

# ================= НАСТРОЙКИ =================
QBIT_HOST = 'localhost'
QBIT_PORT = 8080
QBIT_USER = 'secret'
QBIT_PASS = 'secret'

DRIVE_PATH = 'D:\\'
MIN_FREE_SPACE_GB = 60

# Папка для резервного экспорта .torrent файлов при старте скрипта
EXPORT_DIR = r'D:\torrentfiles'

# распределение по категориям
CAT_HYPE = 'hype'
CAT_GOLD = 'gold'
CAT_BALLAST = 'ballast'
CAT_PERSONAL = 'personal'

# константы
DAYS_IN_SECONDS = 86400
MAX_GOLD_SIZE = 15 * 1024**3        # 15 ГБ
GOLDENS_SPEED_LIMIT = 100 * 1024    # 100 КБ/с
BALLAST_SPEED_LIMIT = 500 * 1024    # 0.5 МБ/с
HYPE_SPEED_LIMIT = 1500 * 1024      # 1.5 МБ/с

CHECK_INTERVAL_SECONDS = 3600       # Интервал проверки — 1 час (3600 секунд)

# определение папки для логов
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(SCRIPT_DIR, 'qbit_auto.log')
# =============================================

logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    encoding='utf-8'
)

def sanitize_filename(name):
    """Очищает имя торрента от запрещённых в Windows символов для имени файла."""
    cleaned = re.sub(r'[<>:"/\\|?*]', '_', name).strip()
    # Ограничиваем длину имени файла, чтобы не упереться в лимит путей Windows (260 символов)
    return cleaned[:150]


def export_torrent_files(qbt):
    """Единожды при старте сохраняет все .torrent файлы в EXPORT_DIR, если их там ещё нет."""
    os.makedirs(EXPORT_DIR, exist_ok=True)
    all_torrents = qbt.torrents_info()
    exported_count = 0

    for t in all_torrents:
        safe_name = sanitize_filename(t.name)
        # Добавляем первые 8 символов хеша, чтобы избежать коллизий у торрентов с одинаковым названием
        filename = f"{safe_name} [{t.hash[:8]}].torrent"
        filepath = os.path.join(EXPORT_DIR, filename)

        if os.path.exists(filepath):
            continue

        try:
            torrent_bytes = qbt.torrents_export(torrent_hash=t.hash)
            with open(filepath, 'wb') as f:
                f.write(torrent_bytes)
            exported_count += 1
        except Exception as e:
            logging.warning(f"Не удалось экспортировать .torrent для '{t.name}': {e}")

    logging.info(f"Экспорт .torrent завершён. Новых файлов сохранено: {exported_count}.")


def get_free_space_gb(path):
    total, used, free = shutil.disk_usage(path)
    return free / (1024**3)


# Основная функция: Личные торренты сохраняются, непопулярные торренты оптимизируются для сохранения и медленной отдачи, хайповые торренты толкаются вверх 
def process_torrents(qbt):
    now = int(time.time())
    torrents = qbt.torrents_info(status_filter='completed')

    for t in torrents:
        if t.num_complete < 0:
            continue

        age_days = (now - t.completion_on) / DAYS_IN_SECONDS
        seeds = t.num_complete
        leechers = t.num_incomplete
        popularity = t.popularity
        idle_hours = (now - t.last_activity) / 3600

        # 1. Категория «Личное»
        # если сидов меньше трёх, то включаем суперсид.
        if t.category == CAT_PERSONAL: 
            if seeds <= 2 and not t.super_seeding:
                t.set_super_seeding(enable=True)
            elif seeds > 2 and t.super_seeding:
                t.set_super_seeding(enable=False)
            continue

        # 2. Категория «Золотой фонд»
        #если сидов меньше трёх и размер торрента меньше MAX_GOLD_SIZE, присуждается категория "Золотой фонд", включается суперсид и ставится лимит раздачи для голды
        if seeds <= 2 and t.size <= MAX_GOLD_SIZE: 
            if t.category != CAT_GOLD:
                t.set_category(category=CAT_GOLD)
                logging.info(f"[Присуждение категории \"Золотой фонд\"] {t.name}")
            if not t.super_seeding:
                t.set_super_seeding(enable=True)
            t.set_upload_limit(limit=GOLDENS_SPEED_LIMIT)
            t.top_priority()
            continue

        # 3. Категория «Хайп»
        #если новый и много личей или популярный и за последние 24 часа чёто качали, то присуждается категория "хайп", включается лимит скорости для хайпа и толкается вверх
        if (age_days <= 7 and leechers >= 5) or (popularity > 10.0 and idle_hours <= 24):
            if t.category != CAT_HYPE:
                t.set_category(category=CAT_HYPE)
                logging.info(f"[Присуждение категории \"Хайп\"] {t.name}")
            if t.super_seeding:
                t.set_super_seeding(enable=False)
            t.set_upload_limit(limit=HYPE_SPEED_LIMIT)
            t.top_priority()
            continue

        # 4. Плановое удаление «Хайпа» (> 7 дней)
        #если хайп отжил больше 7 дней и набил рейтинг хотя бы 1, то удаляется 
        if t.category == CAT_HYPE and age_days > 7 and t.ratio > 1.0: 
            logging.info(f"[Удаление по сроку: Хайп] {t.name}")
            qbt.torrents_delete(delete_files=True, torrent_hashes=t.hash)
            continue

        # 5. Категория «Балласт»
        #остаточная категория, ставится лимит на раздачу 0.5мбс и кидается в низ приоритета
        if t.category != CAT_BALLAST: 
            t.set_category(category=CAT_BALLAST)
            logging.info(f"[Присуждение категории \"Балласт\"] {t.name}")
        if t.super_seeding:
            t.set_super_seeding(enable=False)
        t.set_upload_limit(limit=BALLAST_SPEED_LIMIT)
        t.bottom_priority() 

        if age_days > 21 and t.ratio > 1.0: # если торрент отжил 21 день и набил рейтинг хотя бы 1, то удаляем его  
            logging.info(f"[Удаление по сроку: Балласт] {t.name}")
            qbt.torrents_delete(delete_files=True, torrent_hashes=t.hash)

    # 6. Экстренная очистка при нехватке места
    free_gb = get_free_space_gb(DRIVE_PATH)
    if free_gb < MIN_FREE_SPACE_GB:
        logging.warning(f"Мало места ({free_gb:.1f} ГБ). Запуск очистки...")
        remaining = qbt.torrents_info(status_filter='completed')
        candidates = [
            t for t in remaining
            if t.category in (CAT_BALLAST, CAT_HYPE)
        ]
        candidates.sort(key=lambda x: (0 if x.category == CAT_BALLAST else 1, x.completion_on))

        for t in candidates:
            if get_free_space_gb(DRIVE_PATH) >= MIN_FREE_SPACE_GB:
                break
            logging.info(f"[Очистка места] Удаляю ({t.category}): {t.name}")
            qbt.torrents_delete(delete_files=True, torrent_hashes=t.hash)
            time.sleep(1)


def connect_qbit():
    qbt = qbittorrentapi.Client(
        host=QBIT_HOST,
        port=QBIT_PORT,
        username=QBIT_USER,
        password=QBIT_PASS
    )
    qbt.auth_log_in()
    return qbt


def main():
    logging.info("Скрипт автоуправления торрентами запущен.")
    time.sleep(5)

    # Ждём первого успешного подключения к qBittorrent, чтобы выполнить разовый экспорт
    exported_on_startup = False
    while not exported_on_startup:
        try:
            qbt = connect_qbit()
            export_torrent_files(qbt)
            exported_on_startup = True
        except Exception as e:
            logging.warning(f"Ожидание запуска qBittorrent для экспорта .torrent: {e}")
            time.sleep(30)

    # Основной почасовой цикл
    while True:
        try:
            qbt = connect_qbit()
            process_torrents(qbt)
        except Exception as e:
            logging.error(f"Ошибка в основном цикле: {e}")

        time.sleep(CHECK_INTERVAL_SECONDS)


if __name__ == '__main__':
    main()
