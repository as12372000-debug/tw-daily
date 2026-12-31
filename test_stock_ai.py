"""離線測試台股選股網頁：假行情、假新聞，不連網。用法：python test_stock_ai.py"""
import datetime as dt
import json
import os
import pathlib
import random
import shutil
import sys
import tempfile

tmp = pathlib.Path(tempfile.mkdtemp())
shutil.copy(pathlib.Path(__file__).parent / "config.json", tmp / "config.json")
os.environ["DAILY_ROOT"] = str(tmp)
os.environ["NTFY_TOPIC_STOCK"] = "test"
os.environ.pop("STOCK_ACCOUNT", None)
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import daily  # noqa: E402
import stock_ai  # noqa: E402

random.seed(3)
TODAY = dt.date(2026, 12, 30)
STOCKS = {"2409": ("友達", 12.0), "2344": ("華邦電", 18.0), "1101": ("台泥", 30.0), "00919": ("群益台灣精選高息", 19.5),
          "2888": ("新光金", 9.0), "3481": ("群創", 15.0)}
OTC = {"6182": ("合晶", 14.0)}


def roc(d):
    return f"{d.year - 1911}{d:%m%d}"


# 40 天歷史
days = []
d = TODAY - dt.timedelta(days=1)
while len(days) < 40:
    if d.weekday() < 5:
        days.append(d)
    d -= dt.timedelta(days=1)
days.reverse()
for i, dd in enumerate(days):
    snap = {}
    for code, (_, base) in {**STOCKS, **OTC}.items():
        px = base * (1 + 0.004 * i + random.uniform(-0.01, 0.01))
        snap[code] = [round(px, 2), 5000 if code != "6182" else 2500, 0.5]
    kind = "tpex" if False else "prices"
    daily.save_json(daily.DATA / "prices" / f"{dd}.json", {c: v for c, v in snap.items() if c not in OTC})
    daily.save_json(daily.DATA / "tpex" / f"{dd}.json", {c: v for c, v in snap.items() if c in OTC})
last = daily.load_json(daily.DATA / "prices" / f"{days[-1]}.json")
last_otc = daily.load_json(daily.DATA / "tpex" / f"{days[-1]}.json")


def fake_get(url, tries=3):
    if "STOCK_DAY_ALL" in url:
        out = []
        for code, (name, _) in STOCKS.items():
            prev = last[code][0]
            close = prev * (1.06 if code in ("2409", "3481") else 1.005)
            vol = 15_000_000 if code in ("2409", "3481") else 5_000_000
            out.append({"Date": roc(TODAY), "Code": code, "Name": name, "TradeVolume": f"{vol:,}",
                        "TradeValue": f"{int(vol * close):,}", "ClosingPrice": f"{close:.2f}",
                        "OpeningPrice": f"{prev * 1.025:.2f}", "Change": f"{close - prev:.2f}"})
        return out
    if "tpex_mainboard" in url:
        prev = last_otc["6182"][0]
        return [{"Date": roc(TODAY), "SecuritiesCompanyCode": "6182", "CompanyName": "合晶", "Close": f"{prev * 1.07:.2f}",
                 "Change": f"+{prev * 0.07:.2f}", "Open": f"{prev * 1.03:.2f}", "TradingShares": "9,000,000",
                 "TransactionAmount": "130,000,000"}]
    if "holidaySchedule" in url:
        return [{"Date": "1160101", "Name": "中華民國開國紀念日"}]
    return None


daily.get = stock_ai.get = fake_get
daily.fetch_yahoo = lambda s: dict(close=100, pct={"^SOX": -0.8}.get(s, 0.4), m1=1, date="2026-12-30")


class R:
    def __init__(self, j, code=200):
        self._j, self.status_code, self.ok, self.text = j, code, code < 400, json.dumps(j)

    def json(self):
        return self._j


SENT = []


def fake_post(url, json=None, headers=None, timeout=None):  # noqa: A002
    assert "ntfy" in url, url
    SENT.append(json)
    return R({})


def fake_collect(sources):
    q = " ".join(str(x[1]) for x in sources)
    now = 1798650000
    if "群創" in q:
        return [dict(title="群創 虧損擴大 遭下修", link="https://example.com/a", src="A報", ts=now),
                dict(title="群創 跌破季線", link="https://example.com/b", src="B報", ts=now)]
    if "合晶" in q:
        return [dict(title="合晶 接獲大單 營收成長", link="https://example.com/c", src="C報", ts=now)]
    if "美股" in q:
        return [dict(title="美股 收高 科技股走強", link="https://example.com/d", src="CNBC", ts=now)]
    return []


daily.collect = fake_collect


def fake_requests_get(url, headers=None, timeout=None):
    if "TaiwanFuturesDaily" in url:
        return R({"data": [{"date": "2026-12-30", "futures_id": "TX", "contract_date": "202601", "close": 23000, "spread": -400,
                            "spread_per": -1.71, "trading_session": "after_market"},
                           {"date": "2026-12-30", "futures_id": "TX", "contract_date": "202601/202602", "close": 1,
                            "spread": 0, "spread_per": 0, "trading_session": "after_market"}]})
    if "MarginPurchase" in url:
        return R({"data": [{"date": "2026-12-30", "MarginPurchaseTodayBalance": 5300, "MarginPurchaseYesterdayBalance": 5000}]})
    if "Institutional" in url:
        return R({"data": [{"date": "2026-12-30", "name": "Foreign_Investor", "buy": 900000, "sell": 100000},
                           {"date": "2026-12-30", "name": "Investment_Trust", "buy": 0, "sell": 50000}]})
    return R({}, 404)


