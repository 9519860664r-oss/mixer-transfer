"""Перенос микшера FL Studio вместе с посылами: чтение .flp, пресеты .flmix, вставка в другой проект.

Формат .flp — поток событий (id, данные). Микшер — группа событий на каждый канал
(заканчивается событием 147) плюс общая таблица параметров (событие 225):
громкости, панорамы, эквалайзер, уровни посылов.
"""
import base64
import json
import os
import re
import struct
import zipfile
from dataclasses import dataclass, field

EV_VERSION, EV_COUNT, EV_FLAGS, EV_SLOTS = 199, 103, 236, 53
EV_ROUTES, EV_OUT, EV_PARAMS = 235, 147, 225
EV_NAME, EV_COLOR, EV_ICON, EV_X42 = 204, 149, 95, 42
EV_INTERNAL, EV_PLUGNAME, EV_WRAP, EV_DATA, EV_SLOTEND = 201, 203, 212, 213, 98
EV_CHAN_TARGET, EV_CHAN_TARGET_OLD = 104, 22
PRE = {EV_NAME, EV_COLOR, EV_ICON, EV_X42}
SELF = 0x80000001
# плагины FL, которые сами выбирают сайдчейн-вход внутри своего состояния
OWN_SIDECHAIN = {"Patcher", "Fruity Limiter", "Fruity Compressor", "Maximus", "Fruity Peak Controller",
                 "Vocodex", "Transporter", "Fruity Vocoder", "Transmitter"}


class MixError(Exception):
    """Ошибка с понятным пользователю текстом."""


def _text(b):
    return b.decode("utf-16le", "replace").rstrip("\0")


# ---------- события ----------

def parse_events(d, pos, end):
    ev = []
    try:
        while pos < end:
            i = d[pos]
            pos += 1
            if i == 172:  # с FL 25.2: байт типа + значение
                n = {0: 5, 1: 3, 2: 2}[d[pos]]
            elif i < 64:
                n = 1
            elif i < 128:
                n = 2
            elif i < 192:
                n = 4
            else:
                n = shift = 0
                while True:
                    b = d[pos]
                    pos += 1
                    n |= (b & 127) << shift
                    shift += 7
                    if b < 128:
                        break
            if pos + n > end:
                raise MixError("Файл проекта обрывается на середине")
            ev.append((i, d[pos:pos + n]))
            pos += n
    except (IndexError, KeyError):
        raise MixError("Не удалось разобрать файл проекта")
    return ev


def dump_events(ev):
    out = bytearray()
    for i, b in ev:
        out.append(i)
        if i >= 192:
            n = len(b)
            while n > 127:
                out.append(n & 127 | 128)
                n >>= 7
            out.append(n)
        out += b
    return bytes(out)


# ---------- микшер ----------

@dataclass
class Track:
    events: list                                   # без события маршрутов
    routes: dict = field(default_factory=dict)     # куда -> уровень или None (100 %)
    params: list = field(default_factory=list)     # (служебное, id, слот, значение)

    def first(self, i):
        return next((b for e, b in self.events if e == i), None)

    @property
    def name(self):
        b = self.first(EV_NAME)
        return _text(b) if b else ""

    @property
    def color(self):
        b = self.first(EV_COLOR)
        return "#%02x%02x%02x" % (b[0], b[1], b[2]) if b else None

    @property
    def plugins(self):
        res, cur = [], None
        for i, b in self.events:
            if i == EV_INTERNAL:
                cur = [_text(b), None]
            elif i == EV_PLUGNAME and cur:
                cur[1] = _text(b)
            elif i == EV_DATA and cur:
                res.append((cur[0], cur[1] or _wrapped_name(b) or cur[0]))
                cur = None
            elif i == EV_SLOTEND:
                cur = None
        return res

    def param(self, pid, default=None, slot=0):
        return next((v for _, p, s, v in self.params if p == pid and s == slot), default)

    def is_default(self):
        """Канал никто не трогал: нет плагинов, имени, цвета, посылов и подвинутых ручек."""
        if self.plugins or self.name or self.color or set(self.routes) - {0}:
            return False
        if any(i == 154 and b != b"\xff" * 4 for i, b in self.events):
            return False
        base = {0x1fc0: 12800, 0x1fc1: 0, 0x1fc2: 0, 0x1fd0: 0, 0x1fd1: 0, 0x1fd2: 0}
        return all(self.param(p, v) == v for p, v in base.items())


