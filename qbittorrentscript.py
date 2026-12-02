import os
import sys
import re
import time
import shutil
import logging
import qbittorrentapi
from dotenv import load_dotenv
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dashboard import start_dashboard, update_and_get_history

# Загружаем настройки из .env (файл ищется рядом с этим скриптом)
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))


# ================= НАСТРОЙКИ =================
QBIT_HOST = os.getenv('QBIT_HOST', 'localhost')
QBIT_PORT = int(os.getenv('QBIT_PORT', '8080'))
QBIT_USER = os.getenv('QBIT_USER', '')
QBIT_PASS = os.getenv('QBIT_PASS', '')

DRIVE_PATH = os.getenv('DRIVE_PATH', 'D:\\') #Ваш диск, на котором лежат торренты, нужен для определяния остатка свободного места

# Папка для резервного экспорта .torrent файлов при старте скрипта
EXPORT_DIR = os.getenv('EXPORT_DIR', 'D:\\torrentfiles')

# Порт веб-дашборда
DASHBOARD_PORT = int(os.getenv('DASHBOARD_PORT', '5050'))

def get_total_space_gb(path):
    total, used, free = shutil.disk_usage(path)
    return total / (1024**3)

MIN_FREE_SPACE_GB = get_total_space_gb(DRIVE_PATH)*0.05

# распределение по категориям
CAT_HYPE = 'hype'
CAT_RARE = 'rare'
CAT_BALLAST = 'ballast'
CAT_PERSONAL = 'personal'

# константы
DAYS_IN_SECONDS = 86400
RARE_SPEED_LIMIT = 100 * 1024       # 100 КБ/с
BALLAST_SPEED_LIMIT = 500 * 1024    # 0.5 МБ/с
HYPE_SPEED_LIMIT = 1500 * 1024      # 1.5 МБ/с

CHECK_INTERVAL_SECONDS = 900       # Интервал проверки — 15 минут (900 секунд)

# определение папки для логов (сохраняются в ту же директорию, где лежит скрипт)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(SCRIPT_DIR + "\\logs", 'qbit_auto.log')
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
# =============================================

#конфиг логирования
logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    encoding='utf-8'
)

#очищает имя файла от лишнего мусора
def sanitize_filename(name):
    """Очищает имя торрента от запрещённых в Windows символов для имени файла."""
    cleaned = re.sub(r'[<>:"/\\|?*]', '_', name).strip()
    # Ограничиваем длину имени файла, чтобы не упереться в лимит путей Windows (260 символов)
    return cleaned[:150]

#функция экспорта торрент файлов в EXPORT_DIR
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
            print(f"Не удалось экспортировать .torrent для '{t.name}': {e}")

    logging.info(f"Экспорт .torrent завершён. Новых файлов сохранено: {exported_count}.")
    print(f"Экспорт .torrent завершён. Новых файлов сохранено: {exported_count}.")

#получает диск, возвращает оставшееся в нём свободное место
def get_free_space_gb(path):
    total, used, free = shutil.disk_usage(path)
    return free / (1024**3)

#присваивает настройки согласно категории
def assign_settings(t,target_cat):
    try:
        if target_cat == CAT_RARE:                              #Редкие: Лимит раздачи 0.1МБС, суперсид включён
            t.set_upload_limit(limit=RARE_SPEED_LIMIT)
            if not t.super_seeding:
                t.set_super_seeding(enable=True)
        
        if target_cat == CAT_BALLAST:                           #Балласт: Лимит раздачи 0.5МБС, суперсид выключен
            t.set_upload_limit(limit=BALLAST_SPEED_LIMIT)
            if t.super_seeding:
                t.set_super_seeding(enable=False)

        if target_cat == CAT_HYPE:                              #Хайп: Лимит раздачи 1.5МБС, суперсид выключен
            t.set_upload_limit(limit=HYPE_SPEED_LIMIT)
            if t.super_seeding:
                t.set_super_seeding(enable=False)

        t.set_category(category=target_cat)

        print(f"Присуждение категории [{target_cat}] торренту {t.name}")
        logging.info(f"Присуждение категории [{target_cat}] торренту {t.name}")
        return True #обозначаем, что всё прошло успешно
    
    except Exception as er: #если ВДРУГ что-то пошло не так, то возвращаем ошибку
        print(f"Что-то пошло не так! Ошибка: {er}")
        logging.error(f"Что-то пошло не так! Ошибка: {er}")
        return False


