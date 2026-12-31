"""台股選股網頁（只分析，不下單，不用任何外部 AI）。

每個交易日早上（python stock_ai.py）：
抓上市＋上櫃收盤 → 1 機會掃描員挑 3–5 檔 → 2 新聞分析員（台灣＋美國公開 RSS 標題、重大訊息）
→ 3 市場情緒員（新聞熱度和正負面字數）→ 4 圖表分析員（支撐壓力、進場、停損、目標）
→ 5 風險管理員（部位、相關性、量太小）→ 規則初篩。
輸出 docs/stock-ai/ 的網頁、today.txt、today.json，再用 ntfy 推到手機。
6 最終決策員是股市交易員頻道的 Claude 讀 today.txt 寫幾句判斷，這支程式不做。

推播主題放 GitHub Secret NTFY_TOPIC_STOCK；帳戶金額放 STOCK_ACCOUNT（沒填就只顯示百分比）。
離線測試：python test_stock_ai.py
"""
import datetime as dt
import html
import json
import math
import os
import re
import sys
import time

import requests

import daily
from daily import DATA, DOCS, ROOT, TW, get, load_json, n, roc_to_iso, save_json

SA = DATA / "stock_ai"
PAGE_DIR = DOCS / "stock-ai"
NOW = lambda: dt.datetime.now(TW)  # noqa: E731
AI_TIMEOUT = 120


# ---------------- 設定 ----------------
def cfg_all():
    c = load_json(ROOT / "config.json", {}) or {}
    return c, c.get("stock_ai") or {}


def account_twd(sa=None):
    """本金：GitHub Secret STOCK_ACCOUNT 優先，沒有就用 config.json 的 stock_ai.account_twd。"""
    raw = re.sub(r"[^\d.]", "", os.getenv("STOCK_ACCOUNT", "") or str((sa or {}).get("account_twd") or ""))
    try:
        v = float(raw)
        return v if v > 0 else None
    except ValueError:
        return None


# ---------------- 資料 ----------------
def pick(r, *keys):
    for k in keys:
        if k in r and r[k] not in (None, ""):
            return r[k]
    return None


def fetch_tpex():
    """櫃買中心 OpenAPI 上櫃收盤行情。欄位名稱用候選清單找，改名時比較不會壞。"""
    j = get("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes")
    if not isinstance(j, list) or not j:
        return {}, None
    out, date = {}, None
    for r in j:
        code = str(pick(r, "SecuritiesCompanyCode", "Code", "代號") or "").strip()
        close = n(pick(r, "Close", "ClosingPrice", "收盤"))
        if not code or close is None:
            continue
        shares = n(pick(r, "TradingShares", "TradeVolume", "TradingVolume", "成交股數")) or 0
        amount = n(pick(r, "TransactionAmount", "TradeValue", "成交金額")) or 0
        out[code] = dict(name=str(pick(r, "CompanyName", "Name", "名稱") or "").strip(), close=close,
                         chg=n(pick(r, "Change", "漲跌")) or 0.0, open=n(pick(r, "Open", "OpeningPrice", "開盤")),
                         vol=shares / 1000, value=amount / 1e8, market="櫃")
        if not date and pick(r, "Date", "日期"):
            date = roc_to_iso(pick(r, "Date", "日期"))
    return out, date


def is_holiday(day):
    j = get("https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule", tries=2)
    for r in j if isinstance(j, list) else []:
        if roc_to_iso(pick(r, "Date", "日期") or "") == day:
            name = str(pick(r, "Name", "名稱") or "")
            if "開始交易" not in name and "最後交易" not in name:
                return True
    return False


def load_history(kind, before):
    d = DATA / kind
    files = sorted(p for p in d.glob("*.json") if p.stem < before) if d.exists() else []
    return [(p.stem, load_json(p, {}) or {}) for p in files[-79:]]


DATES = {}


def today_quotes():
    """回傳 (資料日期, {代號: 報價}, 歷史 [(日期, {代號: [收, 張, 億]})])。上市＋上櫃合併。
    證交所和櫃買更新時間不同，兩邊日期可能差一天，所以每檔記自己的日期，算指標時只用該日期之前的歷史。"""
    twse, d1 = daily.fetch_prices()
    tpex, d2 = fetch_tpex()
    print(f"上市 {len(twse or {})} 檔（{d1}）、上櫃 {len(tpex or {})} 檔（{d2}）")
    DATES.update(twse=d1, tpex=d2)
    day = max(d for d in (d1, d2) if d) if (d1 or d2) else None
    if not day:
        return None, {}, []
    today = {}
    for c, p in (twse or {}).items():
        today[c] = dict(p, market="市", date=d1)
    if tpex and d2:
        for c, p in tpex.items():
            today[c] = dict(p, date=d2)
        save_json(DATA / "tpex" / f"{d2}.json",
                  {c: [p["close"], round(p["vol"]), round(p["value"], 3)] for c, p in tpex.items()})
        for old in sorted((DATA / "tpex").glob("*.json"))[:-80]:
            old.unlink()
    hist = {}
    for kind in ("prices", "tpex"):
        for dd, snap in load_history(kind, day):
            hist.setdefault(dd, {}).update(snap)
    return day, today, sorted(hist.items())


# ---------------- 指標 ----------------
def series(code, today, hist):
    cut = today[code].get("date") or "9999"
    closes = [snap[code][0] for d, snap in hist if code in snap and d < cut]
    vols = [snap[code][1] for d, snap in hist if code in snap and d < cut]
    return closes + [today[code]["close"]], vols + [today[code]["vol"]]


def ema(xs, k):
    if len(xs) < k:
        return []
    a, out = 2 / (k + 1), [sum(xs[:k]) / k]
    for x in xs[k:]:
        out.append(out[-1] + a * (x - out[-1]))
    return out


def rsi(closes, k=14):
    if len(closes) < k + 1:
        return None
    gains = [max(closes[i] - closes[i - 1], 0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0) for i in range(1, len(closes))]
    ag, al = sum(gains[:k]) / k, sum(losses[:k]) / k
    for g, l in zip(gains[k:], losses[k:]):
        ag, al = (ag * (k - 1) + g) / k, (al * (k - 1) + l) / k
    return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


def macd_hist(closes):
    """回傳最後兩天的 MACD 柱狀體（12, 26, 9）；資料不夠回傳 None。"""
    e12, e26 = ema(closes, 12), ema(closes, 26)
    if not e26:
        return None
    dif = [a - b for a, b in zip(e12[-len(e26):], e26)]
    sig = ema(dif, 9)
    if len(sig) < 2:
        return None
    h = [a - b for a, b in zip(dif[-len(sig):], sig)]
    return h[-2], h[-1]


def sma(xs, k):
    return sum(xs[-k:]) / k if len(xs) >= k else None


def indicators(closes):
    """布林通道、KD（只有收盤價，用收盤價近似）、技術分數 0–100。
    技術分數的配分參考 kevin801221/stock-strategies-only（MIT）的做法：均線、布林、KD、MACD 各 25 分；程式是自己寫的。"""
    px = closes[-1]
    out = dict(tech=0, parts={})
    m20, m60 = sma(closes, 20), sma(closes, 60)
    pts = 25 if (m20 and m60 and px > m20 > m60) else 12 if (m20 and px > m20) else 0
    out["parts"]["均線"] = pts
    if len(closes) >= 20:
        w = closes[-20:]
        sd = (sum((x - m20) ** 2 for x in w) / 20) ** 0.5
        up, lo = m20 + 2 * sd, m20 - 2 * sd
        out.update(boll_up=round(up, 2), boll_mid=round(m20, 2), boll_lo=round(lo, 2))
        rebound = len(closes) >= 2 and px > closes[-2]
        b = 25 if (lo and px <= lo * 1.03 and rebound) else 10 if px < m20 else 5 if px <= up else 0
        out["parts"]["布林"] = b
        out["boll_pos"] = "超過上緣（短線漲多）" if px > up else "跌到下緣附近" if px <= lo * 1.03 else "在通道中間"
    if len(closes) >= 9:
        k = d = 50.0
        for i in range(8, len(closes)):
            w = closes[i - 8:i + 1]
            hi, lo9 = max(w), min(w)
            rsv = 50 if hi == lo9 else (closes[i] - lo9) / (hi - lo9) * 100
            k = k * 2 / 3 + rsv / 3
            d = d * 2 / 3 + k / 3
        out.update(kd_k=round(k, 1), kd_d=round(d, 1))
        out["parts"]["KD"] = 25 if (k > d and k < 80) else 10 if k > d else 0
    mh = macd_hist(closes)
    if mh:
        out["parts"]["MACD"] = 25 if (mh[1] > 0 and mh[1] >= mh[0]) else 15 if mh[1] > 0 else 0
    out["tech"] = sum(out["parts"].values())
    out["tech_max"] = 25 * len(out["parts"])
    return out


