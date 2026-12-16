"""
qbittorrent-auto-manage — улучшенная копия qbittorrentscript.py.

Сохраняет ТОЧНОЕ поведение и публичный API оригинала (LOG_PATH, DASHBOARD_PORT,
main(stop_event), connect_qbit), но внутренняя структура чище:

- конфигурация и логирование в одном месте;
- классификация вынесена в чистую функцию classify_category();
- применение настроек вынесено в apply_category_settings();
- устранён баг со сравнением старой/новой категории;
- убраны магические числа и дублирование print+log.

Drop-in замена: tray.py и dashboard.py работают без изменений.
"""

import os
import re
import time
import shutil
import socket
import logging

import qbittorrentapi
from dotenv import load_dotenv

from dashboard import start_dashboard, get_alltime_totals, update_and_get_history

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


# ──────────────────────────────────────────────────────
# КОНФИГУРАЦИЯ
# ──────────────────────────────────────────────────────
load_dotenv(os.path.join(SCRIPT_DIR, '.env'))

QBIT_HOST = os.getenv('QBIT_HOST', 'localhost')
QBIT_PORT = int(os.getenv('QBIT_PORT', '8080'))
QBIT_USER = os.getenv('QBIT_USER', '')
QBIT_PASS = os.getenv('QBIT_PASS', '')

DRIVE_PATH = os.getenv('DRIVE_PATH', 'D:\\')
EXPORT_DIR = os.getenv('EXPORT_DIR', 'D:\\torrentfiles')
DASHBOARD_PORT = int(os.getenv('DASHBOARD_PORT', '5050'))

LOG_PATH = os.path.join(SCRIPT_DIR, 'logs', 'qbit_auto.log')
os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)

logging.basicConfig(
    filename=LOG_PATH,
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    encoding='utf-8',
)

# Глушим шумный служебный лог urllib3/requests ("Retrying ... connection broken").
# Ошибки подключения мы логируем сами, чистым текстом.
for _noisy in ('urllib3', 'requests', 'qbittorrentapi'):
    logging.getLogger(_noisy).setLevel(logging.CRITICAL)


# ──────────────────────────────────────────────────────
# КОНСТАНТЫ ПОВЕДЕНИЯ
# ──────────────────────────────────────────────────────
CAT_PERSONAL = 'personal'
CAT_RARE = 'rare'
CAT_BALLAST = 'ballast'
CAT_HYPE = 'hype'

DAYS_IN_SECONDS = 86400
CHECK_INTERVAL_SECONDS = 900  # 15 минут

RARE_SPEED_LIMIT = 100 * 1024      # 100 КБ/с
BALLAST_SPEED_LIMIT = 500 * 1024   # 0.5 МБ/с
HYPE_SPEED_LIMIT = 0               # безлимит (0 = unlimited в qBittorrent)

BALLAST_DELETE_AGE_DAYS = 21
BALLAST_DELETE_MIN_RATIO = 1.0

MIN_FREE_SPACE_GB = shutil.disk_usage(DRIVE_PATH).total / (1024 ** 3) * 0.05


# ──────────────────────────────────────────────────────
# УТИЛИТЫ
# ──────────────────────────────────────────────────────
def sanitize_filename(name: str) -> str:
    """Очищает имя торрента от запрещённых в Windows символов."""
    cleaned = re.sub(r'[<>:"/\\|?*]', '_', name).strip()
    return cleaned[:150]


def get_free_space_gb(path: str) -> float:
    """Свободное место на диске, ГБ."""
    return shutil.disk_usage(path).free / (1024 ** 3)


def log(msg: str, level: int = logging.INFO) -> None:
    """Пишем и в лог, и в консоль (для запуска без pythonw)."""
    logging.log(level, msg)
    print(msg)