# Основная функция: Личные торренты сохраняются, непопулярные торренты оптимизируются для сохранения и медленной отдачи, хайповые торренты толкаются вверх 
def process_torrents(qbt):
    now = int(time.time())
    torrents = qbt.torrents_info(status_filter='completed')

    for t in torrents:
        if t.num_complete < 0:
            continue

        age_days = (now - t.completion_on) / DAYS_IN_SECONDS    #считываем количество дней активности торрента
        seeders = t.num_complete                                #получаем количество сидов в рое
        leechers = t.num_incomplete                             #получаем количество личей в рое
        popularity = t.popularity                               #получаем популярность роя
        idle_hours = (now - t.last_activity) / 3600             #получаем сколько часов назад была последняя активность торрента
        old_cat = t.category                                    #получаем категорию
        new_cat = old_cat


        # 1. Категория «Личное»
        # если сидов меньше пяти, то включаем суперсид.
        if t.category == CAT_PERSONAL: 
            continue

        # 3. Категория «Хайп»
        #если новый и много личей или популярный и за последние 24 часа его качали, то присуждается категория "хайп" и включается лимит скорости для хайпа
        if ((age_days <= 7 and idle_hours <= 12) or (popularity > 10.0 and idle_hours <= 24)) and t.ratio > 0:
            new_cat = CAT_HYPE
        
        # 2. Категория «редкие»
        #если пиров меньше 5, присуждается категория "Редкое", включается суперсид и ставится лимит скорости раздачи 0.1МБС
        elif seeders <= 3: 
            new_cat = CAT_RARE

        # 4. Категория «Балласт»
        #остаточная категория
        else: 
            new_cat = CAT_BALLAST

        # 5. Смена категорий и выдача настроек
        # Если категория изменилась, то присваиваем новые настройки и переходим на следующий
        if old_cat != new_cat:
            print(f"Переход категорий! [{old_cat}] -> [{new_cat}]")
            assign_settings(t,new_cat)
            continue

        #7. Плановая чистка балластов
        #Удаление Балласта, отживает 21 день
        if age_days > 21 and t.ratio > 1.0 and new_cat == CAT_BALLAST: # если торрент отжил 21 день и набил рейтинг хотя бы 1, то удаляем его  
            logging.info(f"[Удаление по сроку: Балласт] {t.name}")
            print(f"[Удаление по сроку: Балласт] {t.name}")
            qbt.torrents_delete(delete_files=True, torrent_hashes=t.hash)

    # 8. Экстренная очистка при нехватке места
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
            if t.category != CAT_RARE: #проверка нужна, чтобы случайно не удалить редкие
                logging.info(f"[Очистка места] Удаляю ({t.category}): {t.name}")
                qbt.torrents_delete(delete_files=True, torrent_hashes=t.hash)
            time.sleep(5) #даём 5 секунд на удаление торрента
    transfer = qbt.transfer_info()
    alltime_ul = getattr(transfer, 'alltime_ul', 0) or sum(t.uploaded for t in torrents)
    update_and_get_history(alltime_ul)


# подключается к кубиту
def connect_qbit():
    qbt = qbittorrentapi.Client(
        host=QBIT_HOST,
        port=QBIT_PORT,
        username=QBIT_USER,
        password=QBIT_PASS
    )
    qbt.auth_log_in()
    return qbt


def main(stop_event=None):
    logging.info("Скрипт автоуправления торрентами запущен.")
    print("Скрипт автоуправления торрентами запущен.")
    if stop_event is not None:
        if stop_event.wait(5):
            return
    else:
        time.sleep(5)

    # Ждём первого успешного подключения к qBittorrent, чтобы выполнить разовый экспорт
    exported_on_startup = False
    while not exported_on_startup:
        if stop_event is not None and stop_event.is_set():
            logging.info("Получен сигнал остановки до подключения к qBittorrent.")
            return
        try:
            qbt = connect_qbit()
            export_torrent_files(qbt)
            exported_on_startup = True
        except Exception as e:
            logging.warning(f"Ожидание запуска qBittorrent для экспорта .torrent: {e}")
            if stop_event is not None:
                if stop_event.wait(30):
                    return
            else:
                time.sleep(30)
    
    # Запускаем дешборд
    start_dashboard(
    connect_func=connect_qbit,
    process_func=process_torrents,
    drive_path=DRIVE_PATH,
    min_free_gb=MIN_FREE_SPACE_GB,
    log_path=LOG_PATH,
    port=DASHBOARD_PORT
    )

    # Основной почасовой цикл
    while True:
        if stop_event is not None and stop_event.is_set():
            break
        try:
            qbt = connect_qbit()
            process_torrents(qbt)
        except Exception as e:
            logging.error(f"Ошибка в основном цикле: {e}")

        if stop_event is not None:
            if stop_event.wait(CHECK_INTERVAL_SECONDS):
                break
        else:
            time.sleep(CHECK_INTERVAL_SECONDS)

    logging.info("Скрипт автоуправления торрентами остановлен.")

if __name__ == '__main__':
    main()
