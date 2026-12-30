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


def today_quotes():
    """回傳 (資料日期, {代號: 報價}, 歷史 [(日期, {代號: [收, 張, 億]})])。上市＋上櫃合併。
    證交所和櫃買更新時間不同，兩邊日期可能差一天，所以每檔記自己的日期，算指標時只用該日期之前的歷史。"""
    twse, d1 = daily.fetch_prices()
    tpex, d2 = fetch_tpex()
    print(f"上市 {len(twse or {})} 檔（{d1}）、上櫃 {len(tpex or {})} 檔（{d2}）")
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
            out.append(dict(code=code, name=p["name"], market=p.get("market", ""), close=p["close"], pct=round(pct, 2),
                            vol=round(p["vol"]), avg_vol=round(avgv), vol_ratio=round(vr, 2), gap=round(gap, 2),
                            rsi=None if r is None else round(r, 1),
                            macd=None if mh is None else [round(mh[0], 4), round(mh[1], 4)],
                            score=score, why=why, etf=code.startswith("00")))
    out.sort(key=lambda x: (-x["score"], -x["vol_ratio"]))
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
        hype = heat == "高" and c["vol_ratio"] < 1.5
        why = f"兩天 {cnt} 則新聞、{nw.get('media', 0)} 家媒體，正面 {nw.get('pos', 0)}、負面 {nw.get('neg', 0)}，量 {c['vol_ratio']} 倍"
        out[c["code"]] = dict(score=score, heat=heat, hype=hype, text=why)
    return dict(ok=True, note="", overall="熱度是新聞數量加關鍵字粗分，不是社群網站資料；標題要自己點開看。", stocks=out)


def chart_comment(c, k):
    rr = "划算" if k["rr"] >= 3 else "不划算"
    return (f"日線{k['trend']}、{k['weekly']}；等回到 {k['entry'][0]}–{k['entry'][1]} 再買，"
            f"停損 {k['stop']}、目標 {k['target']}，報酬風險比 {k['rr']}，{rr}。")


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
                sh -= max(1, sh // 20)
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
                   f"以零股計，手續費每筆最低 {rk.get('fee_min', 20)} 元。")
    else:
        summary = "本金還沒設定，只列百分比，不算股數。"
    return dict(acct_set=bool(acct), summary=summary, stocks=out)


