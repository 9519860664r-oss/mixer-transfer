"""Каждый проект должен собираться обратно байт в байт."""
import sys, os, collections, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import flmix
sys.stdout.reconfigure(encoding='utf-8')
c = collections.Counter(); bad = []
for root in sys.argv[1:]:
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            if not f.lower().endswith('.flp') or os.path.getsize(p) > 8e6: continue
            data = open(p, 'rb').read()
            try: ok = flmix.Project(data).to_bytes() == data
            except flmix.MixError as e: ok = str(e)
            c[(data[24:26].decode('latin1'), ok)] += 1
            if ok is not True: bad.append((ok, p))
for k, v in sorted(c.items(), key=str): print(k, v)
for b in bad[:12]: print(b)