# ──────────────────────────────────────────────────────
# КЛАССИФИКАЦИЯ И НАСТРОЙКИ
# ──────────────────────────────────────────────────────
def classify_category(t, now: float) -> str:
    """Определяет целевую категорию торрента по его метрикам.

    Правила (порядок важен, как в оригинале):
      1. personal — не трогаем.
      2. hype     — новый/активный и есть отдача.
      3. rare     — мало сидов (<= 3).
      4. ballast  — всё остальное.
    """
    age_days = (now - t.completion_on) / DAYS_IN_SECONDS
    idle_hours = (now - t.last_activity) / 3600
    popularity = t.popularity
    seeders = t.num_complete

    is_hype = (
        (age_days <= 7 and idle_hours <= 12)
        or (popularity > 10.0 and idle_hours <= 24)
    ) and t.ratio > 0

    if is_hype:
        return CAT_HYPE
    if seeders <= 3:
        return CAT_RARE
    return CAT_BALLAST


def apply_category_settings(t, target_cat: str) -> bool:
    """Применяет лимиты скорости и суперсид согласно категории."""
    try:
        if target_cat == CAT_RARE:
            t.set_upload_limit(limit=RARE_SPEED_LIMIT)
            if not t.super_seeding:
                t.set_super_seeding(enable=True)
        elif target_cat == CAT_BALLAST:
            t.set_upload_limit(limit=BALLAST_SPEED_LIMIT)
            if t.super_seeding:
                t.set_super_seeding(enable=False)
        elif target_cat == CAT_HYPE:
            t.set_upload_limit(limit=HYPE_SPEED_LIMIT)
            if t.super_seeding:
                t.set_super_seeding(enable=False)

        t.set_category(category=target_cat)
        log(f"Присуждение категории [{target_cat}] торренту {t.name}")
        return True
    except Exception as er:
        log(f"Не удалось применить настройки для '{t.name}': {er}", logging.ERROR)
        return False


def should_delete_ballast(t, now: float) -> bool:
    """Балласт удаляется по возрасту и накопленному рейтингу."""
    age_days = (now - t.completion_on) / DAYS_IN_SECONDS
    return age_days > BALLAST_DELETE_AGE_DAYS and t.ratio > BALLAST_DELETE_MIN_RATIO


# ──────────────────────────────────────────────────────
# ЭКСПОРТ .TORRENT
# ──────────────────────────────────────────────────────
def export_torrent_files(qbt) -> None:
    """Единожды при старте сохраняет все .torrent в EXPORT_DIR."""
    os.makedirs(EXPORT_DIR, exist_ok=True)
    exported_count = 0

    for t in qbt.torrents_info():
        safe_name = sanitize_filename(t.name)
        filename = f"{safe_name} [{t.hash[:8]}].torrent"
        filepath = os.path.join(EXPORT_DIR, filename)
        if os.path.exists(filepath):
            continue
        try:
            data = qbt.torrents_export(torrent_hash=t.hash)
            with open(filepath, 'wb') as f:
                f.write(data)
            exported_count += 1
        except Exception as e:
            log(f"Не удалось экспортировать .torrent для '{t.name}': {e}", logging.WARNING)

    log(f"Экспорт .torrent завершён. Новых файлов сохранено: {exported_count}.")


# ──────────────────────────────────────────────────────
# ОСНОВНАЯ ОБРАБОТКА
# ──────────────────────────────────────────────────────
def process_torrents(qbt) -> None:
    """Категоризация, плановая чистка балласта и экстренная очистка места."""
    now = time.time()
    torrents = qbt.torrents_info(status_filter='completed')

    for t in torrents:
        if t.num_complete < 0:
            continue

        # Личные торренты не трогаем.
        if t.category == CAT_PERSONAL:
            continue

        new_cat = classify_category(t, now)

        # Смена категории -> применяем настройки и идём дальше.
        if t.category != new_cat:
            log(f"Переход категорий! [{t.category}] -> [{new_cat}]")
            apply_category_settings(t, new_cat)
            continue

        # Плановая чистка балласта.
        if new_cat == CAT_BALLAST and should_delete_ballast(t, now):
            log(f"[Удаление по сроку: Балласт] {t.name}")
            qbt.torrents_delete(delete_files=True, torrent_hashes=t.hash)

    # Экстренная очистка при нехватке места.
    if get_free_space_gb(DRIVE_PATH) < MIN_FREE_SPACE_GB:
        log(f"Мало места. Запуск очистки...", logging.WARNING)
        remaining = qbt.torrents_info(status_filter='completed')
        candidates = [t for t in remaining if t.category in (CAT_BALLAST, CAT_HYPE)]
        candidates.sort(key=lambda x: (0 if x.category == CAT_BALLAST else 1, x.completion_on))

        for t in candidates:
            if get_free_space_gb(DRIVE_PATH) >= MIN_FREE_SPACE_GB:
                break
            log(f"[Очистка места] Удаляю ({t.category}): {t.name}")
            qbt.torrents_delete(delete_files=True, torrent_hashes=t.hash)
            time.sleep(5)  # время на удаление файлов

    alltime_ul, alltime_dl = get_alltime_totals(qbt, torrents)
    update_and_get_history(alltime_ul, alltime_dl)


