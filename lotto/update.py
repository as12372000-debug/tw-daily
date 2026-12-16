# Usage: python3 -I update.py <ttl|f539> <lines.txt>
# lines: period|YYYY-MM-DD|anything|n1,n2,n3,n4,n5  (one draw per line)
# Merges valid draws into data.json and rebuilds index.html from template.html.
import json, sys, datetime, os
D = os.path.dirname(os.path.abspath(__file__))
g, src = sys.argv[1], sys.argv[2]
assert g in ('ttl', 'f539')
data = json.load(open(os.path.join(D, 'data.json')))
have = {r[0]: r for r in data[g]}
added, bad = [], []
for ln in open(src, encoding='utf8'):
    ln = ln.strip()
    if not ln: continue
    try:
        p, d, _, n = ln.split('|')
        p = int(p); datetime.date.fromisoformat(d); nums = [int(x) for x in n.split(',')]
        assert len(set(nums)) == 5 and all(1 <= x <= 39 for x in nums)
        if g == 'f539': assert 100000000 < p < 200000000
        else: assert 10000 < p < 100000
    except Exception:
        bad.append(ln); continue
    if p in have and have[p][2] != nums:
        bad.append('conflict ' + ln); continue
    if p not in have:
        have[p] = [p, d, nums]; added.append(p)
data[g] = sorted(have.values(), key=lambda r: -r[0])
json.dump(data, open(os.path.join(D, 'data.json'), 'w'), separators=(',', ':'))
t = open(os.path.join(D, 'template.html'), encoding='utf8').read()
open(os.path.join(D, 'index.html'), 'w', encoding='utf8').write(t.replace('/*DATA*/null', json.dumps(data, separators=(',', ':'))))
print(json.dumps({'game': g, 'added': sorted(added), 'skipped': bad, 'latest': data[g][0]}, ensure_ascii=False))
