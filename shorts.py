"""台股日報 Shorts：讀 data/shorts.json（daily.py 產生）→ 做一支 1080x1920 直式短影片＋封面＋標題/腳本/說明欄。
輸出到 docs/shorts/（網站上的 /shorts/ 頁面可以直接看、下載、複製說明欄）。只產生檔案，不會上傳到任何平台。

用法：
  python shorts.py            # 今天的影片還沒做才做
  python shorts.py --force    # 重做
  python shorts.py --check    # 只檢查：需要做回傳 0，不需要回傳 1
"""
import datetime as dt
import glob
import html
import json
import os
import pathlib
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(os.getenv("DAILY_ROOT", pathlib.Path(__file__).parent))
SRC = ROOT / "data" / "shorts.json"
OUT = ROOT / "docs" / "shorts"
KEEP_DAYS = 10

W, H, FPS = 1080, 1920, 30
BG = (12, 16, 24); PANEL = (24, 30, 42); WHITE = (245, 247, 250); GREY = (150, 160, 175)
DOWN = (34, 197, 94)   # 台灣慣例：跌＝綠
UP = (239, 68, 68)     # 漲＝紅
ACC = (250, 204, 21)


def find_font():
    for pat in ["/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-*.ttc",
                "/usr/share/fonts/**/NotoSansCJK*.ttc", "/usr/share/fonts/**/*CJK*.tt?"]:
        hits = sorted(glob.glob(pat, recursive=True))
        if hits:
            return hits[0]
    sys.exit("找不到中文字型（請安裝 fonts-wqy-zenhei）")


_fonts = {}


def F(s):
    if s not in _fonts:
        if "path" not in _fonts:
            _fonts["path"] = find_font()
        _fonts[s] = ImageFont.truetype(_fonts["path"], s)
    return _fonts[s]


# ---------------- 文字 ----------------
def col(v):
    return UP if v > 0 else DOWN if v < 0 else WHITE


def zh_k(n):
    return "一兩三四五六七八九"[n - 1] if 1 <= n <= 9 else str(n)


def fmt(v, dec=0):
    return f"{v:,.{dec}f}"


def short_name(w):
    return w["code"] if w["code"].startswith("00") or len(w["name"]) > 4 else w["name"]


def move_word(v, up="漲", down="跌"):
    return up if v > 0 else down