def tick(price):
    return 0.01 if price < 10 else 0.05 if price < 50 else 0.1 if price < 100 else 0.5


def rt(x, ref=None):
    t = tick(ref or x)
    return round(round(x / t) * t, 2)


def in_universe(code):
    return bool(re.fullmatch(r"\d{4}", code) and not code.startswith("00")) or bool(re.fullmatch(r"00\d{2,4}[A-Z]?", code))


# ---------------- 角色 1：機會掃描員（規則，不用 AI） ----------------
def scan(today, hist, sc):
    lo, hi = sc.get("price_band", [5, 20])
    out, counted = [], 0
    for code, p in today.items():
        if not in_universe(code) or not lo <= p["close"] <= hi:
            continue
        if code.startswith("00") and (code.endswith("B") or "債" in p.get("name", "")):
            continue  # 債券 ETF 波動太小，不適合短線，不列入
        closes, vols = series(code, today, hist)
        prev_v = vols[:-1][-20:]
        if len(prev_v) < 5:
            continue
        avgv = sum(prev_v) / len(prev_v)
        if avgv < sc.get("min_avg_lots", 1000):
            continue
        counted += 1
        prev_close = closes[-2] if len(closes) >= 2 else p["close"] - p["chg"]
        pct = (p["close"] / prev_close - 1) * 100 if prev_close else 0
        gap = ((p["open"] / prev_close - 1) * 100) if p.get("open") and prev_close else 0
        vr = p["vol"] / avgv if avgv else 0
        r = rsi(closes)
        mh = macd_hist(closes)
        aligned = r is not None and mh is not None and 50 <= r <= 75 and mh[1] > 0 and mh[1] > mh[0]
        ma20 = sma(closes, 20)
        why, score = [], 0
        if vr >= sc.get("vol_mult", 2.0):
            score += 2
            why.append(f"量 {vr:.1f} 倍")
        if gap >= 2:
            score += 1
            why.append(f"跳空 {gap:+.1f}%")
        if pct >= 5:
            score += 1
            why.append(f"急漲 {pct:+.1f}%")
        if aligned:
            score += 2
            why.append(f"RSI {r:.0f}＋MACD 翻多同向")
        if ma20 and p["close"] > ma20:
            score += 1
            why.append("站上 20 日線")
        if pct < 0:  # 只找偏多的機會；下跌的爆量不列
            continue
        if score >= 3 and (vr >= sc.get("vol_mult", 2.0) or aligned):
            ind = indicators(closes)
            out.append(dict(ind=ind, code=code, name=p["name"], market=p.get("market", ""), close=p["close"], pct=round(pct, 2),
                            vol=round(p["vol"]), avg_vol=round(avgv), vol_ratio=round(vr, 2), gap=round(gap, 2),
                            rsi=None if r is None else round(r, 1),
                            macd=None if mh is None else [round(mh[0], 4), round(mh[1], 4)],
                            score=score, why=why, etf=code.startswith("00")))
    out.sort(key=lambda x: (-x["score"], -x["ind"]["tech"], -x["vol_ratio"]))
    return out[:sc.get("top_n", 5)], counted


# ---------------- 角色 4：圖表分析員的數字（程式算，AI 只解說） ----------------
def chart_numbers(c, today, hist, sc):
    closes, _ = series(c["code"], today, hist)
    px = closes[-1]
    prev = closes[:-1]
    look = prev[-20:] or [px]
    support = min(prev[-10:] or [px])
    resistance = max(look)
    moves = [abs(closes[i] - closes[i - 1]) for i in range(max(1, len(closes) - 14), len(closes))]
    swing = sum(moves) / len(moves) if moves else px * 0.02
    ma5 = sma(closes, 5)
    entry_hi = min(px, ma5) if ma5 else px  # 不追高：等回到 5 日線附近
    entry_lo = max(support, entry_hi - swing)
    entry = (entry_hi + entry_lo) / 2
    stop = min(support - 0.5 * swing, entry - 1.5 * swing)
    if resistance > entry * 1.01:
        target, basis = resistance, "前 20 日高點"
    else:  # 已經突破：用區間高度往上量
        target, basis = px + (resistance - min(look)), "突破後量幅"
    risk = max(entry - stop, tick(px))
    rr = (target - entry) / risk
    ma = {k: sma(closes, k) for k in (5, 20, 60)}
    if ma[5] and ma[20]:
        trend = "多頭排列" if px > ma[5] > ma[20] else "空頭排列" if px < ma[5] < ma[20] else "盤整"
    else:
        trend = "資料不足"
    weekly = closes[::-5][::-1]
    wtrend = ("週線向上" if weekly[-1] > sum(weekly[-4:]) / 4 else "週線向下") if len(weekly) >= 6 else "週線資料不足"
    return dict(price=px, support=rt(support, px), resistance=rt(resistance, px), entry=[rt(entry_lo, px), rt(entry_hi, px)],
                stop=rt(stop, px), target=rt(target, px), target_basis=basis, rr=round(rr, 2),
                invalidation=f"收盤跌破 {rt(stop, px)} 就不成立", trend=trend, weekly=wtrend,
                ma5=ma[5] and round(ma[5], 2), ma20=ma[20] and round(ma[20], 2), ma60=ma[60] and round(ma[60], 2),
                days=len(closes))


# ---------------- 角色 2、3：新聞和熱度（公開 RSS，不用 AI） ----------------
def headlines(sources):
    try:
        return daily.digest(daily.collect(sources))
    except Exception:  # noqa: BLE001
        return None


def top_titles(dg, k=4):
    return [dict(title=c["title"], link=c["link"], tone=c["tone"], media=len(c["srcs"]) or 1)
            for c in ((dg or {}).get("clusters") or [])[:k]]


def role_news(picks):
    tw = headlines(daily.TW_MARKET_SOURCES)
    us = headlines(daily.US_MARKET_SOURCES)
    codes = {c["code"] for c in picks}
    try:
        anns = [a for a in daily.fetch_announcements() if a["code"] in codes]
    except Exception:  # noqa: BLE001
        anns = []
    stocks = {}
    for c in picks:
        dg = headlines(daily.stock_sources(c["code"], c["name"])) or {}
        mine = [a for a in anns if a["code"] == c["code"]]
        pos = (dg.get("pos") or 0) + sum(1 for a in mine if daily.tone(a["title"]) == "+")
        neg = (dg.get("neg") or 0) + sum(1 for a in mine if daily.tone(a["title"]) == "-")
        n_items = len(dg.get("clusters") or []) + len(mine)
        if not n_items:
            tag = "無消息"
        elif neg > pos:
            tag = "利空"
        elif pos > neg:
            tag = "已反映" if c["pct"] >= 5 else "利多"
        else:
            tag = "中性"
        first = (mine[0]["title"] if mine else (dg.get("clusters") or [{}])[0].get("title", "")) if n_items else ""
        stocks[c["code"]] = dict(tag=tag, text=first[:60], pos=pos, neg=neg, count=dg.get("total") or 0,
                                 media=len(dg.get("media") or []), clusters=n_items,
                                 titles=top_titles(dg, 3), anns=[a["title"] for a in mine][:3])

    def market(dg, label):
        if not dg or not dg.get("total"):
            return f"{label}：抓不到新聞"
        lean = "偏多" if dg["pos"] > dg["neg"] else "偏空" if dg["neg"] > dg["pos"] else "中性"
        return f"{label}：{daily.digest_summary(dg)}，標題字面{lean}"
    return dict(ok=bool(tw or us or any(v["count"] for v in stocks.values())),
                market="\n".join([market(us, "美國"), market(tw, "台灣")]),
                tw=top_titles(tw), us=top_titles(us), stocks=stocks, note="")


def role_heat(picks, news):
    """熱度：兩天內有幾則新聞、幾家媒體報導、正負面字數，搭配成交量判斷有沒有炒作跡象。不是社群網站資料。"""
    out = {}
    for c in picks:
        nw = news["stocks"].get(c["code"]) or {}
        cnt = nw.get("count", 0)
        heat = "高" if cnt >= 15 else "中" if cnt >= 5 else "低" if cnt >= 1 else "無"
        score = 50 + 8 * (nw.get("pos", 0) - nw.get("neg", 0)) + (10 if c["vol_ratio"] >= 2 else 0)
        score = max(0, min(100, score))
        hype = heat == "高" and c["vol_ratio"] < 1.5 and not c.get("etf")  # ETF 名稱常出現在一般新聞裡，不算炒作
        why = f"兩天 {cnt} 則新聞、{nw.get('media', 0)} 家媒體，正面 {nw.get('pos', 0)}、負面 {nw.get('neg', 0)}，量 {c['vol_ratio']} 倍"
        out[c["code"]] = dict(score=score, heat=heat, hype=hype, text=why)
    return dict(ok=True, note="", overall="熱度是新聞數量加關鍵字粗分，不是社群網站資料；標題要自己點開看。", stocks=out)


