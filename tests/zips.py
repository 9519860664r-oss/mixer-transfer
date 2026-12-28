"""Архивы: проект внутри меняется, всё остальное остаётся байт в байт, исходники не тронуты."""
import sys, os, zipfile, hashlib, shutil, tempfile
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'); sys.path.insert(0, R); sys.stdout.reconfigure(encoding='utf-8')
W = tempfile.mkdtemp(); os.environ['MIXER_TRANSFER_PRESETS'] = W + '/p'
import app, flpfile
from flmix import Project
md = lambda p: hashlib.md5(open(p, 'rb').read()).hexdigest()
a = app.Api(); src = sys.argv[1]
def go(source, target):
    t = os.path.join(W, os.path.basename(target)); shutil.copyfile(target, t); h = md(t), md(source)
    v = a.read_project(source); assert v['ok'], v
    r = a.insert_from(source, [x['n'] for x in v['data']['tracks']], t, False); assert r['ok'], r
    assert (md(t), md(source)) == h, 'исходник изменился'
    o = r['data']['path']; b, c = flpfile.load(t), flpfile.load(o)
    for n in b.used() + [0]: assert (b.tracks[n].events, b.tracks[n].routes, b.tracks[n].params) == (c.tracks[n].events, c.tracks[n].routes, c.tracks[n].params), n
    extra = ''
    if t.lower().endswith('.zip'):
        x, y = zipfile.ZipFile(t), zipfile.ZipFile(o); assert y.testzip() is None
        f = lambda z: {i.filename: (i.CRC, i.file_size, i.flag_bits & 0x800) for i in z.infolist() if not i.filename.lower().endswith('.flp')}
        assert f(x) == f(y) and len(x.namelist()) == len(y.namelist()) == len(set(y.namelist()))
        extra = f'файлов в архиве {len(y.namelist())}, из них с русскими именами {sum(not n.isascii() for n in y.namelist())}'
    print('OK', os.path.basename(source)[:30], '->', os.path.basename(o)[:60], r['data']['start'], '-', r['data']['end'], extra); return o
if __name__ == '__main__':
    outs = [go(src, t) for t in sys.argv[2:]]; print(*[o for o in outs if o.endswith('.zip')], sep='\n')
