"""區公所標案每日追蹤：抓政府採購公告（經 g0v 開放 API）→ 篩出兩家公司能投的 → 產生手機網頁 docs/tenders/index.html。
GitHub Actions 每天自動執行；手動測試：python tenders.py
設定在 tenders_config.json（機關、公司營業項目、金額分級）。
"""
import datetime as dt
import html
import json
import os
import pathlib
import re
import sys
import time

import requests

ROOT = pathlib.Path(os.getenv("DAILY_ROOT", pathlib.Path(__file__).parent))
CFG = json.loads((ROOT / "tenders_config.json").read_text(encoding="utf-8"))
STATE = ROOT / "data" / "tenders.json"
OUT = ROOT / "docs" / "tenders" / "index.html"
API = "https://pcc-api.openfun.app/api"
TW = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime.now(TW)
TODAY = NOW.date().isoformat()

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (tw-daily tenders)"


def get(url, tries=2):
    for i in range(tries):
        try:
            r = S.get(url, timeout=25)
            if r.status_code == 200:
                return r.json()
        except (requests.RequestException, ValueError):
            pass
        time.sleep(3 * (i + 1))
    return None


# ---------------- 解析 ----------------
def field(detail, suffix):
    """detail 的 key 是「採購資料:預算金額」這種，取最後一段相符的值。"""
    for k, v in detail.items():
        if k == suffix or k.endswith(":" + suffix):
            if isinstance(v, str) and v.strip():
                return v.strip()
    return ""


def money(s):
    s = (s or "").replace(",", "")
    m = re.search(r"\d+(?:\.\d+)?", s)
    if not m:
        return None
    v = float(m[0])
    unit = s[m.end():m.end() + 3]
    if "萬" in unit:
        v *= 10000
    elif "千" in unit:
        v *= 1000
    return int(round(v))


def roc_dt(s):
    """115/12/15 17:00 → datetime（台北時間）"""
    m = re.search(r"(\d{2,3})/(\d{1,2})/(\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?", s or "")
    if not m:
        return None
    y, mo, d = int(m[1]) + 1911, int(m[2]), int(m[3])
    hh, mm = (int(m[4]), int(m[5])) if m[4] else (17, 0)
    try:
        return dt.datetime(y, mo, d, hh, mm, tzinfo=TW)
    except ValueError:
        return None


def unit_ok(name):
    return bool(re.search(CFG["unit_pattern"], name or ""))


OPEN_TYPES = ("招標公告", "公開取得", "公開徵求", "更正公告", "限制性招標")
CLOSED_TYPES = ("決標", "無法決標", "撤銷", "廢標", "暫停")


def is_open_type(t):
    return any(x in t for x in OPEN_TYPES) and not any(x in t for x in CLOSED_TYPES) and "閱覽" not in t


# ---------------- 資格判斷 ----------------
def has_any(text, words):
    return [w for w in words if w in text]


def judge(t):
    """回傳 {firm代號: 符合原因}。先看廠商資格摘要寫的營業項目，沒寫才用案名推定。"""
    title, qual, cat = t["title"], t.get("qual", ""), t.get("category", "")
    budget = t.get("budget")
    if has_any(title, CFG["exclude_words"]):
        return {}, ""
    items = CFG["items"]  # code -> {name, words}
    named = {code for code, it in items.items() if has_any(qual, [code] + it["words"])}
    basis = "資格摘要"
    if not named:
        basis = "案名推定"
        for rule in CFG["title_rules"]:
            if has_any(title, rule["words"]) and (not rule.get("category") or rule["category"] in cat or not cat):
                named |= set(rule["codes"])
        if not named:
            return {}, ""
    res = {}
    for fid, f in CFG["firms"].items():
        ok = [c for c in f["items"] if c in named]
        if not ok:
            continue
        cap = CFG.get("caps", {})
        # 土木包工業有承攬金額上限；只靠這一項時超過就不算
        if ok == ["E102011"] and budget and budget > cap.get("E102011", 7_200_000):
            continue
        res[fid] = [f"{c} {items[c]['name']}" + (f"（{items[c]['note']}）" if items[c].get("note") else "") for c in ok]
    return res, basis


# ---------------- 抓資料 ----------------
def fetch_detail(unit_id, job):
    j = get(f"{API}/tender?unit_id={requests.utils.quote(unit_id)}&job_number={requests.utils.quote(job)}")
    if j is None:
        return None  # 讀取失敗，下次再試
    return j.get("records") or []


