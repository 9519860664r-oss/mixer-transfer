"""Окно Mixer Transfer: пресеты микшера FL Studio вместе с посылами."""
import ctypes
import os
import re
import subprocess
import sys
import threading
import time
import winreg
from ctypes import wintypes

import webview

import flmix
import flpfile

APP = "Mixer Transfer"
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def documents():
    buf = ctypes.create_unicode_buffer(300)
    ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)
    return buf.value


PRESETS = os.environ.get("MIXER_TRANSFER_PRESETS") or os.path.join(documents(), APP)


def clean_name(s):
    return re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", s)).strip(" .")[:80]


def free_path(folder, name, ext):
    p, n = os.path.join(folder, name + ext), 2
    while os.path.exists(p):
        p, n = os.path.join(folder, f"{name} {n}{ext}"), n + 1
    return p


# ---------- FL Studio ----------

def fl_titles():
    """Имена проектов, открытых сейчас в FL."""
    res, u = [], ctypes.windll.user32
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(h, _):
        cls = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(h, cls, 64)
        if cls.value == "TFruityLoopsMainForm":
            t = ctypes.create_unicode_buffer(400)
            u.GetWindowTextW(h, t, 400)
            m = re.match(r"(.+\.(?:flp|zip)) - FL Studio", t.value, re.I)
            if m:
                res.append(m[1])
        return True
    u.EnumWindows(proto(each), 0)
    return res


def fl_versions():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Image-Line") as k:
            names = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
    except OSError:
        return []
    v = [int(n.split()[-1]) for n in names if re.fullmatch(r"FL Studio \d+", n)]
    return sorted(v, reverse=True)


def recent():
    """Последние проекты из меню File самой FL, свежие сверху."""
    out = []
    for v in fl_versions():
        for sub in ("MRU", r"General\MRU"):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Image-Line\FL Studio {v}\{sub}") as k:
                    vals = [winreg.EnumValue(k, i)[:2] for i in range(winreg.QueryInfoKey(k)[1])]
            except OSError:
                continue
            vals = [(int(n), str(p)) for n, p in vals if n.isdigit()]
            out += [p for _, p in sorted(vals)]
    seen, res = set(), []
    for p in out:
        if p.lower().endswith(flpfile.EXTS) and p.lower() not in seen and os.path.isfile(p):
            seen.add(p.lower())
            res.append(p)
    return res


_found = {}


def find_open(names, known):
    """Путь проекта, который открыт в FL, но ещё не попал в список последних (FL пишет его при выходе)."""
    have = {os.path.basename(p).lower() for p in known}
    res = []
    for name in names:
        if name.lower() in have:
            continue
        p = _found.get(name.lower())
        if not p or not os.path.isfile(p):
            dirs = list(dict.fromkeys(os.path.dirname(k) for k in known))
            hits = [os.path.join(d, name) for d in dirs if os.path.isfile(os.path.join(d, name))]
            if not hits:                              # ищем рядом с проектами, но не дольше двух секунд
                stop = time.time() + 2
                skip = os.path.expanduser("~").lower()
                tops = dict.fromkeys(os.sep.join(d.split(os.sep)[:2]) for d in dirs if not d.lower().startswith(skip))
                for top in tops:
                    for d, sub, files in os.walk(top):
                        sub[:] = [x for x in sub if x.lower() != "backup"]
                        hits += [os.path.join(d, f) for f in files if f.lower() == name.lower()]
                        if time.time() > stop:
                            break
            p = max(hits, key=os.path.getmtime) if hits else None
            _found[name.lower()] = p
        if p:
            res.append(p)
    return res


def fl_exe():
    """Программа, которая открывает .flp в этой системе."""
    n = wintypes.DWORD(600)
    buf = ctypes.create_unicode_buffer(600)
    ctypes.windll.shlwapi.AssocQueryStringW(0, 2, ".flp", "open", buf, ctypes.byref(n))
    return buf.value


LINKS = {"Telegram": "https://t.me/GothAngelsss", "GitHub": "https://github.com/9519860664r-oss"}


