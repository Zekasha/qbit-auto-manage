"""Трей-лаунчер qBit-AutoManager.

Запускает основной скрипт в фоне и показывает иконку в системном трее.
Консольного окна нет: запускать через pythonw.exe (см. qBit-AutoManager.lnk).
"""

import ctypes
import logging
import os
import sys
import threading
import webbrowser

import pystray
from PIL import Image, ImageDraw

APP_NAME = 'qBit-AutoManager'
MUTEX_NAME = 'Local\\qbit-automanager-single-instance'

stop_event = threading.Event()
_worker = None


def _show_error(message):
    """Показать ошибку, даже если консоли нет."""
    try:
        ctypes.windll.user32.MessageBoxW(0, message, APP_NAME, 0x10)
    except Exception:
        pass


try:
    import qbittorrentscript as app
except Exception as exc:  # например, не установлены зависимости
    logging.basicConfig(level=logging.ERROR)
    logging.exception('Не удалось загрузить qbittorrentscript')
    _show_error(
        'Не удалось запустить qBit-AutoManager:\n'
        f'{exc}\n\n'
        'Запустите setup.bat, чтобы установить зависимости.'
    )
    sys.exit(1)


def create_icon_image(size=64):
    """Синяя круглая иконка со стрелкой вверх (отдача)."""
    image = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((2, 2, size - 2, size - 2), fill=(45, 136, 255, 255))
    draw.polygon(
        [
            (size // 2, int(size * 0.20)),
            (int(size * 0.78), int(size * 0.60)),
            (int(size * 0.61), int(size * 0.60)),
            (int(size * 0.61), int(size * 0.82)),
            (int(size * 0.39), int(size * 0.82)),
            (int(size * 0.39), int(size * 0.60)),
            (int(size * 0.22), int(size * 0.60)),
        ],
        fill=(255, 255, 255, 255),
    )
    return image


def open_dashboard(icon=None, item=None):
    webbrowser.open(f'http://127.0.0.1:{app.DASHBOARD_PORT}/')


def open_logs(icon=None, item=None):
    logs_dir = os.path.dirname(app.LOG_PATH)
    if os.path.isdir(logs_dir):
        os.startfile(logs_dir)
    else:
        logging.warning('Папка логов не найдена: %s', logs_dir)


def run_worker(icon):
    global _worker
    try:
        app.main(stop_event)
    except Exception:
        logging.exception('Критическая ошибка в основном цикле')
        try:
            icon.notify('Произошла ошибка. Подробности в папке logs.', APP_NAME)
        except Exception:
            pass
    finally:
        stop_event.set()
        try:
            icon.stop()
        except Exception:
            pass


def quit_app(icon, item):
    logging.info('Остановка по команде из трея.')
    stop_event.set()
    icon.stop()


def setup(icon):
    global _worker
    icon.visible = True
    _worker = threading.Thread(target=run_worker, args=(icon,), daemon=True)
    _worker.start()
    try:
        icon.notify('Мониторинг запущен', APP_NAME)
    except Exception:
        pass


def main():
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        _show_error('qBit-AutoManager уже запущен.\n'
                    f'Дашборд: http://127.0.0.1:{app.DASHBOARD_PORT}/')
        return

    menu = pystray.Menu(
        pystray.MenuItem('Открыть дашборд', open_dashboard, default=True),
        pystray.MenuItem('Открыть папку с логами', open_logs),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem('Выход', quit_app),
    )
    icon = pystray.Icon('qbit-automanager', create_icon_image(), APP_NAME, menu)
    icon.run(setup=setup)

    # Даём рабочему потоку шанс завершить текущую операцию.
    if _worker is not None and _worker.is_alive():
        _worker.join(timeout=5)
    _ = mutex  # держим хэндл мьютекса до выхода


if __name__ == '__main__':
    main()