def maybe_relevant(title):
    if not title or has_any(title, CFG["exclude_words"]):
        return False
    words = [w for r in CFG["title_rules"] for w in r["words"]] + CFG.get("extra_title_words", [])
    return bool(has_any(title, words))


def update(state):
    from concurrent.futures import ThreadPoolExecutor
    days = CFG.get("days_back", 30)
    seen = {}
    for i in range(days):
        d = (NOW.date() - dt.timedelta(days=i)).strftime("%Y%m%d")
        j = get(f"{API}/listbydate?date={d}")
        for r in (j or {}).get("records") or []:
            if unit_ok(r.get("unit_name")):
                key = f"{r.get('unit_id')}|{r.get('job_number')}"
                b = r.get("brief") or {}
                e = seen.setdefault(key, {"types": set(), "title": "", "unit": r.get("unit_name", ""), "date": d})
                e["types"].add(b.get("type", ""))
                e["title"] = e["title"] or b.get("title", "")
        time.sleep(0.3)
    print(f"近 {days} 天相關機關公告 {len(seen)} 案", file=sys.stderr, flush=True)

    tenders = state.setdefault("tenders", {})
    todo = []
    for key, e in seen.items():
        old = tenders.get(key)
        if old and (old.get("closed") or (old.get("fetched") == TODAY and not old.get("pending"))):
            continue
        if not old and not maybe_relevant(e["title"]):
            continue
        if not old and not any(is_open_type(t) for t in e["types"]):
            continue
        todo.append(key)
    print(f"要讀細節 {len(todo)} 案", file=sys.stderr, flush=True)

    def one(key):
        unit_id, job = key.split("|", 1)
        return key, fetch_detail(unit_id, job)

    deadline = time.time() + CFG.get("detail_budget_sec", 1200)
    done, failed = 0, []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for key, recs in ex.map(one, todo):
            done += 1
            if done % 20 == 0:
                print(f"  {done}/{len(todo)}，失敗 {len(failed)}", file=sys.stderr, flush=True)
            if recs is None:
                failed.append(key)
            elif recs:
                apply_detail(tenders, key, recs)
    # 失敗的慢慢重試
    still = []
    for key in failed:
        if time.time() > deadline:
            still.append(key)
            continue
        time.sleep(1.5)
        _, recs = one(key)
        if recs is None:
            still.append(key)
        elif recs:
            apply_detail(tenders, key, recs)
    # 還是讀不到的先用公告清單上的案名列出來，不讓它漏掉
    for key in still:
        e = seen[key]
        if key not in tenders:
            tenders[key] = {"first_seen": TODAY, "unit": e["unit"], "job": key.split("|", 1)[1],
                            "title": e["title"], "pending": True, "listed": e["date"]}
    print(f"讀細節失敗 {len(failed)}，重試後仍失敗 {len(still)}", file=sys.stderr, flush=True)
    return state


def apply_detail(tenders, key, recs):
    job = key.split("|", 1)[1]
    old = tenders.get(key)
    recs.sort(key=lambda r: str(r.get("date", "")))
    last_type = (recs[-1].get("brief") or {}).get("type", "")
    bid = None
    for r in reversed(recs):
        if is_open_type((r.get("brief") or {}).get("type", "")) and r.get("detail"):
            bid = r
            break
    if not bid:
        return
    dtl = bid["detail"]
    t = old or {"first_seen": TODAY}
    t.pop("pending", None)
    budget = money(field(dtl, "預算金額")) or money(field(dtl, "預計金額"))
    bond_amt = money(field(dtl, "押標金額度"))
    bond_yes = field(dtl, "是否須繳納押標金")
    t.update({
        "unit": bid.get("unit_name") or field(dtl, "機關名稱"),
        "job": job,
        "title": field(dtl, "標案名稱") or (bid.get("brief") or {}).get("title", ""),
        "category": field(dtl, "標的分類"),
        "method": field(dtl, "招標方式"),
        "level": field(dtl, "採購金額級距"),
        "budget": budget,
        "deadline": field(dtl, "截止投標"),
        "open_time": field(dtl, "開標時間"),
        "bond": (f"{bond_amt:,} 元" if bond_amt and bond_amt >= 1000 else field(dtl, "押標金額度") if bond_amt else ("要繳" if bond_yes.startswith("是") else ("免" if bond_yes.startswith("否") else ""))),
        "place": field(dtl, "履約地點"),
        "qual": field(dtl, "廠商資格摘要"),
        "announce": field(dtl, "公告日"),
        "url": dtl.get("url") or bid.get("url") or "",
        "last_type": last_type,
        "fetched": TODAY,
    })
    if any(x in last_type for x in CLOSED_TYPES):
        t["closed"] = TODAY
        t["closed_why"] = last_type
    tenders[key] = t