def open_in_fl(path):
    if not flpfile.is_zip(path):
        os.startfile(path)
        return
    exe = fl_exe()
    if not exe:
        raise flmix.MixError("Не нашёл FL Studio: открой файл из самой FL")
    subprocess.Popen([exe, os.path.normpath(path)])


def stem(path):
    return os.path.splitext(os.path.basename(path))[0]


# ---------- данные для окна ----------

def track_info(num, name, color, plugins, routes):
    return {"n": num, "name": name, "color": color, "plugins": plugins,
            "routes": [[d, None if v is None else round(v / 128)] for d, v in sorted(routes)]}


def project_view(p):
    pick = set(p.meaningful())
    rows = [track_info(t, p.tracks[t].name, p.tracks[t].color, [n for _, n in p.tracks[t].plugins],
                       p.tracks[t].routes.items()) for t in [0] + sorted(pick)]
    return rows


class Api:
    def __init__(self):
        self._cache = {}
        self._extra = []      # файлы, выбранные вручную
        self._win = None
        self._lock = threading.Lock()

    def _project(self, path):
        with self._lock:
            key = (path, os.path.getmtime(path), os.path.getsize(path))
            if key not in self._cache:
                self._cache = {key: flpfile.load(path)}
            return self._cache[key]

    def _safe(self, fn):
        try:
            return {"ok": True, "data": fn()}
        except flmix.MixError as e:
            return {"ok": False, "error": str(e)}
        except FileNotFoundError:
            return {"ok": False, "error": "Файл не найден: его переместили или удалили"}
        except PermissionError:
            return {"ok": False, "error": "Нет доступа к файлу или папке"}
        except MemoryError:
            return {"ok": False, "error": "Проект слишком большой, не хватило памяти"}
        except Exception as e:
            return {"ok": False, "error": f"Не получилось: {e}"}

    def projects(self):
        def run():
            titles = fl_titles()
            now = [t.lower() for t in titles]
            files = self._extra + [p for p in recent() if p not in self._extra]
            files = find_open(titles, files) + files
            rows = [{"path": p, "name": stem(p), "folder": os.path.basename(os.path.dirname(p)),
                     "age": max(0, time.time() - os.path.getmtime(p)), "open": os.path.basename(p).lower() in now}
                    for p in files if os.path.isfile(p)]
            seen = set()
            for r in rows:                       # открыт один: самый свежий с таким именем
                r["open"] = r["open"] and not (r["name"].lower() in seen or seen.add(r["name"].lower()))
            rows.sort(key=lambda r: not r["open"])
            return rows[:40]
        return self._safe(run)

    def read_project(self, path):
        return self._safe(lambda: {"tracks": project_view(self._project(path))})

    def target_info(self, path):
        def run():
            p = self._project(path)
            return {"used": len(p.used()), "master": len(p.tracks[0].plugins)}
        return self._safe(run)

    def pick_file(self):
        def run():
            r = self._win.create_file_dialog(webview.FileDialog.OPEN, file_types=("Проект FL Studio (*.flp;*.zip)",))
            return self.add_file(r[0])["data"] if r else None
        return self._safe(run)

    def add_file(self, path):
        def run():
            if not path.lower().endswith(flpfile.EXTS):
                raise flmix.MixError("Нужен проект .flp или .zip")
            self._extra = [path] + [p for p in self._extra if p != path]
            return path
        return self._safe(run)

    # пресеты
    def presets(self):
        def run():
            os.makedirs(PRESETS, exist_ok=True)
            res = []
            for f in os.listdir(PRESETS):
                p = os.path.join(PRESETS, f)
                if f.lower().endswith(".flmix"):
                    try:
                        m = flmix.Preset.read_meta(p)
                        n = sum(t["src"] != 0 for t in m["tracks"])
                    except flmix.MixError:
                        n = None
                    res.append({"file": f, "name": f[:-6], "count": n, "time": os.path.getmtime(p)})
            return sorted(res, key=lambda r: -r["time"])
        return self._safe(run)

    def _preset_path(self, file):
        return os.path.join(PRESETS, os.path.basename(file))

    def read_preset(self, file):
        def run():
            m = flmix.Preset.read_meta(self._preset_path(file))
            return {"source": m["source"], "tracks": [
                track_info(t["src"], t["name"], t["color"], t["plugins"], t["routes"]) for t in m["tracks"]]}
        return self._safe(run)

    def save_preset(self, path, indices, name):
        def run():
            nm = clean_name(name) or clean_name(stem(path)) or "Микшер"
            os.makedirs(PRESETS, exist_ok=True)
            out = free_path(PRESETS, nm, ".flmix")
            src = stem(path)
            flmix.capture(self._project(path), [int(i) for i in indices], nm, src).save(out)
            return os.path.basename(out)
        return self._safe(run)

    def rename_preset(self, file, name):
        def run():
            nm = clean_name(name)
            if not nm or nm == file[:-6]:
                return file
            src = self._preset_path(file)
            out = os.path.join(PRESETS, nm + ".flmix")
            if os.path.exists(out) and nm.lower() != file[:-6].lower():
                raise flmix.MixError("Пресет с таким именем уже есть")
            os.rename(src, out)
            return os.path.basename(out)
        return self._safe(run)

    def delete_preset(self, file):
        """В корзину, а не насовсем."""
        def run():
            class OP(ctypes.Structure):
                _fields_ = [("hwnd", wintypes.HWND), ("func", wintypes.UINT), ("frm", wintypes.LPCWSTR),
                            ("to", wintypes.LPCWSTR), ("flags", ctypes.c_ushort), ("aborted", wintypes.BOOL),
                            ("maps", ctypes.c_void_p), ("title", wintypes.LPCWSTR)]
            op = OP(None, 3, self._preset_path(file) + "\0", None, 0x40 | 0x10 | 0x4 | 0x400, False, None, None)
            if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)):
                raise flmix.MixError("Не удалось удалить пресет")
            return True
        return self._safe(run)

    def _insert(self, preset, target, master):
        project = flpfile.load(target)             # свежая копия: вставка меняет объект
        rep = flmix.insert(project, preset, bool(master))
        data = project.to_bytes()
        if flmix.Project(data).to_bytes() != data:
            raise flmix.MixError("Проверка результата не прошла, файл не записан")
        out = free_path(os.path.dirname(target), f"{stem(target)} + {preset.name}", os.path.splitext(target)[1])
        flpfile.save_as(target, out, data)
        return {"path": out, "name": stem(out), "start": rep["start"],
                "end": rep["start"] + rep["count"] - 1, "count": rep["count"], "risky": rep["risky"]}

    def insert(self, file, target, master):
        def run():
            preset = flmix.Preset.load(self._preset_path(file))
            preset.name = file[:-6]
            return self._insert(preset, target, master)
        return self._safe(run)

    def insert_from(self, path, indices, target, master):
        """Напрямую из проекта в проект, без пресета."""
        def run():
            idx = [int(i) for i in indices]
            return self._insert(flmix.capture(self._project(path), idx, clean_name(stem(path)), stem(path)), target, master)
        return self._safe(run)

    def open_project(self, path):
        return self._safe(lambda: open_in_fl(path))

    def open_link(self, name):
        return self._safe(lambda: os.startfile(LINKS[name]))

    def show_file(self, path):
        return self._safe(lambda: subprocess.Popen(["explorer", "/select,", os.path.normpath(path)]) and True)


def main():
    api = Api()
    win = webview.create_window(APP, os.path.join(HERE, "ui", "index.html"), js_api=api, width=1080, height=720,
                                min_size=(820, 520), background_color="#141317")
    api._win = win

    def ready():
        def drop(e):
            for f in e["dataTransfer"]["files"]:
                p = f.get("pywebviewFullPath")
                if p:
                    win.evaluate_js("dropped(%s)" % __import__("json").dumps(p))
                    break
        from webview.dom import DOMEventHandler
        win.dom.document.events.drop += DOMEventHandler(drop, True, True)
    win.events.loaded += ready
    webview.start(debug="--debug" in sys.argv)


if __name__ == "__main__":
    main()