def chart_comment(c, k):
    rr = "划算" if k["rr"] >= 3 else "不划算"
    return (f"日線{k['trend']}、{k['weekly']}；等回到 {k['entry'][0]}–{k['entry'][1]} 再買，"
            f"停損 {k['stop']}、目標 {k['target']}，報酬風險比 {k['rr']}，{rr}。")


# ---------------- 補充資料：公司在做什麼、法人和融資、台指期夜盤 ----------------
INDUSTRY = {
    "01": ("水泥", "做水泥、建材"), "02": ("食品", "做食品、飲料"), "03": ("塑膠", "做塑膠原料和塑化產品"),
    "04": ("紡織", "做布料、紗線、成衣"), "05": ("電機機械", "做馬達、機械設備"), "06": ("電器電纜", "做電線電纜、家電"),
    "08": ("玻璃陶瓷", "做玻璃、陶瓷"), "09": ("造紙", "做紙和紙箱"), "10": ("鋼鐵", "煉鋼、做鋼材"),
    "11": ("橡膠", "做輪胎、橡膠製品"), "12": ("汽車", "做汽車或汽車零件"), "14": ("建材營造", "蓋房子、做營建"),
    "15": ("航運", "海運、空運、貨櫃"), "16": ("觀光餐旅", "飯店、餐飲、旅遊"), "17": ("金融保險", "銀行、保險、證券"),
    "18": ("貿易百貨", "百貨、零售、貿易"), "19": ("綜合", "多角化經營"), "20": ("其他", "其他產業"),
    "21": ("化學", "做化學材料"), "22": ("生技醫療", "藥品、醫材、生技"), "23": ("油電燃氣", "賣油、電、瓦斯"),
    "24": ("半導體", "做晶片或晶片相關"), "25": ("電腦週邊", "做電腦、伺服器和週邊"),
    "26": ("光電", "做面板、LED、鏡頭等光學電子"), "27": ("通信網路", "做網通設備、電信服務"),
    "28": ("電子零組件", "做被動元件、連接器、電路板等零件"), "29": ("電子通路", "代理、批發電子零件"),
    "30": ("資訊服務", "做軟體、系統整合"), "31": ("其他電子", "其他電子產品"), "32": ("文化創意", "文創、遊戲、媒體"),
    "33": ("農業科技", "農業相關"), "34": ("電子商務", "網路購物、電商"), "35": ("綠能環保", "太陽能、風電、環保"),
    "36": ("數位雲端", "雲端、數位服務"), "37": ("運動休閒", "運動用品、休閒"), "38": ("居家生活", "家居、生活用品"),
}


def fetch_about(picks):
    """每檔一句話：屬於哪個產業、大概在做什麼。上市用證交所、上櫃用櫃買的公司基本資料（公開免費）。"""
    need = {c["code"] for c in picks if not c.get("etf")}
    found = {}
    for url in ("https://openapi.twse.com.tw/v1/opendata/t187ap03_L",
                "https://www.tpex.org.tw/openapi/v1/mopsfe_t187ap03_O"):
        if not need - set(found):
            break
        j = get(url, tries=2)
        for r in j if isinstance(j, list) else []:
            code = str(pick(r, "公司代號", "SecuritiesCompanyCode", "CompanyCode") or "").strip()
            if code in need:
                ind = str(pick(r, "產業別", "SecuritiesIndustryCode", "IndustryCode") or "").strip().zfill(2)
                found[code] = INDUSTRY.get(ind)
    out = {}
    for c in picks:
        if c.get("etf") and (c["code"][-1] in "LR" or any(w in c["name"] for w in ("正2", "反1", "槓桿", "反向"))):
            out[c["code"]] = "槓桿或反向 ETF：漲跌是指數的 2 倍或反過來，風險比一般 ETF 高很多，只適合很短線"
        elif c.get("etf"):
            out[c["code"]] = "ETF：一次買一籃子股票的基金，風險比單一公司分散"
        elif found.get(c["code"]):
            nm, what = found[c["code"]]
            out[c["code"]] = f"{nm}類股，{what}"
        else:
            out[c["code"]] = "產業資料這次沒抓到"
    return out


def finmind(dataset, data_id, start):
    """FinMind 公開 API。沒有 token 也能用（次數較少）；有設 FINMIND_TOKEN 就帶上。失敗就回空清單。"""
    tok = os.getenv("FINMIND_TOKEN", "").strip()
    url = f"https://api.finmindtrade.com/api/v4/data?dataset={dataset}&data_id={data_id}&start_date={start}"
    try:
        r = requests.get(url, headers={"Authorization": f"Bearer {tok}"} if tok else {}, timeout=20)
        j = r.json() if r.status_code == 200 else {}
    except (requests.RequestException, ValueError):
        return []
    return j.get("data") or [] if isinstance(j, dict) else []


def night_futures(sa):
    """台指期夜盤（下午 3 點到隔天清晨 5 點）漲跌，看今天台股開盤順風還逆風。做法參考 stock-strategies-only。"""
    rows = [r for r in finmind("TaiwanFuturesDaily", "TX", (NOW().date() - dt.timedelta(days=6)).isoformat())
            if r.get("trading_session") == "after_market" and re.fullmatch(r"\d{6}", str(r.get("contract_date", "")).strip())]
    if not rows:
        return dict(ok=False, text="台指期夜盤資料這次沒抓到")
    last_day = max(r["date"] for r in rows)
    r = min((x for x in rows if x["date"] == last_day), key=lambda x: x["contract_date"])
    pct = r.get("spread_per")
    if pct is None and r.get("close") and r.get("spread") is not None:
        pct = r["spread"] / (r["close"] - r["spread"]) * 100
    pct = float(pct or 0)
    big, small = sa.get("night_big_pct", 1.5), sa.get("night_small_pct", 0.5)
    lab = ("大漲，開盤順風" if pct >= big else "小漲，偏順風" if pct >= small else "大跌，開盤逆風" if pct <= -big
           else "小跌，偏逆風" if pct <= -small else "持平")
    return dict(ok=True, pct=round(pct, 2), date=last_day, close=r.get("close"),
                text=f"台指期夜盤（{last_day} 清晨收盤）{pct:+.2f}%，{lab}")


def chips(picks):
    """法人買賣超和融資增減（張）。上市先用 tw-daily 已存的證交所資料，其他用 FinMind。"""
    out = {}
    start = (NOW().date() - dt.timedelta(days=8)).isoformat()
    inst_files = sorted((DATA / "inst").glob("*.json")) if (DATA / "inst").exists() else []
    inst_days = [load_json(f, {}) or {} for f in inst_files[-3:]]
    for c in picks:
        code = c["code"]
        foreign = trust = None
        if c.get("market") == "市" and inst_days and any(code in d for d in inst_days):
            foreign = sum((d.get(code) or [0, 0])[0] for d in inst_days)
            trust = sum((d.get(code) or [0, 0])[1] for d in inst_days)
        else:
            rows = finmind("TaiwanStockInstitutionalInvestorsBuySell", code, start)
            if rows:
                days = sorted({r["date"] for r in rows})[-3:]
                net = lambda key: round(sum((r.get("buy", 0) - r.get("sell", 0)) for r in rows  # noqa: E731
                                            if r["date"] in days and key in str(r.get("name", ""))) / 1000)
                foreign, trust = net("Foreign_Investor"), net("Investment_Trust")
        margin = None
        mrows = finmind("TaiwanStockMarginPurchaseShortSale", code, start)
        if mrows:
            last = max(mrows, key=lambda r: r["date"])
            margin = (last.get("MarginPurchaseTodayBalance") or 0) - (last.get("MarginPurchaseYesterdayBalance") or 0)
        txt = []
        if foreign is not None:
            txt.append(f"外資近 3 天 {foreign:+,} 張、投信 {trust:+,} 張")
        if margin is not None:
            txt.append(f"融資昨天 {margin:+,} 張" + ("（散戶借錢買變多）" if margin > 0 else ""))
        out[code] = dict(foreign=foreign, trust=trust, margin=margin, text="；".join(txt) or "籌碼資料這次沒抓到")
    return out


