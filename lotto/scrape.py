"""開獎分析 GitHub 版每日更新：抓天天樂、539 近期開獎 → update.py 合併進 data.json
→ 重建網頁 → 複製到 docs/lotto/index.html。用法：python3 -I lotto/scrape.py

來源（依序試，前一個抓不到才換下一個）：
  天天樂（= 加州 Fantasy 5，加州期號就是天天樂期號，台北日期 = 美國日期 + 1 天）
    1. 加州彩券官方 API  www.calottery.com
    2. lottery.net 每日頁（沒有期號，用已存最新一期往後推天數）
    3. sc888（2026/12/28 起擋 GitHub）
  今彩539
    1. 台灣彩券官方 API  api.taiwanlottery.com
    2. pilio.idv.tw 開獎列表（沒有期號，用已存最新一期往後數；跨年從 1 起算）
    3. sc888
"""
import datetime as dt, json, os, re, shutil, subprocess, sys, tempfile, urllib.request, html as H
D = os.path.dirname(os.path.abspath(__file__))
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36',
      'Accept': 'text/html,application/json;q=0.9,*/*;q=0.8', 'Accept-Language': 'zh-TW,zh;q=0.9,en;q=0.8'}

def now_tpe():
    return dt.datetime.utcnow() + dt.timedelta(hours=8)

def get(url, timeout=30):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read().decode('utf-8', 'replace')

def load():
    return json.load(open(os.path.join(D, 'data.json'), encoding='utf8'))

def line(p, d, nums):
    return f"{int(p)}|{d}|-|{','.join(map(str, sorted(nums)))}"

def ok5(nums):
    return len(nums) == 5 and len(set(nums)) == 5 and all(1 <= x <= 39 for x in nums)

# ---------- 天天樂 ----------
def ttl_calottery(data):
    j = json.loads(get('https://www.calottery.com/api/DrawGameApi/DrawGamePastDrawResults/10/1/20'))
    rows = []
    for r in j.get('PreviousDraws') or []:
        wn = r.get('WinningNumbers') or {}
        nums = [int(v['Number']) for k, v in sorted(wn.items(), key=lambda kv: int(kv[0])) if not v.get('IsSpecial')]
        us = dt.date.fromisoformat(str(r['DrawDate'])[:10])
        if ok5(nums[:5]):
            rows.append(line(r['DrawNumber'], us + dt.timedelta(days=1), nums[:5]))
    return rows

def ttl_lotterynet(data):
    last_p, last_d, _ = data['ttl'][0]
    last_d = dt.date.fromisoformat(last_d)
    rows, d = [], last_d + dt.timedelta(days=1)
    while d <= now_tpe().date():  # 台北日期 d 的那期 = 美國日期 d-1
        us = d - dt.timedelta(days=1)
        try:
            t = get(f'https://www.lottery.net/california/fantasy-5/numbers/{us:%m-%d-%Y}')
        except Exception as e:
            print('  lottery.net', us, repr(e)[:120]); d += dt.timedelta(days=1); continue
        m = re.search(r'<ul[^>]*class="[^"]*\bresults\b[^"]*"[^>]*>(.*?)</ul>', t, re.S)
        nums = [int(x) for x in re.findall(r'<li[^>]*>\s*(\d{1,2})\s*</li>', m.group(1))] if m else []
        if ok5(nums[:5]):
            rows.append(line(last_p + (d - last_d).days, d, nums[:5]))
        d += dt.timedelta(days=1)
    return rows

# ---------- 539 ----------
def f539_official(data):
    t = now_tpe().date()
    rows = []
    for mo in sorted({t.strftime('%Y-%m'), (t.replace(day=1) - dt.timedelta(days=1)).strftime('%Y-%m')}):
        j = json.loads(get(f'https://api.taiwanlottery.com/TLCAPIWeB/Lottery/Daily539Result?period&month={mo}&pageNum=1&pageSize=50'))
        for r in ((j.get('content') or {}).get('daily539Res') or []):
            nums = [int(x) for x in (r.get('drawNumberSize') or [])][:5]
            if ok5(nums):
                rows.append(line(r['period'], str(r['lotteryDate'])[:10], nums))
    return rows