def _chunks(b):
    """Состояние VST-обёртки: версия и список (id, смещение, длина)."""
    if len(b) < 16 or not 5 <= struct.unpack_from("<I", b)[0] <= 64:
        return []
    pos, res = 4, []
    while pos + 12 <= len(b):
        i, n = struct.unpack_from("<IQ", b, pos)
        pos += 12
        if pos + n > len(b):
            return []
        res.append((i, pos, n))
        pos += n
    return res if pos == len(b) else []


def _wrapped_name(b):
    for i, p, n in _chunks(b):
        if i == 54:
            return b[p:p + n].decode("utf-8", "replace").strip("\0") or None
    return None


def _map_sidechains(track, fn):
    """Прогоняет номера боковых входов/выходов VST через fn(номер, это_вход) -> новый номер."""
    out, wrapper = [], False
    for i, b in track.events:
        if i == EV_INTERNAL:
            wrapper = _text(b) == "Fruity Wrapper"
        if i == EV_DATA and wrapper:
            buf = bytearray(b)
            for cid, p, n in _chunks(b):
                if cid == 31:
                    for k in range(n // 12):
                        v = struct.unpack_from("<I", buf, p + k * 12)[0]
                        if v and v < 0x80000000:
                            struct.pack_into("<I", buf, p + k * 12, fn(v))
            b = bytes(buf)
        out.append((i, b))
    track.events = out


class Project:
    def __init__(self, data):
        if data[:4] != b"FLhd":
            raise MixError("Это не проект FL Studio")
        n = struct.unpack_from("<I", data, 4)[0]
        self.header = data[8:8 + n]
        pos = 8 + n
        if data[pos:pos + 4] != b"FLdt":
            raise MixError("Не удалось разобрать файл проекта")
        size = struct.unpack_from("<I", data, pos + 4)[0]
        if pos + 8 + size > len(data):
            raise MixError("Файл проекта обрезан")
        self.tail = data[pos + 8 + size:]
        self.events = parse_events(data, pos + 8, pos + 8 + size)
        ver = next((b for i, b in self.events if i == EV_VERSION), b"0")
        self.version = ver.decode("latin1").rstrip("\0")
        self._split()

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            return cls(f.read())

    # новая раскладка (FL 25+): до 500 каналов; старая: ровно 127
    def _split(self):
        ev = self.events
        flags = [k for k, (i, _) in enumerate(ev) if i == EV_FLAGS]
        params = [k for k, (i, _) in enumerate(ev) if i == EV_PARAMS]
        if not flags or not params or params[-1] < flags[-1]:
            raise MixError("В этом файле нет микшера")
        start = flags[0]
        while ev[start - 1][0] in PRE:
            start -= 1
        self.pre, k, groups = ev[:start], start, []
        while len(groups) < len(flags):
            j = k
            while ev[j][0] != EV_OUT:
                j += 1
                if j >= params[-1]:
                    raise MixError("Незнакомая структура микшера")
            groups.append(ev[k:j + 1])
            k = j + 1
        if any(sum(i == EV_FLAGS for i, _ in g) != 1 for g in groups):
            raise MixError("Незнакомая структура микшера")
        self.mid, self.post = ev[k:params[-1]], ev[params[-1] + 1:]

        table = ev[params[-1]][1]
        recs = [struct.unpack_from("<IHHi", table, o) for o in range(0, len(table) - 11, 12)]
        if len(table) % 12:
            raise MixError("Незнакомый формат параметров микшера")
        self.new = any(0x7000 <= c < 0xF000 for _, _, c, _ in recs)
        self.base, self.route = (0x7000, 0x2000) if self.new else (0x2000, 0x1F40)
        self.max = 501 if self.new else len(groups) - 1   # номер служебного канала Current

        self.tracks = []
        for g in groups:
            rb = next((b for i, b in g if i == EV_ROUTES), b"")
            self.tracks.append(Track([e if e[0] != EV_ROUTES else (EV_ROUTES, None) for e in g],
                                     {d: None for d, on in enumerate(rb) if on}))
        self.globals = []
        self._route_len = [len(next((b for i, b in g if i == EV_ROUTES), b"")) for g in groups]
        self._idle = [[] for _ in groups]                 # уровни выключенных посылов: держим как есть
        last = len(groups) - 1
        for z, p, c, v in recs:
            t = (c - self.base) >> 6
            t = last if t == self.max else t
            if c < self.base or not 0 <= t <= last:
                self.globals.append((z, p, c, v))
            elif self.route <= p < self.route + self.max + 1 and (self.new or p < 0x1FC0):
                d = p - self.route
                d = last if d == self.max else d
                if d in self.tracks[t].routes:
                    self.tracks[t].routes[d] = v
                else:
                    self._idle[t].append((z, d, v))
            else:
                self.tracks[t].params.append((z, p, c & 63, v))

    @property
    def usable(self):
        return range(1, len(self.tracks) - 1)

    def incoming(self, t):
        return [s for s, tr in enumerate(self.tracks[:-1]) if t in tr.routes and s != t]

    def channel_targets(self):
        res = set()
        for i, b in self.pre:
            if i == EV_CHAN_TARGET:
                res.add(struct.unpack("<H", b)[0])
            elif i == EV_CHAN_TARGET_OLD:
                res.add(b[0])
        return res

    def used(self):
        """Каналы, которые нельзя перезаписывать."""
        busy = self.channel_targets()
        busy |= {d for t in self.usable for d in self.tracks[t].routes}
        busy |= {t for t in self.usable if not self.tracks[t].is_default()}
        return sorted(busy & set(self.usable))

    def meaningful(self):
        """Каналы, которые есть смысл переносить: настроенные и те, куда они шлют."""
        own = {t for t in self.usable if not self.tracks[t].is_default()}
        return sorted((own | {d for t in own for d in self.tracks[t].routes}) & set(self.usable))

    def to_bytes(self):
        last = len(self.tracks) - 1
        num = lambda t: self.max if t == last else t
        ev = []
        for i, b in self.pre:
            ev.append((i, struct.pack("<H", len(self.tracks))) if i == EV_COUNT else (i, b))
        body = []
        for t, tr in enumerate(self.tracks):
            for i, b in tr.events:
                if i == EV_ROUTES:
                    size = max([d + 1 for d in tr.routes] + [1]) if self.new else last + 1
                    size = max(size, self._route_len[t]) if self._route_len[t] else size
                    rb = bytearray(size)
                    for d in tr.routes:
                        rb[d] = 1
                    b = bytes(rb)
                ev.append((i, b))
            ch = self.base + (num(t) << 6)
            body += [(z, p, ch + s, v) for z, p, s, v in tr.params]
            lv = [(0, d, v) for d, v in tr.routes.items() if v is not None] + self._idle[t]
            for z, d, v in sorted(lv, key=lambda x: x[1]):
                body.append((z, self.route + num(d), ch, v))
        table = b"".join(struct.pack("<IHHi", *r) for r in self.globals + body)
        ev += self.mid + [(EV_PARAMS, table)] + self.post
        data = dump_events(ev)
        return (b"FLhd" + struct.pack("<I", len(self.header)) + self.header +
                b"FLdt" + struct.pack("<I", len(data)) + data + self.tail)


# ---------- захват ----------

def capture(project, indices, name="", source=""):
    """Собирает выбранные каналы в пресет. Номера внутри пресета — исходные."""
    idx = sorted(set(indices))
    if not idx:
        raise MixError("Не выбран ни один канал")
    tracks = []
    for t in idx:
        src = project.tracks[t]
        inc = project.incoming(t)
        tr = Track(list(src.events), dict(src.routes), list(src.params))
        tracks.append({"src": t, "track": tr, "incoming": inc})
    return Preset(name, source, project.version, tracks)


@dataclass
class Preset:
    name: str
    source: str
    version: str
    tracks: list

    def save(self, path):
        meta = {"format": 1, "name": self.name, "source": self.source, "fl": self.version, "tracks": []}
        tmp = path + ".tmp"
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for t in self.tracks:
                tr = t["track"]
                pos = next(k for k, (i, _) in enumerate(tr.events) if i == EV_ROUTES)
                ev = [e for e in tr.events if e[0] != EV_ROUTES]
                z.writestr(f"tracks/{t['src']}.bin", dump_events(ev))
                meta["tracks"].append({
                    "src": t["src"], "name": tr.name, "color": tr.color, "routes_at": pos,
                    "plugins": [n for _, n in tr.plugins], "incoming": t["incoming"],
                    "routes": [[d, v] for d, v in sorted(tr.routes.items())],
                    "params": [list(p) for p in tr.params]})
            z.writestr("meta.json", json.dumps(meta, ensure_ascii=False))
        os.replace(tmp, path)

    @staticmethod
    def read_meta(path):
        try:
            with zipfile.ZipFile(path) as z:
                meta = json.loads(z.read("meta.json"))
        except (zipfile.BadZipFile, KeyError, ValueError, OSError):
            raise MixError("Файл пресета повреждён")
        if meta.get("format") != 1:
            raise MixError("Пресет сделан в более новой версии программы")
        return meta

    @classmethod
    def load(cls, path):
        meta = cls.read_meta(path)
        tracks = []
        with zipfile.ZipFile(path) as z:
            for m in meta["tracks"]:
                raw = z.read(f"tracks/{m['src']}.bin")
                ev = parse_events(raw, 0, len(raw))
                ev.insert(m["routes_at"], (EV_ROUTES, None))
                tr = Track(ev, {d: v for d, v in m["routes"]}, [tuple(p) for p in m["params"]])
                tracks.append({"src": m["src"], "track": tr, "incoming": m["incoming"]})
        return cls(meta["name"], meta["source"], meta["fl"], tracks)


# ---------- вставка ----------

def _fit(tr, project, dst):
    """Приводит события канала к виду, который пишет версия целевого проекта."""
    slots = sum(i == EV_SLOTEND for i, _ in tr.events)
    has_slots = any(i == EV_SLOTS for i, _ in tr.events)
    want = any(i == EV_SLOTS for t in project.tracks for i, _ in t.events)
    ev, slot = [], 0
    for i, b in tr.events:
        if i == EV_WRAP and len(b) >= 8:
            b = struct.pack("<II", dst, slot) + b[8:]
        elif i == EV_SLOTEND:
            slot += 1
        elif i == EV_SLOTS and not want and slots <= 10:
            continue
        ev.append((i, b))
        if i == EV_FLAGS and want and not has_slots:
            ev.append((EV_SLOTS, bytes([slots])))
    return ev


def insert(project, preset, with_master=False):
    """Вставляет пресет после последнего занятого канала. Возвращает отчёт {старый: новый}."""
    items = [t for t in preset.tracks if t["src"] != 0]
    master = next((t for t in preset.tracks if t["src"] == 0), None) if with_master else None
    if not items and not master:
        raise MixError("В пресете только мастер: включи перенос мастера")
    used = project.used()
    start = (used[-1] if used else 0) + 1
    end = start + len(items)
    if end > project.max:
        hint = "" if project.new else ". Пересохрани проект в FL Studio 25 или новее, там до 500 каналов"
        raise MixError(f"Не хватает места: нужно {len(items)}, свободно {max(0, project.max - start)}{hint}")

    grow = end - (len(project.tracks) - 1)
    if grow > 0:
        old_last = len(project.tracks) - 1
        pad = [Track([], {}) for _ in range(grow)]
        project.tracks[old_last:old_last] = pad
        project._idle[old_last:old_last] = [[] for _ in pad]
        project._route_len[old_last:old_last] = [0] * grow
        new_last = len(project.tracks) - 1
        for t, tr in enumerate(project.tracks):          # посылы на Current сдвигаются вместе с ним
            if old_last in tr.routes:
                tr.routes[new_last] = tr.routes.pop(old_last)
            project._idle[t] = [(z, new_last if d == old_last else d, v) for z, d, v in project._idle[t]]

    where = {t["src"]: start + k for k, t in enumerate(items)}
    where[0] = 0
    lost = []
    for t in items:
        src, dst = t["track"], where[t["src"]]
        routes = {}
        for d, v in src.routes.items():
            if d in where:
                routes[where[d]] = v
            else:
                lost.append((t["src"], d))
        # канал, у которого были посылы, но ни один адресат не взят, иначе замолчал бы
        if src.routes and not routes:
            routes[0] = None
        project.tracks[dst] = Track(list(src.events), routes, list(src.params))
        project._idle[dst], project._route_len[dst] = [], 0
        project.tracks[dst].events = _fit(project.tracks[dst], project, dst)
    if master:
        m = Track(list(master["track"].events), {}, list(master["track"].params))
        out = project.tracks[0].first(EV_OUT)            # аудиовыход оставляем от своего проекта
        m.events = [(i, out if i == EV_OUT and out else b) for i, b in m.events]
        project.tracks[0] = m
        m.events = _fit(m, project, 0)

    risky = []
    for t in items + ([master] if master else []):
        dst, inc = where[t["src"]], t["incoming"]
        now = project.incoming(dst)

        def renum(v):
            if v > len(inc):
                return v
            s = where.get(inc[v - 1])
            return now.index(s) + 1 if s in now else SELF if s is None else v
        _map_sidechains(project.tracks[dst], renum)
        if any(n in OWN_SIDECHAIN for n, _ in project.tracks[dst].plugins):
            kept = [where.get(s) for s in inc]
            if None in kept and any(k is not None for k in kept[kept.index(None):]):
                risky.append(dst)
    return {"map": {k: v for k, v in where.items() if k or master}, "start": start, "count": len(items),
            "lost": lost, "risky": risky, "master": bool(master)}