# ---------------- 角色 5：風險管理員（規則） ----------------
def corr(a, b):
    k = min(len(a), len(b))
    if k < 10:
        return None
    a, b = a[-k:], b[-k:]
    ma_, mb = sum(a) / k, sum(b) / k
    va = sum((x - ma_) ** 2 for x in a)
    vb = sum((x - mb) ** 2 for x in b)
    return None if va == 0 or vb == 0 else sum((x - ma_) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def returns(code, today, hist):
    closes, _ = series(code, today, hist)
    closes = closes[-21:]
    return [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes)) if closes[i - 1]]


def costs(shares, entry, exit_px, rk):
    """一買一賣的手續費＋證交稅（零股手續費也有最低收費）。"""
    fee_pct, fee_min = rk.get("fee_pct", 0.1425) / 100, rk.get("fee_min", 20)
    buy_fee = max(fee_min, shares * entry * fee_pct)
    sell_fee = max(fee_min, shares * exit_px * fee_pct)
    tax = shares * exit_px * rk.get("tax_pct", 0.3) / 100
    return buy_fee + sell_fee + tax


def risk_check(picks, charts, today, hist, sa):
    """以本金算每檔能買幾股（零股）、停損會虧多少（含手續費和稅）、費用占下單金額幾 %。"""
    rk = sa.get("risk", {})
    acct = account_twd(sa)
    out = {}
    rets = {c["code"]: returns(c["code"], today, hist) for c in picks}
    for c in picks:
        k = charts[c["code"]]
        entry = k["entry"][1]
        per_share = max(entry - k["stop"], tick(entry))
        warn = []
        if c["avg_vol"] < rk.get("thin_lots", 3000):
            warn.append(f"日均量只有 {c['avg_vol']:,} 張，量偏小，掛單容易買得進賣不掉")
        hi_corr = []
        for o in picks:
            if o["code"] != c["code"]:
                v = corr(rets[c["code"]], rets[o["code"]])
                if v is not None and v >= rk.get("max_corr", 0.7):
                    hi_corr.append(f"{o['code']}（{v:.2f}）")
        if hi_corr:
            warn.append("和 " + "、".join(hi_corr) + " 走勢高度同步，等於押同一邊")
        row = dict(risk_per_share=round(per_share, 2), shares=None, order_twd=None, stop_loss_twd=None,
                   target_gain_twd=None, fee_pct=None, warn=warn)
        if acct:
            risk_twd = acct * rk.get("risk_per_trade_pct", 2) / 100
            cap_twd = acct * rk.get("max_position_pct", 30) / 100
            sh = int(min(risk_twd / per_share, cap_twd / entry, c["avg_vol"] * 1000 * rk.get("max_liquidity_pct", 1) / 100))
            # 停損時含費用的虧損不能超過上限：超過就一次少買一點
            while sh > 0 and sh * per_share + costs(sh, entry, k["stop"], rk) > risk_twd:
                sh -= 1
            if sh >= 1000:
                sh = sh // 1000 * 1000  # 夠一張就用整張買，手續費占比低很多
            if sh >= 1:
                order = sh * entry
                fee = costs(sh, entry, entry, rk)
                row.update(shares=sh, order_twd=round(order), fee_pct=round(fee / order * 100, 2),
                           stop_loss_twd=round(sh * per_share + costs(sh, entry, k["stop"], rk)),
                           target_gain_twd=round(sh * (k["target"] - entry) - costs(sh, entry, k["target"], rk)))
                if row["fee_pct"] >= rk.get("max_fee_pct", 1.5):
                    warn.append(f"一買一賣手續費＋稅約 {row['fee_pct']}%，金額太小被費用吃掉")
            else:
                warn.append("扣掉手續費後，停損上限內買不到 1 股")
        out[c["code"]] = row
    if acct:
        summary = (f"本金 {acct:,.0f} 元：每筆停損最多虧 {acct * rk.get('risk_per_trade_pct', 2) / 100:,.0f} 元"
                   f"（{rk.get('risk_per_trade_pct', 2)}%，含手續費和稅），單筆最多買 {acct * rk.get('max_position_pct', 30) / 100:,.0f} 元"
                   f"（{rk.get('max_position_pct', 30)}%），一天合計虧到 {acct * rk.get('daily_max_loss_pct', 3) / 100:,.0f} 元"
                   f"（{rk.get('daily_max_loss_pct', 3)}%）就停手，同時最多 {rk.get('max_positions', 2)} 檔。這些是預設值，可在 config.json 改。"
                   f"夠一張就買整張，不夠才買零股；手續費每筆最低 {rk.get('fee_min', 20)} 元。")
    else:
        summary = "本金還沒設定，只列百分比，不算股數。"
    return dict(acct_set=bool(acct), summary=summary, stocks=out)


# ---------------- 規則檢查（給最終決策員參考；最終決策由股市交易員頻道的 Claude 整合） ----------------
def rule_check(picks, charts, news, senti, risk, us, sa, night=None):
    rk = sa.get("risk", {})
    rr_min = sa.get("rr_min", 3)
    weak_us = us.get("sox_pct") is not None and us["sox_pct"] <= sa.get("weak_sox_pct", -2)
    rows = []
    for c in picks:
        code, k = c["code"], charts[c["code"]]
        nw = (news.get("stocks") or {}).get(code)
        st = (senti.get("stocks") or {}).get(code)
        rs = risk["stocks"][code]
        fails, shrinks, notes = [], [], []
        if k["rr"] < sa.get("rr_red", 1.5):
            fails.append(f"可能賺的不到可能虧的 {sa.get('rr_red', 1.5):g} 倍（報酬風險比 {k['rr']}）")
        elif k["rr"] < rr_min:
            shrinks.append(f"報酬風險比 {k['rr']}，沒到 1:{rr_min:g}")
        if nw and nw["tag"] == "利空":
            fails.append("新聞偏利空")
        if st and st["hype"] and c["vol_ratio"] < 1.5:
            fails.append("新聞很熱但成交量沒跟上，像在炒")
        if risk["acct_set"] and not rs["shares"]:
            fails.append("扣掉費用後停損上限內買不到")
        if rs.get("fee_pct") and rs.get("target_gain_twd") is not None and rs["target_gain_twd"] <= 0:
            fails.append("到目標價也被手續費吃光")
        if not news.get("ok"):
            shrinks.append("新聞沒查到")
        if not senti.get("ok"):
            shrinks.append("情緒沒查到")
        if nw and nw["tag"] == "已反映":
            shrinks.append("消息已反映")
        if st and st["hype"]:
            shrinks.append("有炒作跡象")
        if any("同步" in w for w in rs["warn"]):
            notes.append("和其他檔同步")
        if any("日均量" in w for w in rs["warn"]):
            notes.append("量偏小")
        if any("手續費" in w for w in rs["warn"]):
            notes.append("本金小，手續費占比高")
        if c.get("rsi") and c["rsi"] >= 80:
            shrinks.append(f"RSI {c['rsi']:.0f} 過熱")
        if weak_us:
            shrinks.append("美股費半大跌")
        if night and night.get("ok") and night["pct"] <= -sa.get("night_big_pct", 1.5):
            shrinks.append("台指期夜盤大跌")
        verdict = "不符規則" if fails else "有疑慮" if shrinks else "符合規則"
        shares = rs["shares"] or 0
        reason = "、".join(c["why"][:2])
        if nw and nw["tag"] in ("利多", "已反映") and nw["text"]:
            reason += f"；{nw['tag']}：{nw['text']}"
        tech = (c.get("ind") or {}).get("tech", 0)
        # 燈號：紅＝有硬傷（利空、炒作、賺賠比太差）；綠＝規則都過且技術分夠；其他黃。量小、手續費高只提醒，不影響燈號
        light = "紅燈" if fails else "綠燈" if (not shrinks and tech >= sa.get("green_tech", 60)) else "黃燈"
        rows.append(dict(light=light, tech=tech, code=code, name=c["name"], verdict=verdict, fails=fails, shrinks=shrinks,
                         notes=notes, shares=shares,
                         stop_loss_twd=rs["stop_loss_twd"] if shares else None, fee_pct=rs["fee_pct"],
                         entry=k["entry"], stop=k["stop"], target=k["target"], rr=k["rr"], reason=reason[:80]))
    order = {"符合規則": 0, "有疑慮": 1, "不符規則": 2}
    rows.sort(key=lambda r: (order[r["verdict"]], -r["rr"]))
    n_ok = 0
    for r in rows:
        if r["verdict"] != "不符規則":
            n_ok += 1
            if n_ok > rk.get("max_positions", 2):
                r["shrinks"].append(f"超過同時 {rk.get('max_positions', 2)} 檔的預設上限")
    return rows