stock_ai.requests.get = fake_requests_get
daily.time.sleep = lambda s: None
stock_ai.requests.post = fake_post
stock_ai.NOW = lambda: dt.datetime(2026, 12, 31, 7, 35, tzinfo=daily.TW)
stock_ai.run(force=True)
stock_ai.run(force=True)  # 同一份資料跑兩次，虛擬交易不會重複下單
SENT.clear()
(daily.DOCS / "stock-ai" / "today.json").unlink()
stock_ai.run()
pub = json.loads((daily.DOCS / "stock-ai" / "today.json").read_text(encoding="utf-8"))
codes = [p["code"] for p in pub["picks"]]
assert "2409" in codes and "3481" in codes and "6182" in codes, codes
assert "1101" not in codes, "30 元不在 5–20 區間"
dec = {r["code"]: r for r in pub["rule_check"]}
assert dec["3481"]["verdict"] == "不符規則" and "新聞偏利空" in dec["3481"]["fails"], dec["3481"]
assert pub["news"]["stocks"]["6182"]["tag"] in ("利多", "已反映")
r6 = pub["risk"]["stocks"]["6182"]
assert r6["shares"] and r6["stop_loss_twd"] <= 300 and r6["fee_pct"] > 0, r6
txt = (daily.DOCS / "stock-ai" / "today.txt").read_text(encoding="utf-8")
assert "【今天的股（小白版）】" in txt and "【5 風險管理員】" in txt and len(txt) < 4000, len(txt)
page = (daily.DOCS / "stock-ai" / "index.html").read_text(encoding="utf-8")
assert "今天的股" in page and "決定" in page
assert len(SENT) == 1 and "今天：" in SENT[0]["title"]
assert "停損" in SENT[0]["message"].split("**1 掃描**")[0], "推播要先列股"
assert "夜盤" in SENT[0]["message"] and pub["night"]["pct"] == -1.71
assert SENT[0]["message"].startswith("**今天：") and "今天：" in SENT[0]["title"], SENT[0]["title"]
assert txt.startswith("今天：") and "這是我的看法" in page
assert any("台指期夜盤大跌" in r["shrinks"] for r in pub["rule_check"])
assert pub["chips"]["6182"]["foreign"] == 800 and pub["chips"]["6182"]["margin"] == 300, pub["chips"]["6182"]
assert all(r["light"] in ("綠燈", "黃燈", "紅燈") for r in pub["rule_check"])
assert "名詞小辭典" in page and "停損" in page and "MIT" in page
assert len(SENT[0]["message"].encode()) < 3900

# 排程跑過一次後，同一天再跑：跳過；休市：跳過
stock_ai.run()
assert len(SENT) == 1
stock_ai.NOW = lambda: dt.datetime(2027, 1, 1, 7, 35, tzinfo=daily.TW)
stock_ai.run()
assert len(SENT) == 1
# 虛擬交易：第 1 天推薦 → 第 2 天開盤買 → 第 2 天收盤跌破停損 → 第 3 天開盤賣
pp = json.loads((daily.DATA / "stock_ai" / "paper.json").read_text(encoding="utf-8"))
assert len(pp["pending"]) == 3 and not pp["positions"], pp
sa = daily.load_json(tmp / "config.json")["stock_ai"]
o = pp["pending"][0]
code = o["code"]
picks0 = []
d2 = {code: dict(date="2026-12-31", open=o["stop"] + 1.0, close=o["stop"] - 0.2, name=o["name"])}
pp = stock_ai.paper_step(picks0, {}, d2, sa)
pos = [x for x in pp["positions"] if x["code"] == code][0]
assert pos["buy_price"] == o["stop"] + 1.0 and pos["shares"] > 0 and pos["exit"]["why"] == "收盤跌破停損", pos
pp2 = stock_ai.paper_step(picks0, {}, d2, sa)  # 同一天再跑一次不會重複買賣
assert len(pp2["positions"]) == len(pp["positions"]) and not pp2["closed"]
d3 = {code: dict(date="2027-01-04", open=o["stop"] - 0.3, close=o["stop"] - 0.3, name=o["name"])}
pp = stock_ai.paper_step(picks0, {}, d3, sa)
tr = pp["closed"][0]
assert tr["sell_price"] == o["stop"] - 0.3 and tr["pnl_twd"] < 0 and pp["summary"]["win_rate"] == 0.0, tr
assert pp["summary"]["equity"] < 10000
print("虛擬交易：", tr["code"], tr["buy_price"], "→", tr["sell_price"], tr["sell_why"], tr["pnl_twd"], "元")

print("\n全部通過。初篩：", [(r["code"], r["verdict"], r["rr"]) for r in pub["rule_check"]])
print("today.txt：\n" + txt)
print("推播：\n" + SENT[0]["message"])
shutil.rmtree(tmp)