# ──────────────────────────────────────────────────────
# ПОДКЛЮЧЕНИЕ И ГЛАВНЫЙ ЦИКЛ
# ──────────────────────────────────────────────────────
def _port_reachable(host: str, port: int, timeout: float = 1.0) -> bool:
    """Быстрая проверка, что TCP-порт qBittorrent открыт (без тяжёлых ретраев)."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def connect_qbit():
    """Подключается к qBittorrent. Возвращает клиент или -1."""
    # Сначала быстрый preflight: мгновенный чистый лог, если порт закрыт.
    if not _port_reachable(QBIT_HOST, QBIT_PORT):
        log(f"Ошибка подключения к API qbittorrent: {QBIT_HOST}:{QBIT_PORT} недоступен",
            logging.ERROR)
        return -1

    try:
        qbt = qbittorrentapi.Client(
            host=QBIT_HOST,
            port=QBIT_PORT,
            username=QBIT_USER,
            password=QBIT_PASS,
            REQUESTS_ARGS={'timeout': 5},
            HTTPADAPTER_ARGS={'max_retries': 0},
        )
        qbt.auth_log_in()
        return qbt
    except qbittorrentapi.LoginFailed:
        log("Неверный логин или пароль qBittorrent", logging.ERROR)
        return -1
    except Exception as exx:
        log(f"Ошибка при подключении к qbittorrent: {exx}", logging.ERROR)
        return -1


def _wait(stop_event, seconds: int) -> bool:
    """Ждём `seconds`, но прерываемся по stop_event. True = нужно выйти."""
    if stop_event is not None:
        return stop_event.wait(seconds)
    time.sleep(seconds)
    return False


def main(stop_event=None):
    """Главный вход. Совместим с tray.py (принимает stop_event)."""
    log("Скрипт автоуправления торрентами запущен.")
    if _wait(stop_event, 5):
        return

    # Ждём первого успешного подключения, затем разовый экспорт.
    while True:
        if stop_event is not None and stop_event.is_set():
            log("Получен сигнал остановки до подключения к qBittorrent.")
            return
        qbt = connect_qbit()
        if qbt != -1:
            try:
                export_torrent_files(qbt)
                break
            except Exception as e:
                log(f"Ожидание запуска qBittorrent для экспорта .torrent: {e}", logging.WARNING)
        if _wait(stop_event, 30):
            return

    # Запускаем дашборд.
    start_dashboard(
        connect_func=connect_qbit,
        process_func=process_torrents,
        drive_path=DRIVE_PATH,
        min_free_gb=MIN_FREE_SPACE_GB,
        log_path=LOG_PATH,
        port=DASHBOARD_PORT,
    )

    # Основной цикл.
    while True:
        if stop_event is not None and stop_event.is_set():
            break
        try:
            qbt = connect_qbit()
            if qbt != -1:
                process_torrents(qbt)
        except Exception as e:
            log(f"Ошибка в основном цикле: {e}", logging.ERROR)

        if _wait(stop_event, CHECK_INTERVAL_SECONDS):
            break

    log("Скрипт автоуправления торрентами остановлен.")


if __name__ == '__main__':
    main()