# ---------------- 虛擬交易（假錢，不下單） ----------------
def paper_step(picks, charts, today, sa):
    """用假錢照每天推薦的股票交易，結果存在 data/stock_ai/paper.json（會 commit，所以歷史留得住）。
    規則（不美化）：推薦後下一個交易日用「開盤價」買；收盤跌破停損、收盤到目標、或持有滿 N 天，
    下一個交易日用開盤價賣。手續費 0.1425%、每筆最低 20 元，賣出證交稅 0.3%，以零股計。"""
    pc = dict(sa.get("risk", {}), **(sa.get("paper") or {}))
    start = pc.get("start_cash", account_twd(sa) or 10000)
    path = SA / "paper.json"
    st = load_json(path) or dict(start=start, cash=start, pending=[], positions=[], closed=[], started=NOW().date().isoformat())

    def px(code, field):
        q = today.get(code)
        return (q.get("date"), q.get(field)) if q else (None, None)

    def fee(v):
        return max(pc.get("fee_min", 20), v * pc.get("fee_pct", 0.1425) / 100)

    # 1. 前一天決定要賣的，今天開盤賣
    keep = []
    for pos in st["positions"]:
        d, op = px(pos["code"], "open")
        if pos.get("exit") and d and d > pos["exit"]["signal_date"] and op:
            gross = pos["shares"] * op
            cost = fee(gross) + gross * pc.get("tax_pct", 0.3) / 100
            pnl = gross - cost - pos["cost_twd"]
            st["cash"] += gross - cost
            st["closed"].append(dict(pos, sell_date=d, sell_price=op, sell_why=pos["exit"]["why"],
                                     pnl_twd=round(pnl), pnl_pct=round(pnl / pos["cost_twd"] * 100, 2)))
        else:
            keep.append(pos)
    st["positions"] = keep
    # 2. 前一天推薦的，今天開盤買
    still = []
    for od in st["pending"]:
        d, op = px(od["code"], "open")
        if not d or d <= od["date"]:
            still.append(od)
            continue
        if not op or op <= od["stop"]:
            continue  # 沒開盤價或一開盤就在停損下：不買
        equity = st["cash"] + sum(p["shares"] * (today.get(p["code"], {}).get("close") or p["buy_price"]) for p in st["positions"])
        budget = min(st["cash"], equity * pc.get("max_position_pct", 30) / 100)
        risk_cap = equity * pc.get("risk_per_trade_pct", 2) / 100
        per = max(op - od["stop"], tick(op))
        sh = int(min(budget / (op * (1 + pc.get("fee_pct", 0.1425) / 100)) - 1, risk_cap / per))
        while sh > 0 and sh * op + fee(sh * op) > st["cash"]:
            sh -= 1
        if sh >= 1000:
            sh = sh // 1000 * 1000
        if sh < 1 or len(st["positions"]) >= pc.get("max_positions", 5):
            continue
        cost = sh * op + fee(sh * op)
        st["cash"] -= cost
        st["positions"].append(dict(code=od["code"], name=od["name"], buy_date=d, buy_price=op, shares=sh,
                                    cost_twd=round(cost, 2), stop=od["stop"], target=od["target"], reason=od["reason"],
                                    expect_pct=od["expect_pct"], picked=od["date"], days=0))
    st["pending"] = still
    # 3. 用今天收盤檢查要不要賣（明天開盤執行）
    for pos in st["positions"]:
        d, cl = px(pos["code"], "close")
        if not d or not cl or pos.get("exit") or d <= pos.get("checked", ""):
            continue
        pos["checked"], pos["last_close"] = d, cl
        if d > pos["buy_date"]:
            pos["days"] += 1
        why = ("收盤跌破停損" if cl <= pos["stop"] else "收盤到目標價" if cl >= pos["target"]
               else f"持有滿 {pc.get('max_hold_days', 10)} 天" if pos["days"] >= pc.get("max_hold_days", 10) else None)
        if why:
            pos["exit"] = dict(signal_date=d, why=why)
    # 4. 今天推薦的，排明天開盤買
    busy = {p["code"] for p in st["positions"]} | {o["code"] for o in st["pending"]}
    for c in picks[:pc.get("max_positions", 5)]:
        if c["code"] in busy:
            continue
        k = charts[c["code"]]
        st["pending"].append(dict(code=c["code"], name=c["name"], date=today[c["code"]].get("date"), stop=k["stop"],
                                  target=k["target"], reason="、".join(c["why"][:3]),
                                  expect_pct=round((k["target"] / c["close"] - 1) * 100, 1)))
    eq = st["cash"] + sum(p["shares"] * (p.get("last_close") or p["buy_price"]) for p in st["positions"])
    wins = [t for t in st["closed"] if t["pnl_twd"] > 0]
    st["summary"] = dict(equity=round(eq), return_pct=round((eq / st["start"] - 1) * 100, 2), trades=len(st["closed"]),
                         win_rate=round(len(wins) / len(st["closed"]) * 100, 1) if st["closed"] else None,
                         realized=round(sum(t["pnl_twd"] for t in st["closed"])))
    st["rules"] = ("推薦後下一個交易日開盤價買；收盤跌破停損、到目標、或持有滿 "
                   f"{pc.get('max_hold_days', 10)} 天，隔天開盤價賣；手續費最低 {pc.get('fee_min', 20)} 元、賣出稅 0.3%，零股")
    save_json(path, st)
    return st


def paper_html(pp, e=html.escape):
    sm = pp["summary"]
    head = (f"<p>假錢本金 {pp['start']:,} 元，現在約 <b>{sm['equity']:,}</b> 元（{sm['return_pct']:+.2f}%），"
            f"已平倉 {sm['trades']} 筆、勝率 {sm['win_rate'] if sm['win_rate'] is not None else '—'}%、"
            f"已實現 {sm['realized']:+,} 元，現金 {pp['cash']:,.0f} 元。</p>")
    rows = ""
    for p in pp["positions"]:
        last = p.get("last_close") or p["buy_price"]
        pnl = (last - p["buy_price"]) / p["buy_price"] * 100
        ex = f"・明天開盤賣（{p['exit']['why']}）" if p.get("exit") else ""
        rows += (f'<div class="row"><div><b>{e(p["code"])}</b> {e(p["name"])} 持有 {p["shares"]} 股'
                 f'<small>{e(p["buy_date"])} 開盤 {p["buy_price"]} 買・停損 {p["stop"]}・目標 {p["target"]}'
                 f'（預估 {p["expect_pct"]:+.1f}%）・{e(p["reason"])}{e(ex)}</small></div>'
                 f'<div class="r"><span>{last}</span><span>{pnl:+.1f}%</span></div></div>')
    rows += "".join(f'<div class="row"><div><b>{e(o["code"])}</b> {e(o["name"])}：下個交易日開盤買'
                    f'<small>停損 {o["stop"]}・目標 {o["target"]}（預估 {o["expect_pct"]:+.1f}%）・{e(o["reason"])}</small></div></div>'
                    for o in pp["pending"])
    rows += "".join(f'<div class="row"><div><b>{e(t["code"])}</b> {e(t["name"])} 已賣'
                    f'<small>{e(t["buy_date"])} 買 {t["buy_price"]} → {e(t["sell_date"])} 賣 {t["sell_price"]}（{e(t["sell_why"])}）'
                    f'・預估 {t["expect_pct"]:+.1f}%・實際 {t["pnl_pct"]:+.2f}%</small></div>'
                    f'<div class="r"><span>{t["pnl_twd"]:+,}</span></div></div>' for t in reversed(pp["closed"][-10:]))
    return head + (rows or "<p>還沒有交易，明天開盤開始。</p>")


# ---------------- 美股 ----------------
def us_snapshot(c):
    syms = {"^GSPC": "S&P 500", "^IXIC": "那斯達克", "^SOX": "費城半導體", "TSM": "台積電 ADR"}
    rows, sox = [], None
    for s_, name in syms.items():
        q = daily.fetch_yahoo(s_)
        if q:
            rows.append(f"{name} {q['pct']:+.2f}%")
            if s_ == "^SOX":
                sox = q["pct"]
    return dict(text="、".join(rows) or "美股資料抓不到", sox_pct=sox)


# ---------------- 輸出 ----------------
def ntfy(title, body, sa, click=None):
    # 推播的內容和公開網頁一樣，所以主題名放在 config.json 也可以；想藏起來就設 Secret NTFY_TOPIC_STOCK，會優先用它
    topic = (os.getenv("NTFY_TOPIC_STOCK") or sa.get("ntfy_topic") or "").strip()
    print(f"==== {title}\n{body}")
    if not topic:
        print("沒有設定 NTFY_TOPIC_STOCK，不推播")
        return False
    data = body.encode("utf-8")
    if len(data) > 3900:
        body = data[:3880].decode("utf-8", "ignore") + "\n…（完整版點開看）"
    msg = {"topic": topic, "title": title, "message": body, "markdown": True, "tags": ["chart_with_upwards_trend"]}
    if click:
        msg["click"] = click
    try:
        r = requests.post(sa.get("ntfy_server", "https://ntfy.sh/"), json=msg, timeout=20)
        print("ntfy：", r.status_code)
        return r.ok
    except requests.RequestException as e:
        print("ntfy 失敗：", e)
        return False