# ---------------- 網頁 ----------------
def band_of(b):
    if b is None:
        return len(CFG["bands"])  # 金額未公開
    for i, (lo, hi, _) in enumerate(CFG["bands"]):
        if (lo is None or b > lo) and (hi is None or b <= hi):
            return i
    return len(CFG["bands"])


def wan(b):
    if b is None:
        return "未公開"
    return f"{b / 10000:,.1f} 萬".replace(".0 萬", " 萬")


def needs_of(qual):
    """從廠商資格摘要抓出要另外領的執照／證書（營業項目已另外比對），顯示在卡片上。"""
    q = (qual or "").replace("⼟⽊包⼯業", "土木包工業")
    out = []
    m = re.search(r"([甲乙丙])級電器承裝業", q)
    if m:
        out.append(f"{m.group(1)}級電器承裝業")
    elif "電器承裝業" in q:
        out.append("電器承裝業")
    if "樹木修剪" in q and ("證書" in q or "證照" in q):
        out.append("樹木修剪合格證書")
    if "廢棄物清除" in q:
        out.append("廢棄物清除許可")
    if "冷凍空調" in q:
        out.append("冷凍空調業")
    if "自來水管承裝" in q:
        out.append("自來水管承裝商")
    if "消防" in q and "設備" in q:
        out.append("消防設備業")
    return out


def region_of(unit, place=""):
    for k, v in CFG["regions"].items():
        if re.search(v["pattern"], unit or "") and (not v.get("place") or re.search(v["place"], f"{unit or ''} {place or ''}")):
            return k
    return "T"


def short_unit(u):
    u = re.sub(r"^(臺南市|高雄市)(?=.+區公所$)", "", u or "")
    u = re.sub(r"^臺南市政府", "台南市", u)
    u = re.sub(r"^高雄市政府", "高雄市", u)
    return re.sub(r"^財政部國有財產署", "國產署", u)