def f539_pilio(data):
    t = get('https://www.pilio.idv.tw/lto539/list.asp')
    found = []  # (date, nums)；格子長這樣：<td class="date-cell">12/30<br>26(三)</td><td class="number-cell"> 12,&nbsp;17,... </td>
    for m in re.finditer(r'class="date-cell"[^>]*>(.*?)</td>\s*<td[^>]*class="number-cell"[^>]*>(.*?)</td>', t, re.S):
        ds = H.unescape(re.sub(r'<[^>]+>', ' ', m.group(1)))
        dm = re.search(r'(\d{1,2})\s*/\s*(\d{1,2})\s+(\d{2})\s*\(', ds)
        if not dm: continue
        try: d = dt.date(2000 + int(dm.group(3)), int(dm.group(1)), int(dm.group(2)))
        except ValueError: continue
        nums = [int(x) for x in re.findall(r'\d{1,2}', H.unescape(re.sub(r'<[^>]+>', ' ', m.group(2))))][:5]
        if ok5(nums): found.append((d, nums))
    print('  pilio 列表讀到', len(found), '期，最新', found[0][0] if found else '-')
    if not found: return []
    last_p, last_d, last_n = data['f539'][0]
    last_d = dt.date.fromisoformat(last_d)
    anchor = [x for x in found if x[0] == last_d]
    if not anchor or sorted(anchor[0][1]) != sorted(last_n):
        raise RuntimeError('pilio 對不到已存最新一期，不用它推期號')
    rows, p, yr = [], last_p, last_d.year
    for d, nums in sorted(x for x in found if x[0] > last_d):
        if d.year != yr:
            p, yr = (d.year - 1911) * 1000000, d.year
        p += 1
        rows.append(line(p, d, nums))
    return rows

# ---------- sc888 備用 ----------
def sc888(game):
    url = {'ttl': 'https://sc888.net/index.php?s=/LotteryFan/index', 'f539': 'https://sc888.net/index.php?s=/LotteryFtn/index'}[game]
    def f(data):
        rows = []
        for chunk in re.split(r'<tr[\s>]', get(url))[1:]:
            plain = H.unescape(re.sub(r'<[^>]+>', ' ', chunk))
            p = re.search(r'第\s*(\d+)\s*期', plain); d = re.search(r'(\d{4}-\d{2}-\d{2})', plain)
            if not p or not d: continue
            nums = []
            for s in re.findall(r'<strong[^>]*>(.*?)</strong>', chunk, re.S):
                s = re.sub(r'<[^>]+>', '', s).strip()
                if re.fullmatch(r'\d{1,2}', s) and 1 <= int(s) <= 39: nums.append(int(s))
                if len(nums) == 5: break
            if ok5(nums): rows.append(line(p.group(1), d.group(1), nums))
        return rows[:15]
    return f

SOURCES = {'ttl': [('加州官方', ttl_calottery), ('lottery.net', ttl_lotterynet), ('sc888', sc888('ttl'))],
           'f539': [('台彩官方', f539_official), ('pilio', f539_pilio), ('sc888', sc888('f539'))]}

def expected_latest(game):
    """現在應該已開出的最新一期日期（台北）：天天樂 10:45 後算今天，539 20:45 後算今天，539 週日不開。"""
    n = now_tpe(); d = n.date(); hm = n.hour * 60 + n.minute
    if game == 'ttl':
        if hm < 10 * 60 + 45: d -= dt.timedelta(days=1)
    else:
        if hm < 20 * 60 + 45: d -= dt.timedelta(days=1)
        while d.weekday() == 6: d -= dt.timedelta(days=1)
    return d

def latest(g):
    return dt.date.fromisoformat(load()[g][0][1])

if __name__ == '__main__':
    for g, srcs in SOURCES.items():
        for name, fn in srcs:
            data = load()
            try:
                rows = fn(data)
            except Exception as e:
                print(g, name, '失敗:', repr(e)[:200]); continue
            if not rows:
                print(g, name, '沒有比已存更新的期數')
                if latest(g) >= expected_latest(g): break
                continue
            have = {r[0]: sorted(r[2]) for r in data[g]}
            new = [x for x in rows if have.get(int(x.split('|')[0])) != sorted(map(int, x.split('|')[3].split(',')))]
            print(g, name, '抓到', len(rows), '期，新的', len(new))
            if new:
                with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, encoding='utf8') as f:
                    f.write('\n'.join(new) + '\n')
                r = subprocess.run([sys.executable, '-I', os.path.join(D, 'update.py'), g, f.name], capture_output=True, text=True)
                print(' ', r.stdout.strip(), r.stderr.strip())
            if latest(g) >= expected_latest(g):
                break
            print(' ', g, '最新仍是', latest(g), '，換下一個來源')
    built = os.path.join(D, 'index.html')
    if os.path.exists(built):
        os.makedirs(os.path.join(D, '..', 'docs', 'lotto'), exist_ok=True)
        shutil.move(built, os.path.join(D, '..', 'docs', 'lotto', 'index.html'))
    # 只有「開獎 3 小時後還沒有」或「缺 2 天以上」才讓 Actions 顯示失敗（寄信），開獎前的空檔不算
    n = now_tpe(); hm = n.hour * 60 + n.minute; late = []
    for g, cut in {'ttl': 13 * 60 + 30, 'f539': 23 * 60 + 30}.items():
        gap = (expected_latest(g) - latest(g)).days
        if gap >= 2 or (gap >= 1 and hm >= cut):
            late.append(g)
        print(g, '最新一期日期', latest(g))
    print('結果：', '正常' if not late else '缺期 ' + ','.join(late))
    sys.exit(1 if late else 0)