def page_url(c):
    base = (c.get("page_url") or "").rstrip("/")
    return f"{base}/stock-ai/" if base else None


def public_state(st):
    pub = json.loads(json.dumps(st, ensure_ascii=False))
    pub["note"] = ("只是分析，不是保證。全部由程式計算：技術指標用收盤價，新聞是公開 RSS 標題、正負面是關鍵字粗分，"
                   "熱度是新聞數量。股數以零股計。rule_check 是預設規則的檢查結果，不是買賣決定；決定權在使用者。")
    return pub


def lot_text(sh):
    return f"{sh // 1000} 張（{sh:,} 股）" if sh >= 1000 and sh % 1000 == 0 else f"{sh} 股（零股）"


LIGHT_WORD = {"綠燈": "條件比較好", "黃燈": "有疑慮，要小心", "紅燈": "條件不好，規則不建議"}


def picks_lines(st, with_lots=True):
    """給小白看的版本：每檔先講燈號、公司在做什麼、為什麼挑，再講價位和金額。"""
    out = []
    about = st.get("about") or {}
    for r in st.get("rule_check") or []:
        notes = "、".join(r["fails"] + r["shrinks"] + r.get("notes", []))
        size = ""
        if r.get("shares"):
            size = f"用 1 萬本金算可買 {lot_text(r['shares'])}，跌到停損約虧 {r['stop_loss_twd']} 元，手續費加稅約占 {r['fee_pct']}%。"
        out.append(f"- **{r['light']} {r['code']} {r['name']}**（技術分 {r['tech']}/100，{LIGHT_WORD[r['light']]}）"
                   f"｜{about.get(r['code'], '')}｜為什麼挑：{r['reason']}"
                   f"｜建議買在 {r['entry'][0]}–{r['entry'][1]} 元，跌破 {r['stop']} 元就賣（停損），目標 {r['target']} 元。{size}"
                   + (f"｜要注意：{notes}" if notes else ""))
    return out


GLOSSARY = [
    ("停損", "先決定好「跌到這個價就賣」，把虧損控制在小範圍，不要硬撐。"),
    ("目標價", "預計漲到這裡可以考慮賣掉獲利，不保證會到。"),
    ("進場區間", "建議買進的價格範圍；比現在低一點，等回檔再買，不追高。"),
    ("報酬風險比", "可能賺的錢 ÷ 可能虧的錢。1:3 代表冒 1 塊的風險，想賺 3 塊。"),
    ("零股", "不到 1 張（1,000 股）的買法，可以 1 股 1 股買，本金小也能買。"),
    ("爆量", "今天成交量是平常的好幾倍，代表很多人在買賣，常有消息或主力進出。"),
    ("跳空", "今天開盤價直接比昨天收盤高（或低）一段，中間沒有成交。"),
    ("均線（5 日、20 日、60 日線）", "最近 5、20、60 天收盤價的平均；股價在均線上面通常代表走勢偏強。"),
    ("RSI", "0 到 100 的強弱指標；超過 70–80 代表短線漲太多、容易拉回，低於 30 代表跌很多。"),
    ("MACD", "看漲跌動能的指標；柱子轉正、變長代表往上的力道變強。"),
    ("KD", "0 到 100 的指標；K 線往上穿過 D 線常被當成轉強訊號，超過 80 代表偏熱。這裡用收盤價近似。"),
    ("布林通道", "用 20 日均線上下各畫一條線；碰到上緣代表漲多，碰到下緣代表跌多。"),
    ("技術分", "均線、布林、KD、MACD 各 25 分加總，越高代表技術面越整齊。"),
    ("外資、投信", "外國法人和國內基金公司；他們連續買進通常代表大資金看好。"),
    ("融資", "散戶跟券商借錢買股票；融資一直增加代表散戶追得兇，風險變高。"),
    ("台指期夜盤", "台股期貨在晚上到清晨的交易，常被拿來猜今天開盤是漲是跌。"),
    ("燈號", "綠燈＝條件比較好；黃燈＝有疑慮；紅燈＝規則不建議。只是參考，決定權在你。"),
]