def build_story(d):
    t = d.get("taiex") or {}
    pts, pct, close = t.get("pts") or 0.0, t.get("pct") or 0.0, t.get("close") or 0.0
    down = pts < 0
    day = dt.date.fromisoformat(d["day"])
    md = f"{day.month}/{day.day}"
    if pts == 0:
        verb = "平盤"
    elif down:
        verb = "重挫" if pct <= -2 else "大跌" if pct <= -1 else "收黑"
    else:
        verb = "狂漲" if pct >= 2 else "大漲" if pct >= 1 else "收紅"
    big = abs(pts) >= 1000
    if big:
        hook1, hook2 = "台股一天", ("蒸發" if down else "狂噴") + zh_k(int(abs(pts) // 1000)) + "千點"
        title_core = f"台股一天{'蒸發' if down else '狂噴'} {fmt(abs(pts))} 點"
    elif pts == 0:
        hook1, hook2, title_core = "台股今天", "平盤作收", "台股平盤作收"
    else:
        hook1, hook2 = "台股今天", f"{verb} {fmt(abs(pts))} 點"
        title_core = f"台股{verb} {fmt(abs(pts))} 點"
    hook_say = hook1 + hook2 + "！"

    secs = d.get("sectors") or []
    n_up = sum(1 for x in secs if x["pct"] > 0)
    n_dn = sum(1 for x in secs if x["pct"] < 0)
    if secs and n_dn == len(secs):
        sec_sum = "所有類股全部收黑"
    elif secs and n_up == len(secs):
        sec_sum = "所有類股全部收紅"
    elif secs:
        sec_sum = f"{n_up} 類上漲、{n_dn} 類下跌"
    else:
        sec_sum = ""

    bfi = d.get("bfi")
    watch = d.get("watch") or []
    S = dict(big=big, md=md, day=d["day"], close=close, pts=pts, pct=pct, down=down, hook1=hook1, hook2=hook2,
             hook_say=hook_say, sec_sum=sec_sum, bfi=bfi, watch=watch, secs=secs,
             page_url=d.get("page_url") or "", title=f"{title_core}！{md} 盤後 30 秒重點 #shorts")

    scenes = [("hook", 3.0, hook_say, hook_say)]
    idx_cap = f"{day.month}月{day.day}號加權指數收 {fmt(close)} 點|{verb if pts else '平盤'} {fmt(abs(pts))} 點，{move_word(pct, '漲幅', '跌幅')} {abs(pct):.2f}%"
    scenes.append(("index", 5.5, idx_cap, idx_cap.replace("|", "，") + "。"))

    if bfi and bfi.get("合計") is not None:
        tot, fx = bfi["合計"], bfi.get("外資") or 0.0
        cap = (f"三大法人合計{move_word(tot, '買超', '賣超')} {fmt(abs(tot))} 億|"
               f"外資{move_word(fx, '買超', '賣超')} {fmt(abs(fx))} 億")
        scenes.append(("inst", 6.0, cap, cap.replace("|", "，") + "。"))

    if watch:
        ups = sum(1 for w in watch if w["pct"] > 0)
        dns = sum(1 for w in watch if w["pct"] < 0)
        head = "權值股全面走弱" if dns == len(watch) else "權值股全面走強" if ups == len(watch) else "權值股漲跌互見"
        stocks = [w for w in watch if not w["code"].startswith("00")]
        pick = [w for w in stocks if w["code"] == "2330"]
        pick += sorted([w for w in stocks if w["code"] != "2330"], key=lambda w: -abs(w["pct"]))[:3 - len(pick)]
        parts = [f"{w['name']}{move_word(w['pct'])} {abs(w['pct']):.1f}%" if w["pct"] else f"{w['name']}平盤" for w in pick]
        cap = head + "|" + "，".join(parts[:2]) + ("|" + "，".join(parts[2:]) if parts[2:] else "")
        scenes.append(("stocks", 7.0, cap, head + "，" + "，".join(parts) + "。"))

    if len(secs) >= 4:
        if down:
            a, bs = secs[0], list(reversed(secs[-3:]))
            cap = (f"{sec_sum}|{'最抗跌' if a['pct'] <= 0 else '逆勢上漲'}是{a['name']}"
                   f"|跌最重是{bs[0]['name']}，{move_word(bs[0]['pct'])} {abs(bs[0]['pct']):.1f}%")
        else:
            a, bs = secs[-1], secs[:3]
            cap = (f"{sec_sum}|{'最弱勢' if a['pct'] >= 0 else '逆勢下跌'}是{a['name']}"
                   f"|漲最多是{bs[0]['name']}，{move_word(bs[0]['pct'])} {abs(bs[0]['pct']):.1f}%")
        S["sec_a"], S["sec_b"] = a, bs
        scenes.append(("sector", 6.0, cap, cap.replace("|", "，") + "。"))

    scenes.append(("cta", 3.5, "每天盤後重點，看說明欄網站", "每天盤後重點，看說明欄網站。僅供參考，不構成投資建議。"))
    t0, timed = 0.0, []
    for key, dur, cap, say in scenes:
        timed.append((key, t0, t0 + dur, cap, say))
        t0 += dur
    S["scenes"], S["total"] = timed, t0
    return S


def text_file(S):
    lines = ["【影片標題】", S["title"], "", f"【口播腳本（約 {S['total']:.0f} 秒，照畫面順序）】"]
    for _, a, b, _, say in S["scenes"]:
        lines.append(f"{a:.0f}–{b:.0f} 秒：{say}")
    desc = [f"{S['md']} 台股盤後重點："]
    if S["close"]:
        desc.append(f"・加權指數收 {fmt(S['close'], 2)}，{move_word(S['pts'])} {fmt(abs(S['pts']), 2)} 點（{S['pct']:+.2f}%）")
    b = S["bfi"]
    if b and b.get("合計") is not None:
        desc.append(f"・三大法人合計{move_word(b['合計'], '買超', '賣超')} {fmt(abs(b['合計']), 1)} 億，"
                    f"其中外資{move_word(b.get('外資') or 0, '買超', '賣超')} {fmt(abs(b.get('外資') or 0), 1)} 億")
    if S["watch"]:
        desc.append("・" + "、".join(f"{w['name']} {w['pct']:+.2f}%" for w in S["watch"] if not w["code"].startswith("00")))
    if S.get("sec_b"):
        desc.append(f"・{S['sec_sum']}；" + "、".join(f"{x['name']} {x['pct']:+.2f}%" for x in S["sec_b"]))
    desc += ["", "每天盤後完整日報（大盤、法人、自選股、ETF）：", S["page_url"], "",
             "資料來源：臺灣證券交易所公開資料。內容僅供參考，不構成投資建議。"]
    tags = "#台股 #台積電 #股市 #盤後 #shorts"
    S["desc"], S["tags"] = "\n".join(desc), tags
    return "\n".join(lines + ["", "【說明欄】"] + desc + ["", "【Hashtag】", tags]) + "\n"


# ---------------- 畫面 ----------------
def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def center(d, y, text, font, fill):
    w = d.textlength(text, font=font)
    d.text(((W - w) / 2, y), text, font=font, fill=fill)


def fit(d, text, size, maxw=980):
    while size > 30 and d.textlength(text, font=F(size)) > maxw:
        size -= 4
    return F(size)


def wrap(d, text, font, maxw):
    """超過寬度時，盡量在「，、」後面換行，不把數字切開。"""
    lines, cur = [], ""
    for ch in text:
        if cur and d.textlength(cur + ch, font=font) > maxw:
            cut = max(cur.rfind("，"), cur.rfind("、"), cur.rfind("："))
            if cut > 0:
                lines.append(cur[:cut + 1]); cur = cur[cut + 1:].lstrip() + ch
            else:
                lines.append(cur); cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def header(d, S, t):
    d.rectangle([0, 0, W, 14], fill=PANEL)
    d.rectangle([0, 0, int(W * t / S["total"]), 14], fill=ACC)
    center(d, 110, "台股日報  " + S["day"].replace("-", "/"), F(50), GREY)


def caption(d, text):
    f = F(56)
    lines = [ln for part in text.split("|") for ln in wrap(d, part, f, 900)]
    y0 = 1330
    d.rounded_rectangle([60, y0 - 20, W - 60, y0 - 20 + len(lines) * 76 + 40], 28, fill=(0, 0, 0))
    for i, ln in enumerate(lines):
        center(d, y0 + i * 76, ln, f, WHITE)


def s_hook(d, S, lt):
    c = col(S["pts"])
    center(d, 330, S["hook1"], fit(d, S["hook1"], 130), WHITE)
    center(d, 490, S["hook2"], fit(d, S["hook2"], 150), c)
    arrow = "▼" if S["pts"] < 0 else "▲" if S["pts"] > 0 else "＝"
    if S["big"]:
        center(d, 720, f"{arrow} {fmt(abs(S['pts']))} 點", F(170), c)
        center(d, 940, f"加權指數  {S['pct']:+.2f}%", F(80), ACC)
    else:
        center(d, 720, f"{arrow} {abs(S['pct']):.2f}%", F(170), c)
        center(d, 940, f"加權指數收 {fmt(S['close'])}", F(80), ACC)


def s_index(d, S, lt):
    center(d, 300, "加權指數收盤", F(70), GREY)
    k = ease(lt / 1.6)
    center(d, 410, fmt(S["close"] - S["pts"] * (1 - k), 2), F(150), WHITE)
    c = col(S["pts"])
    if ease((lt - 1.2) / 0.6) > 0:
        arrow = "▼" if S["pts"] < 0 else "▲"
        center(d, 620, f"{arrow} {fmt(abs(S['pts']), 2)}", F(110), c)
        center(d, 770, f"（{S['pct']:+.2f}%）", F(90), c)
    if S["sec_sum"] and ease((lt - 2.6) / 0.6) > 0:
        d.rounded_rectangle([140, 960, 940, 1110], 30, fill=PANEL)
        center(d, 990, S["sec_sum"], fit(d, S["sec_sum"], 70, 760), ACC)


def bars(d, lt, title, unit, rows, y0, rowh, label_w=250, dec=1, suffix=""):
    center(d, 270, title, F(76), WHITE)
    center(d, 370, unit, F(44), GREY)
    vmax = max([abs(v) for _, v, _ in rows] + [1e-9])
    x0 = 60 + label_w
    maxlen = W - 60 - x0 - 280
    for i, (name, val, hi) in enumerate(rows):
        k = ease((lt - 0.4 - i * 0.45) / 0.9)
        if k <= 0:
            continue
        y = y0 + i * rowh
        d.text((60, y + 8), name, font=fit(d, name, 64 if hi else 60, label_w - 10), fill=ACC if hi else WHITE)
        ln = max(8, int(maxlen * abs(val) / vmax * k))
        c = col(val)
        d.rounded_rectangle([x0, y, x0 + ln, y + 80], 14, fill=c)
        d.text((x0 + ln + 20, y + 10), f"{val * k:+,.{dec}f}{suffix}", font=F(58), fill=c)


def s_inst(d, S, lt):
    b = S["bfi"]
    rows = [(k, b.get(k) or 0.0, False) for k in ("外資", "投信", "自營商")] + [("合計", b["合計"], True)]
    bars(d, lt, "三大法人買賣超", "單位：億元（正＝買超，負＝賣超）", rows, 480, 150)


def s_stocks(d, S, lt):
    ws = sorted(S["watch"], key=lambda w: w["pct"] if S["down"] else -w["pct"])
    rows = [(short_name(w), w["pct"], False) for w in ws[:6]]
    tsmc = next((w for w in S["watch"] if w["code"] == "2330"), None)
    unit = f"台積電收 {fmt(tsmc['close'], 0 if tsmc['close'] >= 100 else 2)} 元" if tsmc else "收盤漲跌幅"
    bars(d, lt, "權值股收盤漲跌", unit, rows, 470, 130, dec=2, suffix="%")


def s_sector(d, S, lt):
    a, bs = S["sec_a"], S["sec_b"]
    center(d, 270, "類股表現", F(76), WHITE)
    center(d, 370, S["sec_sum"], F(48), GREY)
    if S["down"]:
        la = "最抗跌" if a["pct"] <= 0 else "逆勢上漲"
        lb = "跌最重"
    else:
        la = "最弱勢" if a["pct"] >= 0 else "逆勢下跌"
        lb = "漲最多"
    if ease((lt - 0.3) / 0.6) > 0:
        d.rounded_rectangle([80, 470, W - 80, 700], 30, fill=PANEL)
        d.text((130, 500), la, font=F(50), fill=GREY)
        d.text((130, 580), a["name"], font=fit(d, a["name"], 80, 500), fill=WHITE)
        t = f"{a['pct']:+.2f}%"
        d.text((W - 130 - d.textlength(t, font=F(90)), 570), t, font=F(90), fill=col(a["pct"]))
    if ease((lt - 1.3) / 0.6) > 0:
        d.rounded_rectangle([80, 750, W - 80, 1180], 30, fill=PANEL)
        d.text((130, 780), lb, font=F(50), fill=GREY)
        for i, x in enumerate(bs):
            y = 860 + i * 100
            d.text((130, y), x["name"], font=fit(d, x["name"], 70, 480), fill=WHITE)
            v = f"{x['pct']:+.2f}%"
            d.text((W - 130 - d.textlength(v, font=F(76)), y - 4), v, font=F(76), fill=col(x["pct"]))


def s_cta(d, S, lt):
    center(d, 380, "每天盤後重點", F(100), WHITE)
    center(d, 530, "一頁看完", F(100), ACC)
    center(d, 720, "大盤｜法人｜自選股｜ETF", F(56), GREY)
    if ease((lt - 0.4) / 0.6) > 0:
        d.rounded_rectangle([140, 860, 940, 1010], 40, fill=ACC)
        center(d, 892, "網站連結在說明欄", F(66), BG)
    center(d, 1110, "資料來源：證交所公開資料", F(40), GREY)
    center(d, 1170, "僅供參考，不構成投資建議", F(46), WHITE)


DRAW = dict(hook=s_hook, index=s_index, inst=s_inst, stocks=s_stocks, sector=s_sector, cta=s_cta)


def frame(S, t):
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    sc = S["scenes"]
    for i, (key, a, b, cap, _) in enumerate(sc):
        if a <= t < b or (i == len(sc) - 1 and t >= b):
            header(d, S, t)
            DRAW[key](d, S, t - a)
            if key != "hook":
                caption(d, cap)
            break
    return im


def render(S, mp4, cover):
    frame(S, 0).save(cover, optimize=True)
    n = int(S["total"] * FPS)
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                          "-r", str(FPS), "-i", "-", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-shortest",
                          "-c:v", "libx264", "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p",
                          "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(mp4)], stdin=subprocess.PIPE)
    for i in range(n):
        p.stdin.write(frame(S, i / FPS).tobytes())
    p.stdin.close()
    if p.wait() != 0:
        sys.exit("ffmpeg 失敗")


# ---------------- 網頁 ----------------
PAGE_CSS = """body{margin:0;background:#0c1018;color:#f5f7fa;font-family:-apple-system,"PingFang TC","Noto Sans TC",sans-serif}
main{max-width:560px;margin:auto;padding:16px}h1{font-size:22px}a{color:#facc15}
section{background:#181e2a;border-radius:14px;padding:14px;margin:14px 0}h2{font-size:18px;margin:0 0 10px}
video{width:100%;border-radius:10px;background:#000}.btn{display:inline-block;background:#facc15;color:#0c1018;border:0;
border-radius:10px;padding:10px 14px;font-size:16px;font-weight:600;text-decoration:none;margin:8px 8px 0 0}
textarea,input{width:100%;box-sizing:border-box;background:#0c1018;color:#f5f7fa;border:1px solid #333;border-radius:8px;
padding:8px;font-size:15px}textarea{height:220px}.lbl{color:#96a0af;font-size:14px;margin-top:12px}.muted{color:#96a0af;font-size:13px}"""


def build_page():
    days = sorted({p.stem for p in OUT.glob("*.mp4")}, reverse=True)
    secs = []
    for i, day in enumerate(days):
        meta = json.loads((OUT / f"{day}.json").read_text(encoding="utf-8")) if (OUT / f"{day}.json").exists() else {}
        e = html.escape
        tid, did = f"t{i}", f"d{i}"
        secs.append(
            f'<section><h2>{e(day)}{"（最新）" if i == 0 else ""}</h2>'
            f'<video controls playsinline preload="{"metadata" if i == 0 else "none"}" poster="{day}.png" src="{day}.mp4"></video>'
            f'<a class="btn" href="{day}.mp4" download="tw-daily-{day}-shorts.mp4">下載影片</a>'
            f'<a class="btn" href="{day}.txt">腳本全文</a>'
            f'<div class="lbl">標題</div><input id="{tid}" readonly value="{e(meta.get("title", ""))}">'
            f'<button class="btn" onclick="cp(\'{tid}\',this)">複製標題</button>'
            f'<div class="lbl">說明欄（含 Hashtag）</div><textarea id="{did}" readonly>{e(meta.get("desc", ""))}</textarea>'
            f'<button class="btn" onclick="cp(\'{did}\',this)">複製說明欄</button></section>')
    body = "".join(secs) or "<p>還沒有影片</p>"
    page = (f'<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>台股日報 Shorts</title>'
            f'<style>{PAGE_CSS}</style></head><body><main><h1>台股日報 Shorts</h1>'
            f'<p class="muted">每個交易日收盤後自動產生，保留最近 {KEEP_DAYS} 天。下載後自己上傳 YouTube，標題和說明欄按按鈕複製。'
            f'<a href="../">回日報</a></p>{body}</main>'
            '<script>function cp(id,b){const el=document.getElementById(id);'
            'const t=el.value;(navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject())'
            '.catch(()=>{el.select();document.execCommand("copy")}).finally(()=>{b.textContent="已複製"})}</script>'
            '</body></html>')
    (OUT / "index.html").write_text(page, encoding="utf-8")


def cleanup():
    days = sorted({p.stem for p in OUT.glob("*.mp4")})
    for day in days[:-KEEP_DAYS]:
        for ext in ("mp4", "png", "txt", "json"):
            f = OUT / f"{day}.{ext}"
            if f.exists():
                f.unlink()


def main():
    force = "--force" in sys.argv
    if not SRC.exists():
        print("沒有 data/shorts.json，跳過")
        sys.exit(1 if "--check" in sys.argv else 0)
    d = json.loads(SRC.read_text(encoding="utf-8"))
    mp4 = OUT / f"{d['day']}.mp4"
    need = force or not mp4.exists()
    if "--check" in sys.argv:
        print("需要產生" if need else f"{d['day']} 影片已經有了")
        sys.exit(0 if need else 1)
    if not need:
        print(f"{d['day']} 影片已經有了，跳過")
        return
    OUT.mkdir(parents=True, exist_ok=True)
    S = build_story(d)
    txt = text_file(S)
    render(S, mp4, OUT / f"{d['day']}.png")
    (OUT / f"{d['day']}.txt").write_text(txt, encoding="utf-8")
    (OUT / f"{d['day']}.json").write_text(json.dumps(dict(title=S["title"], desc=S["desc"] + "\n\n" + S["tags"]),
                                                     ensure_ascii=False), encoding="utf-8")
    cleanup()
    build_page()
    print("完成：", mp4, f"{S['total']:.0f} 秒")


if __name__ == "__main__":
    main()
