"""Сверка: файл, который собрали мы, против него же после пересохранения самой FL."""
import sys, os
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')]
from flmix import Project
from transfer import sidechains
sys.stdout.reconfigure(encoding='utf-8')
a, b = Project.load(sys.argv[1]), Project.load(sys.argv[2])
print('версия', b.version, 'каналов', len(a.tracks), len(b.tracks)); bad = n = 0
lv = lambda r: {d: 12800 if v is None else v for d, v in r.items()}
for t, (x, y) in enumerate(zip(a.tracks, b.tracks)):
    px = {(p, s): v for _, p, s, v in x.params}; py = {(p, s): v for _, p, s, v in y.params}
    d = [k for k in ('name', 'color') if getattr(x, k) != getattr(y, k)]
    if [q[0] for q in x.plugins] != [q[0] for q in y.plugins] or len(x.plugins) != len(y.plugins): d.append('plugins')
    if lv(x.routes) != lv(y.routes): d.append(f'routes {x.routes} {y.routes}')
    if px != py: d.append('params %s' % [(hex(k[0]), k[1], px.get(k), py.get(k)) for k in set(px) | set(py) if px.get(k) != py.get(k)][:5])
    if sidechains(a, t) != sidechains(b, t): d.append(f'sidechain {sidechains(a, t)} {sidechains(b, t)}')
    n += len(x.routes); bad += bool(d)
    if d: print(t, x.name, d)
print('посылов', n, 'плагинов', sum(len(t.plugins) for t in b.tracks), 'расхождений', bad, 'каналы-источники те же:', a.channel_targets() == b.channel_targets())
