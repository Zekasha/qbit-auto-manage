import os
import json
import shutil
import threading
from datetime import datetime
from flask import Flask, render_template_string, redirect, url_for

app = Flask(__name__)
CONTEXT = {}

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta http-equiv="refresh" content="60">
    <title>qBit-AutoManager</title>
    <style>
        body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f1115; color: #e4e6eb; margin: 0; padding: 24px; }
        .container { max-width: 1080px; margin: 0 auto; }
        .header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 24px; }
        h1 { margin: 0; font-size: 22px; color: #fff; }
        .btn { background: linear-gradient(135deg, #2d88ff, #1b6ef3); color: #fff; border: none; padding: 10px 18px; border-radius: 8px; cursor: pointer; font-weight: 600; }
        .btn:hover { filter: brightness(1.1); }
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; margin-bottom: 24px; }
        .card { background: #181b20; border: 1px solid #282c34; border-radius: 12px; padding: 18px; }
        .card h3 { margin: 0 0 8px 0; font-size: 12px; text-transform: uppercase; color: #8b949e; }
        .card .num { font-size: 28px; font-weight: 700; margin-bottom: 6px; color: #fff; }
        .card .sub { font-size: 13px; color: #8b949e; }
        .hype { border-top: 3px solid #f85149; }
        .rare { border-top: 3px solid #d29922; }
        .ballast { border-top: 3px solid #58a6ff; }
        .personal { border-top: 3px solid #3fb950; }
        .box { background: #181b20; border: 1px solid #282c34; border-radius: 12px; padding: 20px; margin-bottom: 24px; }
        .bar-bg { background: #262a33; height: 12px; border-radius: 6px; overflow: hidden; margin: 12px 0 4px 0; }
        .bar-fill { background: linear-gradient(90deg, #2ea043, #3fb950); height: 100%; }
        .bar-warn { background: linear-gradient(90deg, #da3633, #f85149); }
        .legend { display: flex; gap: 24px; font-size: 13px; color: #8b949e; margin-top: 12px; justify-content: center; }
        .dot { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 7px; }
        .logs { background: #0a0c0e; border: 1px solid #282c34; border-radius: 12px; padding: 16px; font-family: Consolas, monospace; font-size: 12px; color: #adbac7; max-height: 250px; overflow-y: auto; white-space: pre-wrap; }
        #tooltip { position: fixed; display: none; background: rgba(15, 17, 21, 0.95); border: 1px solid #3c424d; border-radius: 8px; padding: 10px 14px; font-size: 13px; color: #fff; pointer-events: none; z-index: 100; }
    </style>
</head>
<body>
<div id="tooltip"></div>
<div class="container">
    <div class="header">
        <h1>qBit-AutoManager — Мониторинг</h1>
        <form action="/run-now" method="post" style="margin:0;">
            <button type="submit" class="btn">Запустить проверку сейчас</button>
        </form>
    </div>

    <div class="box">
        <div style="display:flex; justify-content:space-between; font-size: 14px;">
            <strong>Диск {{ drive }}</strong>
            <span>Свободно: <b style="color:#fff;">{{ free_gb }} ГБ</b> из {{ total_gb }} ГБ (порог: {{ min_free }} ГБ)</span>
        </div>
        <div class="bar-bg">
            <div class="bar-fill {{ 'bar-warn' if is_low else '' }}" style="width: {{ used_pct }}%;"></div>
        </div>
    </div>

    <div class="grid">
        {% for key, item in stats.items() %}
        <div class="card {{ key }}">
            <h3>{{ item.title }}</h3>
            <div class="num">{{ item.count }} шт.</div>
            <div class="sub">Размер: {{ item.size_gb }} ГБ</div>
            <div class="sub">Отдано: {{ item.uploaded_gb }} ГБ</div>
        </div>
        {% endfor %}
    </div>

    <div class="box">
        <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom: 14px;">
            <strong style="font-size: 15px;">Динамика отдачи (по дням и в сумме)</strong>
            <span style="font-size: 13px; color: #8b949e;">Всего: <b style="color: #3fb950;">{{ alltime_ul_gb }} ГБ</b></span>
        </div>
        {{ svg_chart | safe }}
        <div class="legend">
            <span><i class="dot" style="background:#2d88ff;"></i>За день (левая шкала, ГБ)</span>
            <span><i class="dot" style="background:#3fb950;"></i>В сумме (правая шкала, ГБ)</span>
        </div>
    </div>

    <h3 style="margin-bottom: 10px; color: #8b949e; font-size: 13px;">Последние события (qbit_auto.log)</h3>
    <div class="logs">{{ logs }}</div>
</div>

<script>
    const tip = document.getElementById('tooltip');
    document.querySelectorAll('.chart-zone').forEach(el => {
        el.addEventListener('mousemove', e => {
            tip.innerHTML = 'Дата: <b>' + el.dataset.date + '</b><br>' +
                            'За день: <b style="color:#58a6ff;">+' + el.dataset.daily + ' ГБ</b><br>' +
                            'Всего: <b style="color:#3fb950;">' + el.dataset.total + ' ГБ</b>';
            tip.style.display = 'block';
            tip.style.left = (e.clientX + 14) + 'px';
            tip.style.top = (e.clientY - 14) + 'px';
        });
        el.addEventListener('mouseleave', () => { tip.style.display = 'none'; });
    });
</script>
</body>
</html>"""


def build_svg_chart(labels, daily, totals):
    w, h = 1000, 300
    pad_l, pad_r, pad_t, pad_b = 55, 60, 28, 38
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    n = len(labels)
    if n == 0:
        return "<div style='color:#8b949e;'>Нет данных</div>"

    max_daily = max(max(daily), 1.0) * 1.15
    min_total = max(0.0, min(totals) * 0.92)
    max_total = max(max(totals), min_total + 1.0) * 1.03

    svg = [
        f'<svg viewBox="0 0 {w} {h}" style="width:100%; height:auto; display:block;">',
        '<defs>',
        '<linearGradient id="areaGrad" x1="0" y1="0" x2="0" y2="1">',
        '<stop offset="0%" stop-color="#3fb950" stop-opacity="0.3"/>',
        '<stop offset="100%" stop-color="#3fb950" stop-opacity="0.0"/>',
        '</linearGradient>',
        '<linearGradient id="barGrad" x1="0" y1="0" x2="0" y2="1">',
        '<stop offset="0%" stop-color="#4ea1ff" stop-opacity="0.9"/>',
        '<stop offset="100%" stop-color="#1b6ef3" stop-opacity="0.45"/>',
        '</linearGradient>',
        '</defs>'
    ]

    for i in range(5):
        ratio = i / 4
        y = pad_t + plot_h - ratio * plot_h
        dash = 'stroke-dasharray="4 4"' if i > 0 else ''
        svg.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" stroke="#282c34" stroke-width="1" {dash}/>')
        l_val = round(max_daily * ratio, 1)
        r_val = round(min_total + (max_total - min_total) * ratio, 1)
        svg.append(f'<text x="{pad_l - 10}" y="{y + 4:.1f}" fill="#58a6ff" font-size="11" text-anchor="end">{l_val}</text>')
        svg.append(f'<text x="{w - pad_r + 10}" y="{y + 4:.1f}" fill="#3fb950" font-size="11" text-anchor="start">{r_val}</text>')

    step_x = plot_w / max(n, 1)
    bar_w = min(42, step_x * 0.52)
    pts = []

    for i in range(n):
        cx = pad_l + step_x * i + step_x / 2
        ty = pad_t + plot_h - ((totals[i] - min_total) / (max_total - min_total)) * plot_h
        pts.append((cx, ty))

    if len(pts) > 1:
        by = pad_t + plot_h
        poly = f"{pts[0][0]:.1f},{by:.1f} " + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts) + f" {pts[-1][0]:.1f},{by:.1f}"
        svg.append(f'<polygon points="{poly}" fill="url(#areaGrad)"/>')

    for i in range(n):
        cx = pad_l + step_x * i + step_x / 2
        bh = (daily[i] / max_daily) * plot_h
        by = pad_t + plot_h - bh
        bx = cx - bar_w / 2
        svg.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" fill="url(#barGrad)" rx="5"/>')
        if daily[i] > 0:
            svg.append(f'<text x="{cx:.1f}" y="{by - 6:.1f}" fill="#79c0ff" font-size="11" text-anchor="middle">+{daily[i]}</text>')
        svg.append(f'<text x="{cx:.1f}" y="{h - 12}" fill="#8b949e" font-size="11" text-anchor="middle">{labels[i]}</text>')

    if len(pts) > 1:
        line_str = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        svg.append(f'<polyline fill="none" stroke="#3fb950" stroke-width="3" points="{line_str}"/>')

    for i, (x, y) in enumerate(pts):
        svg.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" fill="#3fb950" stroke="#181b20" stroke-width="2"/>')
        zx = pad_l + step_x * i
        svg.append(
            f'<rect class="chart-zone" x="{zx:.1f}" y="{pad_t}" width="{step_x:.1f}" height="{plot_h}" '
            f'fill="transparent" data-date="{labels[i]}" data-daily="{daily[i]}" data-total="{totals[i]}"/>'
        )

    svg.append('</svg>')
    return "".join(svg)


def update_and_get_history(alltime_ul_bytes):
    history_path = os.path.join(os.path.dirname(CONTEXT['log_path']), 'stats_history.json')
    history = {}
    if os.path.exists(history_path):
        try:
            with open(history_path, 'r', encoding='utf-8') as f:
                history = json.load(f)
        except Exception:
            history = {}

    today = datetime.now().strftime('%Y-%m-%d')
    history[today] = max(history.get(today, 0), alltime_ul_bytes)

    with open(history_path, 'w', encoding='utf-8') as f:
        json.dump(history, f, indent=2)

    all_dates = sorted(history.keys())
    sorted_dates = all_dates[-14:]
    labels, daily_gb, total_gb = [], [], []

    for d in sorted_dates:
        idx = all_dates.index(d)
        cur_b = history[d]
        prev_b = history[all_dates[idx - 1]] if idx > 0 else cur_b
        diff_b = max(0, cur_b - prev_b)
        labels.append(datetime.strptime(d, '%Y-%m-%d').strftime('%d.%m'))
        daily_gb.append(round(diff_b / (1024 ** 3), 2))
        total_gb.append(round(cur_b / (1024 ** 3), 2))

    return labels, daily_gb, total_gb


@app.route('/')
def index():
    qbt = CONTEXT['connect_qbit']()          # ← вызываем функцию подключения
    torrents = qbt.torrents_info()
    transfer = qbt.transfer_info()
    alltime_ul = getattr(transfer, 'alltime_ul', 0) or sum(t.uploaded for t in torrents)

    labels, daily_gb, total_gb_list = update_and_get_history(alltime_ul)
    svg_chart = build_svg_chart(labels, daily_gb, total_gb_list)

    stats = {
        'hype': {'title': 'Хайп (Hype)', 'count': 0, 'size': 0, 'uploaded': 0},
        'rare': {'title': 'Редкие (Rare)', 'count': 0, 'size': 0, 'uploaded': 0},
        'ballast': {'title': 'Балласт (Ballast)', 'count': 0, 'size': 0, 'uploaded': 0},
        'personal': {'title': 'Личное (Personal)', 'count': 0, 'size': 0, 'uploaded': 0},
    }

    for t in torrents:
        cat = t.category if t.category in stats else 'ballast'
        stats[cat]['count'] += 1
        stats[cat]['size'] += t.size
        stats[cat]['uploaded'] += t.uploaded

    for s in stats.values():
        s['size_gb'] = round(s['size'] / (1024 ** 3), 2)
        s['uploaded_gb'] = round(s['uploaded'] / (1024 ** 3), 2)

    total, used, free = shutil.disk_usage(CONTEXT['drive_path'])
    total_gb = round(total / (1024 ** 3), 1)
    free_gb = round(free / (1024 ** 3), 1)
    used_pct = round((used / total) * 100, 1)
    min_free = round(CONTEXT['min_free_gb'], 1)

    log_text = "Лог-файл пока пуст."
    if os.path.exists(CONTEXT['log_path']):
        with open(CONTEXT['log_path'], 'r', encoding='utf-8') as f:
            log_text = "".join(f.readlines()[-30:])

    return render_template_string(
        HTML_TEMPLATE,
        stats=stats,
        drive=CONTEXT['drive_path'],
        total_gb=total_gb,
        free_gb=free_gb,
        used_pct=used_pct,
        min_free=min_free,
        is_low=(free_gb < min_free),
        alltime_ul_gb=round(alltime_ul / (1024 ** 3), 2),
        svg_chart=svg_chart,
        logs=log_text
    )


@app.route('/run-now', methods=['POST'])
def run_now():
    qbt = CONTEXT['connect_qbit']()
    CONTEXT['process_torrents'](qbt)         # ← передаём клиент, если функция его ждёт
    return redirect(url_for('index'))


def start_dashboard(connect_func, process_func, drive_path, min_free_gb, log_path, port=5050):
    CONTEXT['connect_qbit'] = connect_func
    CONTEXT['process_torrents'] = process_func
    CONTEXT['drive_path'] = drive_path
    CONTEXT['min_free_gb'] = min_free_gb
    CONTEXT['log_path'] = log_path

    thread = threading.Thread(
        target=lambda: app.run(host='127.0.0.1', port=port, debug=False, use_reloader=False, threaded=True),
        daemon=True
    )
    thread.start()