def render_page(tpl, data, title="", force="", head=""):
    page = tpl.replace("/*DATA*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    page = page.replace('/*FORCE*/""', json.dumps(force))
    page = page.replace("<!--HEAD-->", head)
    if title:
        page = page.replace("/*TITLE*/區公所標案追蹤", title)
    return page.replace("/*TITLE*/", "")


def write_today(data):
    """不用 JS 就能讀的今日清單（給提醒用）：today.txt 與 today.json。"""
    soon_cut = (NOW + dt.timedelta(days=CFG.get("soon_days", 3))).isoformat()
    items = []
    for r in sorted((r for r in data["rows"] if not r["closed"]), key=lambda r: r["dl"] or "9999"):
        b = r["budget"]
        items.append({
            "title": r["title"], "unit": r["unit"], "job": r["job"],
            "budget": b, "budget_text": "金額未公開" if b is None else f"{b / 10000:,.1f}萬",
            "deadline": r["deadline"], "deadline_iso": r["dl"],
            "firms": [CFG["firms"][k]["label"] for k in sorted(r["firms"])],
            "needs": r.get("needs") or [], "new_today": bool(r["new"]),
            "closing_3days": bool(r["dl"]) and r["dl"] < soon_cut, "url": r.get("url") or "",
        })
    out = {"updated": data["updated"], "count": len(items),
           "new_today": sum(i["new_today"] for i in items),
           "closing_3days": sum(i["closing_3days"] for i in items), "items": items}
    (OUT.parent / "today.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"區公所標案今日清單（{data['updated']} 更新）",
             f"可投未截止 {out['count']} 件；今天新出現 {out['new_today']} 件；3 天內截止 {out['closing_3days']} 件",
             "欄位：名稱｜機關｜預算｜截止｜可投公司｜標記｜公告連結", ""]
    for i in items:
        tags = [t for t, on in (("今天新", i["new_today"]), ("3天內截止", i["closing_3days"])) if on]
        if i["needs"]:
            tags.append("需：" + "、".join(i["needs"]))
        lines.append("｜".join(str(x or "-") for x in [i["title"], i["unit"], i["budget_text"], i["deadline"] or "看公告",
                                "、".join(i["firms"]), "、".join(tags), i["url"]]))
    (OUT.parent / "today.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_widget_page():
    src = (ROOT / "tenders_widget.js").read_text(encoding="utf-8")
    tpl = (ROOT / "tenders_widget_page.html").read_text(encoding="utf-8")
    out = OUT.parent / "widget"
    out.mkdir(parents=True, exist_ok=True)
    (out / "tenders-widget.js").write_text(src, encoding="utf-8")
    (out / "index.html").write_text(tpl.replace("/*CODE*/", html.escape(src)), encoding="utf-8")


def fetched_at(state):
    """顯示的更新時間用最後一次抓資料的時間，不是重產網頁的時間。"""
    try:
        return dt.datetime.fromisoformat(state["updated"]).astimezone(TW).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return NOW.strftime("%Y-%m-%d %H:%M")


def build(state):
    rows = []
    for key, t in state.get("tenders", {}).items():
        firms, basis = judge(t)
        needs = needs_of(t.get("qual"))
        firms = {k: v for k, v in firms.items()
                 if not set(needs) & set(CFG["firms"][k].get("lacks", []))}
        rg = region_of(t.get("unit", ""), t.get("place", ""))
        firms = {k: v for k, v in firms.items()
                 if rg in CFG["firms"][k].get("region_order", CFG["default_region_order"])}
        if not firms:
            continue
        dl = roc_dt(t.get("deadline"))
        closed = bool(t.get("closed")) or (dl is not None and dl < NOW)
        if t.get("pending") and t.get("listed", "") < (NOW - dt.timedelta(days=21)).strftime("%Y%m%d"):
            continue
        rows.append({**t, "key": key, "firms": firms, "basis": basis,
                     "dl": dl.isoformat() if dl else "", "closed": closed,
                     "band": band_of(t.get("budget")), "rg": rg, "new": t.get("first_seen") == TODAY, "needs": needs})
    keep_days = CFG.get("archive_days", 14)
    cutoff = (NOW - dt.timedelta(days=keep_days)).isoformat()
    rows = [r for r in rows if not r["closed"] or (r["dl"] or r.get("closed", "")) >= cutoff[:10]]
    rows.sort(key=lambda r: r["dl"] or "9999")
    data = {
        "updated": fetched_at(state),
        "bands": [b[2] for b in CFG["bands"]] + ["金額未公開"],
        "firms": {k: {"label": v["label"], "items": [f"{c} {CFG['items'][c]['name']}" for c in v["items"]],
                      "extra": v.get("extra", []), "region_order": v.get("region_order", CFG["default_region_order"])}
                  for k, v in CFG["firms"].items()},
        "regions": CFG["regions"],
        "region_order": CFG["default_region_order"],
        "units": CFG["units_label"],
        "rows": [{k: r.get(k) for k in ("unit", "job", "title", "budget", "deadline", "open_time", "bond", "place",
                                        "category", "method", "url", "firms", "basis", "dl", "closed", "band", "new",
                                        "first_seen", "qual", "closed_why", "pending", "needs", "rg")} for r in rows],
    }
    tpl = (ROOT / "tenders_template.html").read_text(encoding="utf-8")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render_page(tpl, data), encoding="utf-8")
    for k, app in CFG.get("apps", {}).items():
        d = dict(data)
        d["firms"] = {k: data["firms"][k]}
        d["region_order"] = data["firms"][k]["region_order"]
        d["rows"] = [{**r, "firms": {k: r["firms"][k]}} for r in data["rows"] if k in r["firms"]]
        out = OUT.parent / app["slug"]
        out.mkdir(parents=True, exist_ok=True)
        head = ('<link rel="manifest" href="manifest.webmanifest">\n'
                f'<meta name="theme-color" content="{app["color"]}">\n'
                '<meta name="apple-mobile-web-app-capable" content="yes">\n'
                '<meta name="mobile-web-app-capable" content="yes">\n'
                f'<meta name="apple-mobile-web-app-title" content="{app["short"]}">\n'
                '<link rel="apple-touch-icon" href="apple-touch-icon.png">\n'
                '<link rel="icon" href="icon-192.png">')
        (out / "index.html").write_text(render_page(tpl, d, title=app["heading"], force=k, head=head), encoding="utf-8")
        man = {"name": app["title"], "short_name": app["short"], "start_url": "./", "scope": "./",
               "display": "standalone", "background_color": "#f6f7f9", "theme_color": app["color"], "lang": "zh-Hant",
               "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
                         {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]}
        def wan_txt(b):
            if b is None:
                return "未公開"
            w = b / 10000
            return f"{round(w):,}萬" if w >= 100 else f"{round(w, 1):g}萬"
        open_rows = [r for r in d["rows"] if not r["closed"] and r["dl"]]
        wdays = CFG.get("widget_days", 7)
        soon_cut = (NOW + dt.timedelta(days=wdays)).isoformat()
        widget = {"firm": app["title"], "updated": data["updated"], "days": wdays, "page": f"{app['slug']}/",
                  "counts": {"open": len(open_rows), "soon": sum(1 for r in open_rows if r["dl"] < soon_cut),
                             "new": sum(1 for r in open_rows if r["new"])},
                  "items": [{"title": re.sub(r"^(臺南市|高雄市)", "", re.sub(r"^[（(]?1\d\d[)）]?(年度|年)?", "", r["title"] or "")).strip() or r["title"], "unit": short_unit(r["unit"]),
                             "amount": wan_txt(r["budget"]), "dl": r["dl"], "new": r["new"],
                             "needs": "、".join(r.get("needs") or []), "url": r["url"]}
                            for r in sorted(open_rows, key=lambda r: r["dl"])]}
        (out / "widget.json").write_text(json.dumps(widget, ensure_ascii=False), encoding="utf-8")
        (out / "manifest.webmanifest").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    build_widget_page()
    write_today(data)
    n_open = sum(1 for r in rows if not r["closed"])
    print(f"網頁：可投且未截止 {n_open} 案，共列 {len(rows)} 案", file=sys.stderr)
    return data


def notify(state, data, test=False):
    """每天第一次成功更新後，用 ntfy.sh 推播給訂閱的人（展耀、鑫富各一個主題）。"""
    if not test and state.get("notified") == TODAY:
        return False
    rows = [r for r in data["rows"] if not r["closed"]]
    keys = {f"{r['unit']}|{r['job']}" for r in rows}
    seen = state.get("announced")
    if seen is None:  # 第一次：之前的都當作已通知，只算今天新出現的
        seen = [k for k in keys if not any(r["new"] for r in rows if f"{r['unit']}|{r['job']}" == k)]
    seen = set(seen)
    sent = False
    for k, f in CFG["firms"].items():
        topic = (os.environ.get(f.get("ntfy_env") or "") or "").strip()  # 主題名稱放在 GitHub Secrets，不寫在程式庫
        app = CFG.get("apps", {}).get(k)
        if not topic or not app:
            continue
        mine = [r for r in rows if k in r["firms"]]
        new = sorted((r for r in mine if f"{r['unit']}|{r['job']}" not in seen), key=lambda r: r["dl"] or "9")
        today_close = [r for r in mine if (r["dl"] or "").startswith(TODAY)]
        soon_cut = (NOW + dt.timedelta(days=3)).isoformat()
        soon = [r for r in mine if r["dl"] and r["dl"] < soon_cut]
        def line(r):
            b = r["budget"]
            amt = "金額未公開" if b is None else f"{b / 10000:,.0f}萬" if b >= 1000000 else f"{b / 10000:.1f}萬"
            unit = short_unit(r["unit"])
            return f"• {r['title']}｜{unit}｜{amt}｜截止 {r['deadline'] or '看公告'}"
        msg = []
        if new:
            msg.append(f"新出現 {len(new)} 件：")
            msg += [line(r) for r in new[:5]]
            if len(new) > 5:
                msg.append(f"…還有 {len(new) - 5} 件")
        else:
            msg.append("今天沒有新出現的標案。")
        if today_close:
            msg.append(f"今天截止 {len(today_close)} 件：")
            msg += [line(r) for r in today_close[:3]]
        msg.append(f"3 天內截止共 {len(soon)} 件，可投共 {len(mine)} 件。")
        title = f"{'【測試】' if test else ''}{f['label']}標案：新 {len(new)} 件・今天截止 {len(today_close)} 件"
        body = {"topic": topic, "title": title, "message": "\n".join(msg),
                "click": f"https://as12372000-debug.github.io/tw-daily/tenders/{app['slug']}/",
                "tags": ["clipboard"], "priority": 4 if today_close or new else 3}
        try:
            r = requests.post("https://ntfy.sh/", json=body, timeout=20)
            print(f"ntfy {f['label']}：{r.status_code}", file=sys.stderr)
            sent = sent or r.ok
        except Exception as e:
            print(f"ntfy {f['label']} 失敗：{e}", file=sys.stderr)
    if sent and not test:
        state["notified"] = TODAY
        state["announced"] = sorted(keys)
    return sent and not test


def main():
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if "build-only" not in sys.argv:
        state = update(state)
        state["updated"] = NOW.isoformat()
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    data = build(state)
    if "notify-test" in sys.argv:
        notify(state, data, test=True)
    elif "build-only" not in sys.argv and notify(state, data):
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