def build_page(st, c, sa):
    e = html.escape
    st = public_state(st)
    picks, charts = st["picks"], st["charts"]
    news, senti, risk = st["news"], st["senti"], st.get("risk")

    def sec(title, inner, note=""):
        nt = f'<p class="muted">{e(note)}</p>' if note else ""
        return f"<section><h2>{e(title)}</h2>{inner}{nt}</section>"

    def p(text):
        return "".join(f"<p>{e(x)}</p>" for x in (text or "").split("\n") if x.strip())

    about = st.get("about") or {}
    dot = {"綠燈": "🟢", "黃燈": "🟡", "紅燈": "🔴"}
    cards = ""
    for r in st.get("rule_check") or []:
        warn = (r["fails"] + r["shrinks"])[:2]
        size = f"<br>1 萬本金可買 <b>{lot_text(r['shares'])}</b>，跌到停損約虧 {r['stop_loss_twd']} 元" if r.get("shares") else ""
        cards += (f"<div class='row'><div><b>{dot[r['light']]} {e(r['code'])} {e(r['name'])}</b>"
                  f"<small>{e(about.get(r['code'], ''))}</small>"
                  f"<p>買 <b>{r['entry'][0]}–{r['entry'][1]}</b>・停損 <b>{r['stop']}</b>・目標 <b>{r['target']}</b>{size}</p>"
                  f"<small>為什麼：{e(r['reason'][:40])}</small>"
                  + (f"<small>要注意：{e('、'.join(warn))}</small>" if warn else "") + "</div></div>")
    us_t, nt = st.get("us", {}).get("text", ""), (st.get("night") or {})
    head = f"<p class='muted'>{e(us_t)}<br>{e(nt.get('text', ''))}</p>"
    verdict, why = stance(st)
    top = [f"<section><h2>{e(verdict)}</h2><p>{e(why)}</p><p class='muted'>這是我的看法，買不買由你決定。</p></section>",
           sec("今天的股", head + (cards or "<p>今天沒有掃到符合條件的股票。</p>"),
               "🟢 條件好・🟡 有疑慮・🔴 規則不建議。只是參考，買不買由你決定。")]
    out = []
    s1 = "".join(f'<div class="row"><div><b>{e(x["code"])}</b> {e(x["name"])}<small>{e("・".join(x["why"]))}</small></div>'
                 f'<div class="r"><span>{x["close"]}</span><span>{x["pct"]:+.2f}%</span></div></div>' for x in picks) \
        or "<p>今天沒有符合條件的股票。</p>"
    band = sa.get("price_band", [5, 20])
    out.append(sec("1. 機會掃描員（程式）", s1, f"從 {st['scanned']} 檔（{band[0]}–{band[1]} 元、日均量 ≥ {sa.get('min_avg_lots', 1000):,} 張，"
                                          "上市＋上櫃、個股＋ETF）裡找爆量、跳空、急漲、RSI＋MACD 同向，只看偏多。"))
    s2 = p(news.get("market"))
    for lab, key in (("美國", "us"), ("台灣", "tw")):
        s2 += "".join(f'<p class="muted">{lab}：<a href="{e(t["link"])}">{e(t["title"])}</a></p>' for t in news.get(key) or [])
    for cd, v in (news.get("stocks") or {}).items():
        links = "".join(f'<small><a href="{e(t["link"])}">{e(t["title"])}</a></small>' for t in v["titles"])
        links += "".join(f"<small>重訊：{e(a)}</small>" for a in v["anns"])
        s2 += f'<div class="row"><div><b>{e(cd)}</b> {e(v["tag"])}（正 {v["pos"]}／負 {v["neg"]}）{links}</div></div>'
    out.append(sec("2. 新聞分析員（台灣＋美國 RSS）", s2, "正負面是標題關鍵字粗分，一定要點開自己看。"))
    s3 = p(senti.get("overall")) + "".join(
        f'<div class="row"><div><b>{e(cd)}</b> 分數 {v["score"]}・熱度 {e(v["heat"])}{"・⚠ 炒作跡象" if v["hype"] else ""}'
        f'<small>{e(v["text"])}</small></div></div>' for cd, v in (senti.get("stocks") or {}).items())
    out.append(sec("3. 市場情緒員（新聞熱度）", s3))
    s4 = ""
    for x in picks:
        k = charts[x["code"]]
        s4 += (f'<div class="row"><div><b>{e(x["code"])}</b> {e(x["name"])}・{e(k["trend"])}・{e(k["weekly"])}'
               f'<small>技術分 {x["ind"]["tech"]}/{x["ind"]["tech_max"]}（{e("、".join(f"{a}{b}" for a, b in x["ind"]["parts"].items()))}）'
               f'・KD {x["ind"].get("kd_k")}/{x["ind"].get("kd_d")}・布林{e(x["ind"].get("boll_pos", "資料不足"))}</small>'
               f'<small>RSI {x["rsi"]}・支撐 {k["support"]}・壓力 {k["resistance"]}・進場 {k["entry"][0]}–{k["entry"][1]}'
               f'・停損 {k["stop"]}・目標 {k["target"]}（{e(k["target_basis"])}）・報酬風險比 {k["rr"]}・{e(k["invalidation"])}</small>'
               f'<small>{e(chart_comment(x, k))}</small></div></div>')
    out.append(sec("4. 圖表分析員（程式）", s4, "只有每日收盤價，沒有盤中高低；資料少於 60 天時週線和 60 日線會不準。"))
    if risk:
        s5 = p(risk["summary"]) + "".join(
            f'<div class="row"><div><b>{e(cd)}</b> 每股風險 {v["risk_per_share"]} 元'
            + (f'・{v["shares"]} 股、約 {v["order_twd"]:,} 元・停損虧 {v["stop_loss_twd"]} 元・到目標賺 {v["target_gain_twd"]} 元'
               f'・費用 {v["fee_pct"]}%' if v["shares"] else "")
            + f'<small>{e("；".join(v["warn"]) or "沒有特別警示")}</small></div></div>' for cd, v in risk["stocks"].items())
        s5 += "".join(f'<div class="row"><div><b>{e(r["code"])}</b> 規則初篩：{e(r["verdict"])}'
                      f'<small>{e("；".join(r["fails"] + r["shrinks"] + r.get("notes", [])) or "預設規則都符合")}</small></div></div>'
                      for r in st.get("rule_check") or [])
        out.append(sec("5. 風險管理員（程式）", s5, "費用以一買一賣計：手續費 0.1425%、每筆最低 20 元，賣出證交稅 0.3%（ETF 實際稅率較低）。"))
    else:
        out.append(sec("5. 風險管理員", "<p>早上補完美股收盤後才會出。</p>"))
    if st.get("paper"):
        out.append(sec("虛擬交易（假錢，照推薦的股票做）", paper_html(st["paper"]), st["paper"]["rules"]))
    ch = st.get("chips") or {}
    if ch:
        out.append(sec("籌碼：法人和融資", "".join(f'<div class="row"><div><b>{e(cd)}</b><small>{e(v["text"])}</small></div></div>'
                                              for cd, v in ch.items()), "外資、投信連續買進通常是加分；融資大增代表散戶追得兇。"))
    out.append(sec("6. 最終決策員", "<p>股市交易員頻道的 Claude 讀 today.txt 補幾句看法；決定權在你。</p>",
                   "只是分析，不是保證；下單由你自己決定。"))
    foot = (f"更新 {e(st['updated'])}・美股：{e(st.get('us', {}).get('text', ''))}・"
            f"全部免費資料、不用 AI・<a href='today.txt'>today.txt</a>・<a href='today.json'>today.json</a>")
    gloss = "".join(f"<p><b>{e(k)}</b>：{e(v)}</p>" for k, v in GLOSSARY)
    out.append(sec("參考的開源專案", "<p>技術分數和台指期夜盤的做法參考 "
                   "<a href='https://github.com/kevin801221/stock-strategies-only'>kevin801221/stock-strategies-only</a>（MIT）；"
                   "法人、融資、夜盤資料來自 <a href='https://github.com/FinMind/FinMind'>FinMind</a> 公開 API；"
                   "台股行情直接用證交所、櫃買中心開放資料（和 <a href='https://github.com/mlouielu/twstock'>twstock</a> 同一個來源）。"
                   "程式是自己寫的，沒有複製這些專案的程式碼。</p>"))
    def fold(title, inner):
        return f"<details><summary>{e(title)}</summary>{inner}</details>"
    paper_sec = [x for x in out if "虛擬交易" in x]
    detail = [x for x in out if "虛擬交易" not in x]
    body = ("".join(top) + "<section>" + "".join(fold("虛擬交易紀錄", x) for x in paper_sec)
            + fold("看詳細分析（六個角色）", "".join(detail)) + fold("名詞小辭典", gloss) + "</section>")
    style = ("<style>details{margin:10px 0;border-top:1px solid var(--line);padding-top:8px}"
             "summary{cursor:pointer;font-weight:600;padding:6px 0}.row p{margin:4px 0}</style>")
    return daily.wrap(f"台股選股 {st['day']}", f"台股選股・{e(data_label(st))}", style + body, foot)


def stance(st, sa=None):
    """最上面那一行：今天出不出手、買哪幾檔，加一句理由。給明確立場，決定權仍在他。"""
    rows = st.get("rule_check") or []
    night = st.get("night") or {}
    big_drop = night.get("ok") and night.get("pct", 0) <= -1.5
    greens = [r for r in rows if r["light"] == "綠燈"]
    yellows = [r for r in rows if r["light"] == "黃燈"]
    names = lambda rs: "、".join(f"{r['code']} {r['name']}" for r in rs)  # noqa: E731
    if not rows:
        return "今天：不出手", "掃描沒有找到量價條件夠的股票，沒有值得冒險的標的。"
    if greens:
        g = greens[:2]
        why = f"規則都過、技術分 {max(r['tech'] for r in g)}，賺賠比至少 1:{g[0]['rr']:.1f}"
        if big_drop:
            why += "；但台指期夜盤大跌，建議等開盤穩住、回到進場區再買"
        return f"今天：可買 {names(g)}", why + "。"
    if yellows and not big_drop:
        y = max(yellows, key=lambda r: (r["rr"], r["tech"]))
        concern = (y["shrinks"] or y.get("notes") or ["有疑慮"])[0]
        return f"今天：可小量試 {y['code']} {y['name']}，其他不出手", f"沒有綠燈；它是最接近過關的一檔，要注意{concern}。"
    if big_drop:
        return "今天：不出手", f"台指期夜盤跌 {abs(night['pct']):.1f}%，開盤逆風，加上沒有一檔條件夠好，等下一次。"
    worst = rows[0]["fails"][0] if rows and rows[0]["fails"] else "條件不夠好"
    return "今天：不出手", f"沒有一檔過關，連最好的一檔都有問題（{worst}），硬買等於拿錢賭。"


def push_lines(st):
    out = []
    for r in st.get("rule_check") or []:
        size = f"・可買 {lot_text(r['shares'])}，停損約虧 {r['stop_loss_twd']} 元" if r.get("shares") else ""
        out.append(f"- {r['light']} **{r['code']} {r['name']}**：買 {r['entry'][0]}–{r['entry'][1]}・停損 {r['stop']}・"
                   f"目標 {r['target']}{size}｜{r['reason'][:30]}")
    return out


def push_text(st):
    verdict, why = stance(st)
    lines = [f"**{verdict}**", why, ""] + (push_lines(st) or ["今天沒有掃到符合條件的股票。"])
    lines.append("")
    picks = st["picks"]
    lines.append("**1 掃描**：" + ("、".join(f"{x['code']}{x['name']}" for x in picks) or "今天沒有"))
    nw = st["news"]
    lines.append("**2 新聞**：" + (nw.get("note") or "；".join(f"{c} {v['tag']}" for c, v in (nw.get("stocks") or {}).items()) or "無"))
    sn = st["senti"]
    lines.append("**3 熱度**：" + ("；".join(
        f"{c} {v['heat']}{'⚠炒' if v['hype'] else ''}" for c, v in (sn.get("stocks") or {}).items()) or "無"))
    lines.append("**4 圖表**：" + ("；".join(f"{x['code']} 報酬風險比 {st['charts'][x['code']]['rr']}" for x in picks) or "無"))
    if st.get("risk"):
        lines.append("**5 風控**：" + st["risk"]["summary"])
    if st.get("paper"):
        sm = st["paper"]["summary"]
        lines.append(f"**虛擬交易**：假錢 {st['paper']['start']:,} → {sm['equity']:,} 元（{sm['return_pct']:+.2f}%），"
                     f"持有 {len(st['paper']['positions'])} 檔，已平倉 {sm['trades']} 筆")
    lines.append("**6 決策**：股市交易員頻道看完會補幾句。這些是建議和數字，買不買、買多少由你決定。")
    return "\n".join(lines)


