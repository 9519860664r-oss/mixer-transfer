"""Перенос между реальными проектами: свои каналы цели не меняются, посылы и сайдчейны совпадают."""
import sys, os, struct, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import flmix
from flmix import Project, Preset, capture, insert, EV_DATA, EV_INTERNAL, _text, _chunks, SELF

def sidechains(p, t):
    """[(плагин №, вход №, канал-источник)]"""
    inc, res, k, w = p.incoming(t), [], 0, False
    for i, b in p.tracks[t].events:
        if i == EV_INTERNAL: w = _text(b) == 'Fruity Wrapper'
        if i == EV_DATA:
            for c, o, n in (_chunks(b) if w else []):
                if c == 31:
                    for j in range(n // 12):
                        v = struct.unpack_from('<I', b, o + j * 12)[0]
                        if v and v < SELF: res.append((k, j, inc[v - 1] if v <= len(inc) else ('?', v)))
            k += 1
    return res

def state(p, t): return ([e for e in p.tracks[t].events], p.tracks[t].routes, p.tracks[t].params)

def check(src, dst, idx=None, master=False, out=None):
    a = Project.load(src); before = Project.load(dst); b = Project.load(dst)
    idx = a.meaningful() if idx is None else idx
    pr = capture(a, idx + ([0] if master else []), 't', os.path.basename(src))
    f = os.path.join(tempfile.mkdtemp(), 't.flmix'); pr.save(f); pr = Preset.load(f)
    rep = insert(b, pr, master); data = b.to_bytes()
    if out: open(out, 'wb').write(data)
    c = Project(data); m = rep['map']; full = dict(m); full[0] = 0
    assert c.to_bytes() == data
    used = before.used()
    for t in used + ([] if master else [0]): assert state(c, t) == state(before, t), ('чужой канал изменился', t)
    assert c.channel_targets() == before.channel_targets()
    assert not set(m.values()) & set(used)
    n = 0
    for s in idx:
        want = {full[d]: v for d, v in a.tracks[s].routes.items() if d in full} or ({0: None} if a.tracks[s].routes else {})
        assert c.tracks[m[s]].routes == want, (s, want, c.tracks[m[s]].routes); n += len(want)
        assert c.tracks[m[s]].name == a.tracks[s].name and c.tracks[m[s]].plugins == a.tracks[s].plugins
        assert c.tracks[m[s]].params == a.tracks[s].params
        for (x, y, q), (x2, y2, q2) in zip([z for z in sidechains(a, s) if isinstance(z[2], tuple) or z[2] in full], sidechains(c, m[s])):
            assert (x, y) == (x2, y2) and (q == q2 or full.get(q) == q2), (s, q, q2)
    sc = sum(len(sidechains(c, m[s])) for s in idx)
    print(f"OK {os.path.basename(src)[:28]:28} -> {os.path.basename(dst)[:28]:28} каналов {len(idx)}, с {rep['start']}, посылов {n}, сайдчейнов {sc}, оборвано {len(rep['lost'])}, всего {len(c.tracks)}")
    return rep

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    fs = sys.argv[1:]
    for x in fs:
        for y in fs:
            if x != y:
                try: check(x, y)
                except flmix.MixError as e: print('ОТКАЗ', os.path.basename(x), '->', os.path.basename(y), e)
    a = Project.load(fs[0]); idx = a.meaningful()
    check(fs[0], fs[1], idx[::2]); check(fs[0], fs[1], idx, True)