# ---------------- 規則檢查（給最終決策員參考；最終決策由股市交易員頻道的 Claude 整合） ----------------
def rule_check(picks, charts, news, senti, risk, us, sa):
    rk = sa.get("risk", {})
    rr_min = sa.get("rr_min", 3)
    weak_us = us.get("sox_pct") is not None and us["sox_pct"] <= sa.get("weak_sox_pct", -2)
    rows = []
    for c in picks:
        code, k = c["code"], charts[c["code"]]
        nw = (news.get("stocks") or {}).get(code)
        st = (senti.get("stocks") or {}).get(code)
        rs = risk["stocks"][code]
        fails, shrinks = [], []
        if k["rr"] < rr_min:
            fails.append(f"報酬風險比 {k['rr']}，不到 1:{rr_min:g}")
        if nw and nw["tag"] == "利空":
            fails.append("新聞偏利空")
        if st and st["hype"] and c["vol_ratio"] < 1.5:
            fails.append("網路熱但量沒跟上，像在炒")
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
            shrinks.append("和其他檔同步")
        if any("日均量" in w for w in rs["warn"]):
            shrinks.append("量偏小")
        if any("手續費" in w for w in rs["warn"]):
            shrinks.append("手續費占比高")
        if c.get("rsi") and c["rsi"] >= 80:
            shrinks.append(f"RSI {c['rsi']:.0f} 過熱")
        if weak_us:
            shrinks.append("美股費半大跌")
        verdict = "不符規則" if fails else "有疑慮" if shrinks else "符合規則"
        shares = rs["shares"] or 0
        reason = "、".join(c["why"][:2])
        if nw and nw["tag"] in ("利多", "已反映") and nw["text"]:
            reason += f"；{nw['tag']}：{nw['text']}"
        rows.append(dict(code=code, name=c["name"], verdict=verdict, fails=fails, shrinks=shrinks, shares=shares,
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
    topic = (os.getenv("NTFY_TOPIC_STOCK") or "").strip()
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


def picks_lines(st, with_lots=True):
    out = []
    for r in st.get("rule_check") or []:
        size = ""
        if r.get("shares"):
            size = f"・{r['shares']} 股（零股），停損虧約 {r['stop_loss_twd']} 元，手續費＋稅約 {r['fee_pct']}%"
        notes = "、".join(r["fails"] + r["shrinks"])
        tag = f"（{r['verdict']}：{notes}）" if notes else f"（{r['verdict']}）"
        out.append(f"- **{r['code']} {r['name']}**{tag}：進 {r['entry'][0]}–{r['entry'][1]}・停損 {r['stop']}・"
                   f"目標 {r['target']}{size}｜{r['reason']}")
    return out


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

    lead = picks_lines(st)
    s0 = "".join(f"<p>{e(re.sub(r'[*]', '', x.lstrip('- ')))}</p>" for x in lead) or "<p>今天沒有掃到符合條件的股票。</p>"
    out = [sec("今天的股", s0, "這些是建議和數字，買不買、買多少、目標放哪裡由你決定。進場區是回到 5 日線附近的位置，停損是規則算的參考價。")]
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
                      f'<small>{e("；".join(r["fails"] + r["shrinks"]) or "預設規則都符合")}</small></div></div>'
                      for r in st.get("rule_check") or [])
        out.append(sec("5. 風險管理員（程式）", s5, "費用以一買一賣計：手續費 0.1425%、每筆最低 20 元，賣出證交稅 0.3%（ETF 實際稅率較低）。"))
    else:
        out.append(sec("5. 風險管理員", "<p>早上補完美股收盤後才會出。</p>"))
    out.append(sec("6. 最終決策員", "<p>股市交易員頻道的 Claude 讀 today.txt 補幾句看法；決定權在你。</p>",
                   "只是分析，不是保證；下單由你自己決定。"))
    foot = (f"更新 {e(st['updated'])}・美股：{e(st.get('us', {}).get('text', ''))}・"
            f"全部免費資料、不用 AI・<a href='today.txt'>today.txt</a>・<a href='today.json'>today.json</a>")
    return daily.wrap(f"多 AI 台股分析 {st['day']}", f"多 AI 台股分析・{e(st['day'])}", "".join(out), foot)


def push_text(st):
    lines = picks_lines(st) or ["今天沒有掃到符合條件的股票。"]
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
    lines.append("**6 決策**：股市交易員頻道看完會補幾句。這些是建議和數字，買不買、買多少由你決定。")
    return "\n".join(lines)


def today_txt(st):
    """給股市交易員頻道的 Claude 讀的純文字版（短，省用量）。"""
    L = [f"台股選股 {st['day']} 收盤資料・更新 {st['updated']}（台北）", f"美股：{st['us']['text']}", "",
         "【今天的股】"]
    L += [x.replace("**", "") for x in picks_lines(st)] or ["今天沒有掃到符合條件的股票"]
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
    L += ["", "【5 風險管理員】", st["risk"]["summary"]]
    for r in st.get("rule_check") or []:
        L.append(f"{r['code']} 規則初篩 {r['verdict']}：{'、'.join(r['fails'] + r['shrinks']) or '預設規則都符合'}")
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
    if last.get("day") == day and last.get("ran") == today_tw.isoformat() and not force:
        print("今天已經跑過")
        return
    picks, counted = scan(today, hist, sa)
    charts = {x["code"]: chart_numbers(x, today, hist, sa) for x in picks}
    us = us_snapshot(c)
    news = role_news(picks)
    senti = role_heat(picks, news)
    risk = risk_check(picks, charts, today, hist, sa)
    st = dict(day=day, ran=today_tw.isoformat(), updated=NOW().strftime("%m/%d %H:%M"), scanned=counted,
              picks=picks, charts=charts, news=news, senti=senti, us=us, risk=risk)
    st["rule_check"] = rule_check(picks, charts, news, senti, risk, us, sa)
    SA.mkdir(parents=True, exist_ok=True)
    with (SA / "decisions.jsonl").open("a", encoding="utf-8") as f:
        for r in st["rule_check"]:
            f.write(json.dumps(dict(day=day, checked=today_tw.isoformat(), **{k: r[k] for k in
                    ("code", "name", "verdict", "entry", "stop", "target", "rr", "fails", "shrinks")}), ensure_ascii=False) + "\n")
    write_outputs(st, c, sa)
    ntfy(f"台股盤前選股 {today_tw:%m/%d}", f"**美股收盤**：{us['text']}\n\n" + push_text(st), sa, page_url(c))


if __name__ == "__main__":
    run("--force" in sys.argv or os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch")