def data_label(st):
    d = st.get("dates") or {}
    if d.get("twse") and d.get("tpex") and d["twse"] != d["tpex"]:
        return f"上市 {d['twse'][5:]}、上櫃 {d['tpex'][5:]} 收盤資料"
    return f"{st['day']} 收盤資料"


def today_txt(st):
    """給股市交易員頻道的 Claude 讀的純文字版（短，省用量）。"""
    verdict, why = stance(st)
    L = [f"{verdict}｜{why}", f"台股選股・{data_label(st)}・更新 {st['updated']}（台北）", f"美股：{st['us']['text']}",
         (st.get("night") or {}).get("text", ""), "", "【今天的股（小白版）】"]
    L += [x.replace("**", "").replace("｜", "\n  ") for x in picks_lines(st)] or ["今天沒有掃到符合條件的股票"]
    L += ["", "【1 機會掃描員】"] + [f"{x['code']} {x['name']} 收 {x['close']}（{x['pct']:+.2f}%）：{'、'.join(x['why'])}"
                                  for x in st["picks"]]
    L += ["", "【2 新聞分析員】"] + st["news"]["market"].split("\n")
    L += [f"{c} {v['tag']}（正{v['pos']}/負{v['neg']}）{v['text']}" for c, v in st["news"]["stocks"].items()]
    L += ["", "【3 市場情緒員】"] + [f"{c} 熱度{v['heat']} 分數{v['score']}{' 炒作跡象' if v['hype'] else ''}：{v['text']}"
                                  for c, v in st["senti"]["stocks"].items()]
    L += ["", "【4 圖表分析員】"]
    for x in st["picks"]:
        k = st["charts"][x["code"]]
        L.append(f"{x['code']} RSI {x['rsi']} 支撐 {k['support']} 壓力 {k['resistance']}：{chart_comment(x, k)}")
    L += ["", "【籌碼】"] + [f"{c} {v['text']}" for c, v in (st.get("chips") or {}).items()]
    L += ["", "【5 風險管理員】", st["risk"]["summary"]]
    for r in st.get("rule_check") or []:
        L.append(f"{r['code']} 規則初篩 {r['verdict']}：{'、'.join(r['fails'] + r['shrinks'] + r.get('notes', [])) or '預設規則都符合'}")
    pp = st.get("paper")
    if pp:
        sm = pp["summary"]
        L += ["", "【虛擬交易】", f"假錢 {pp['start']:,} → {sm['equity']:,} 元（{sm['return_pct']:+.2f}%），已平倉 {sm['trades']} 筆，"
              f"勝率 {sm['win_rate'] if sm['win_rate'] is not None else '—'}%"]
        L += [f"持有 {p['code']} {p['shares']} 股 買 {p['buy_price']} 停損 {p['stop']} 目標 {p['target']}"
              + (f"，明天賣（{p['exit']['why']}）" if p.get("exit") else "") for p in pp["positions"]]
        L += [f"已賣 {t['code']} {t['buy_price']}→{t['sell_price']}（{t['sell_why']}）{t['pnl_twd']:+} 元" for t in pp["closed"][-5:]]
    L += ["", "只是建議和數字，不是保證；新聞正負面是關鍵字粗分。風險上限是 config.json 的預設值，他可以改；買不買由他決定。"]
    return "\n".join(L) + "\n"


def write_outputs(st, c, sa):
    PAGE_DIR.mkdir(parents=True, exist_ok=True)
    (PAGE_DIR / "index.html").write_text(build_page(st, c, sa), encoding="utf-8")
    pub = public_state(st)
    save_json(PAGE_DIR / "today.json", pub)
    (PAGE_DIR / "today.txt").write_text(today_txt(pub), encoding="utf-8")


# ---------------- 主流程 ----------------
def run(force=False):
    c, sa = cfg_all()
    today_tw = NOW().date()
    if is_holiday(today_tw.isoformat()) and not force:
        print("今天休市，不跑")
        return
    day, today, hist = today_quotes()
    if not day:
        print("抓不到收盤資料")
        sys.exit(1)
    last = load_json(PAGE_DIR / "today.json") or {}
    if last.get("ran") == today_tw.isoformat() and last.get("day") == day and not force:
        print("今天這份資料已經出過報告")  # GitHub 排程常延遲，手動跑過的話排程那次就不重複推播
        return
    picks, counted = scan(today, hist, sa)
    charts = {x["code"]: chart_numbers(x, today, hist, sa) for x in picks}
    us = us_snapshot(c)
    news = role_news(picks)
    senti = role_heat(picks, news)
    risk = risk_check(picks, charts, today, hist, sa)
    st = dict(day=day, dates=dict(DATES), ran=today_tw.isoformat(), updated=NOW().strftime("%m/%d %H:%M"), scanned=counted,
              picks=picks, charts=charts, news=news, senti=senti, us=us, risk=risk)
    st["about"] = fetch_about(picks) if picks else {}
    st["night"] = night_futures(sa)
    st["chips"] = chips(picks) if picks else {}
    st["rule_check"] = rule_check(picks, charts, news, senti, risk, us, sa, st["night"])
    # 虛擬交易用資料日期判斷，同一份資料跑幾次都不會重複買賣
    st["paper"] = paper_step(picks, charts, today, sa)
    SA.mkdir(parents=True, exist_ok=True)
    with (SA / "decisions.jsonl").open("a", encoding="utf-8") as f:
        for r in st["rule_check"]:
            f.write(json.dumps(dict(day=day, checked=today_tw.isoformat(), **{k: r[k] for k in
                    ("code", "name", "verdict", "entry", "stop", "target", "rr", "fails", "shrinks")}), ensure_ascii=False) + "\n")
    write_outputs(st, c, sa)
    ntfy(f"台股 {today_tw:%m/%d}｜{stance(st)[0]}", push_text(st) + f"\n\n美股收盤：{us['text']}\n{st['night']['text']}", sa, page_url(c))


# ---------------- 補歷史資料（手動跑一次） ----------------
def _find_table(j, need):
    tabs = []
    if isinstance(j, dict):
        if j.get("fields") and j.get("data"):
            tabs.append(j)
        tabs += [t for t in j.get("tables") or [] if isinstance(t, dict)]
    for t in tabs:
        f = [str(x) for x in t.get("fields") or []]
        if t.get("data") and all(any(k in x for x in f) for k in need):
            return f, t["data"]
    return None


def _rows_to_snap(t, code_k, close_k, vol_k, val_k):
    f, data = t
    ic = next(i for i, x in enumerate(f) if code_k in x)
    cc = next(i for i, x in enumerate(f) if close_k in x)
    vc = next((i for i, x in enumerate(f) if vol_k in x), None)
    mc = next((i for i, x in enumerate(f) if val_k in x), None)
    out = {}
    for r in data:
        code, close = str(r[ic]).strip(), n(r[cc])
        if code and close:
            vol = (n(r[vc]) or 0) / 1000 if vc is not None else 0
            val = (n(r[mc]) or 0) / 1e8 if mc is not None else 0
            out[code] = [close, round(vol), round(val, 3)]
    return out


def backfill(days=70):
    """證交所、櫃買中心的歷史收盤，補到 data/prices 和 data/tpex，讓 RSI、MACD、均線不用等一個多月。"""
    d = NOW().date() - dt.timedelta(days=1)
    stop = d - dt.timedelta(days=days)
    got = dict(prices=0, tpex=0)
    while d > stop:
        if d.weekday() < 5:
            iso = d.isoformat()
            if not (DATA / "prices" / f"{iso}.json").exists():
                j = get(f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={d:%Y%m%d}&type=ALLBUT0999&response=json", tries=2)
                t = _find_table(j, ["證券代號", "收盤價"])
                if t:
                    save_json(DATA / "prices" / f"{iso}.json", _rows_to_snap(t, "證券代號", "收盤價", "成交股數", "成交金額"))
                    got["prices"] += 1
                time.sleep(3)  # 證交所有頻率限制
            if not (DATA / "tpex" / f"{iso}.json").exists():
                j = get(f"https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date={d:%Y/%m/%d}&id=&response=json", tries=2)
                t = _find_table(j, ["代號", "收盤"])
                if t:
                    save_json(DATA / "tpex" / f"{iso}.json", _rows_to_snap(t, "代號", "收盤", "成交股數", "成交金額"))
                    got["tpex"] += 1
                time.sleep(2)
        d -= dt.timedelta(days=1)
    print(f"補了上市 {got['prices']} 天、上櫃 {got['tpex']} 天")


if __name__ == "__main__":
    if "backfill" in sys.argv[1:]:
        backfill()
        sys.exit(0)
    run("--force" in sys.argv or os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch")
