"""開獎分析 GitHub 版每日更新：抓 sc888 天天樂、539 近期開獎 → update.py 合併進 data.json
→ 重建網頁 → 複製到 docs/lotto/index.html。用法：python3 -I lotto/scrape.py"""
import json, os, re, shutil, subprocess, sys, tempfile, urllib.request, html as H
D = os.path.dirname(os.path.abspath(__file__))
PAGES = {'ttl': 'https://sc888.net/index.php?s=/LotteryFan/index',
         'f539': 'https://sc888.net/index.php?s=/LotteryFtn/index'}

def parse(text):
    rows = []
    for chunk in re.split(r'<tr[\s>]', text)[1:]:
        plain = H.unescape(re.sub(r'<[^>]+>', ' ', chunk))
        p = re.search(r'第\s*(\d+)\s*期', plain)
        d = re.search(r'(\d{4}-\d{2}-\d{2})', plain)
        if not p or not d: continue
        nums = []
        for s in re.findall(r'<strong[^>]*>(.*?)</strong>', chunk, re.S):
            s = re.sub(r'<[^>]+>', '', s).strip()
            if re.fullmatch(r'\d{1,2}', s) and 1 <= int(s) <= 39:
                nums.append(int(s))
            if len(nums) == 5: break
        if len(nums) == 5 and len(set(nums)) == 5:
            rows.append(f"{p.group(1)}|{d.group(1)}|-|{','.join(map(str, sorted(nums)))}")
    return rows

ok = 0
for g, url in PAGES.items():
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36', 'Accept': 'text/html'})
        text = urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace')
    except Exception as e:
        print(g, 'fetch failed:', e); continue
    rows = parse(text)[:15]
    if rows: ok += 1  # 抓到也解析得出來就算成功，沒有新期數不算失敗
    # 已存的期數若號碼相同（只是順序不同，舊資料存落球順序）就略過，只送新的或真的不一樣的
    try:
        have = {r[0]: sorted(r[2]) for r in json.load(open(os.path.join(D, 'data.json'), encoding='utf8')).get(g, [])}
    except Exception:
        have = {}
    def same(ln):
        a = ln.split('|'); return have.get(int(a[0])) == sorted(map(int, a[3].split(',')))
    print(g, 'parsed', len(rows), 'new', sum(not same(x) for x in rows))
    rows = [x for x in rows if not same(x)]
    if not rows: continue
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, encoding='utf8') as f:
        f.write('\n'.join(rows) + '\n')
    r = subprocess.run([sys.executable, '-I', os.path.join(D, 'update.py'), g, f.name], capture_output=True, text=True)
    print(r.stdout.strip(), r.stderr.strip())
built = os.path.join(D, 'index.html')
if os.path.exists(built):
    os.makedirs(os.path.join(D, '..', 'docs', 'lotto'), exist_ok=True)
    shutil.move(built, os.path.join(D, '..', 'docs', 'lotto', 'index.html'))
sys.exit(0 if ok else 1)
