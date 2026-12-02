#!/usr/bin/python3
"""Private, local, read-only desktop system monitor."""
import concurrent.futures
import datetime
import fcntl
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
os.umask(0o077)


def cpu_sample():
    values = list(map(int, Path('/proc/stat').read_text().splitlines()[0].split()[1:]))
    return sum(values[:8]), values[3] + values[4]


def resources(previous=None):
    current = cpu_sample()
    delta = current[0] - previous[0] if previous else 0
    cpu = 100 * (1 - (current[1] - previous[1]) / delta) if delta > 0 else None
    mem = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        key, value = line.split(':', 1)
        mem[key] = int(value.split()[0]) * 1024
    disk = shutil.disk_usage(Path.home())
    return dict(cpu=cpu, memory_used=mem['MemTotal'] - mem['MemAvailable'],
                memory_total=mem['MemTotal'], disk_used=disk.used,
                disk_total=disk.total, disk_free=disk.free), current


def service_failures(user=False):
    command = ['systemctl'] + (['--user'] if user else [])
    result = subprocess.run(command + ['--failed', '--no-legend', '--plain', '--no-pager'],
                            capture_output=True, text=True, timeout=5)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Service query failed')
    return [line.split()[0] for line in result.stdout.splitlines() if line.strip()]


def diagnostics():
    result = {}
    for scope in ('system', 'user'):
        try:
            result[scope] = service_failures(scope == 'user')
        except Exception as exc:
            result[scope] = ['Unavailable: ' + str(exc)]
    try:
        db = Path.home() / '.codex/logs_2.sqlite'
        with sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=2) as conn:
            result['logs'] = list(conn.execute(
                "SELECT level,target,count(*),max(ts) FROM logs "
                "WHERE level IN ('ERROR','WARN') AND ts >= strftime('%s','now')-86400 "
                'GROUP BY level,target ORDER BY max(ts) DESC'))
    except Exception as exc:
        result['log_error'] = str(exc)
    result['checked'] = datetime.datetime.now().isoformat(timespec='seconds')
    return result


def gib(value):
    return f'{value / 1024 ** 3:.1f} GiB'


def main():
    if '--check' in sys.argv:
        snapshot, _ = resources()
        print(json.dumps(dict(resources=snapshot, diagnostics=diagnostics()), indent=2))
        return
    import gi
    gi.require_version('Gtk', '3.0')
    from gi.repository import Gtk, GLib, Gdk
    lock = (ROOT / 'monitor.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('System monitor is already running.')
        return
    window = Gtk.Window(title='ARC · System Monitor')
    window.set_default_size(490, 540)
    window.set_keep_above(True)
    window.set_border_width(18)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    window.add(box)
    heading = Gtk.Label(label='SYSTEM MONITOR', xalign=0)
    box.pack_start(heading, False, False, 0)
    subtitle = Gtk.Label(label=f'{os.uname().nodename} · local read-only metrics', xalign=0)
    box.pack_start(subtitle, False, False, 0)
    meters = {}
    for title in ('CPU', 'Memory', 'Home disk'):
        bar = Gtk.ProgressBar(show_text=True)
        meters[title] = bar
        box.pack_start(bar, False, False, 0)
    above = Gtk.CheckButton(label='Keep above other windows (desktop permitting)')
    above.set_active(True)
    above.connect('toggled', lambda item: window.set_keep_above(item.get_active()))
    box.pack_start(above, False, False, 0)
    text = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    scroller = Gtk.ScrolledWindow()
    scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
    scroller.add(text)
    box.pack_start(scroller, True, True, 0)
    status = Gtk.Label(label='Checking…', xalign=0)
    box.pack_start(status, False, False, 0)
    buttons = Gtk.Box(spacing=8)
    box.pack_start(buttons, False, False, 0)

    def terminal(logs=False):
        command = ['x-terminal-emulator']
        if logs:
            command += ['-e', 'journalctl', '-b', '-p', 'warning']
        try:
            subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            status.set_text(str(exc))

    for name, callback in [('Terminal', lambda _: terminal()),
                           ('System logs', lambda _: terminal(True)),
                           ('Close', lambda _: window.destroy())]:
        button = Gtk.Button(label=name)
        button.connect('clicked', callback)
        buttons.pack_start(button, True, True, 0)
    style = Gtk.CssProvider()
    style.load_from_data(b'window {background:#111827;color:#e5e7eb;} '
                         b'textview text {background:#172033;color:#e5e7eb;} '
                         b'progressbar progress {background:#34d399;}')
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, 600)
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    pending = [None]
    previous = [None]

    def display_diagnostics(future):
        try:
            data = future.result()
            lines = ['FAILED SERVICES']
            for scope in ('system', 'user'):
                lines.append(scope.title() + ': ' + (', '.join(data[scope]) or 'none'))
            lines += ['', 'CODEX WARNINGS / ERRORS · LAST 24 HOURS']
            for level, target, count, timestamp in data.get('logs', []):
                lines.append(f'{level} ×{count} · {target}')
            if data.get('log_error'):
                lines.append('Logs unavailable: ' + data['log_error'])
            elif not data.get('logs'):
                lines.append('No warning or error records in this window.')
            lines += ['', 'Counts are log records, not proof of an active failure.',
                      'Remote workstation health has not been verified.']
            text.get_buffer().set_text('\n'.join(lines))
            status.set_text('Checked ' + data['checked'])
        except Exception as exc:
            status.set_text('Diagnostic error: ' + str(exc))
        return False

    def refresh_diagnostics():
        if pending[0] is None or pending[0].done():
            pending[0] = pool.submit(diagnostics)
            pending[0].add_done_callback(lambda f: GLib.idle_add(display_diagnostics, f))
        return True

    def refresh_metrics():
        try:
            data, previous[0] = resources(previous[0])
            for title, fraction, label in [
                ('CPU', (data['cpu'] or 0) / 100,
                 'CPU · sampling…' if data['cpu'] is None else f"CPU · {data['cpu']:.0f}%"),
                ('Memory', data['memory_used'] / data['memory_total'],
                 f"Memory · {gib(data['memory_used'])} / {gib(data['memory_total'])}"),
                ('Home disk', data['disk_used'] / data['disk_total'],
                 f"Home disk · {gib(data['disk_free'])} free")]:
                meters[title].set_fraction(max(0, min(1, fraction)))
                meters[title].set_text(label)
        except Exception as exc:
            status.set_text('Metrics unavailable: ' + str(exc))
        return True

    def close(*_):
        pool.shutdown(wait=False, cancel_futures=True)
        Gtk.main_quit()

    window.connect('destroy', close)
    window.show_all()
    refresh_metrics()
    refresh_diagnostics()
    GLib.timeout_add_seconds(2, refresh_metrics)
    GLib.timeout_add_seconds(15, refresh_diagnostics)
    Gtk.main()


if __name__ == '__main__':
    main()
