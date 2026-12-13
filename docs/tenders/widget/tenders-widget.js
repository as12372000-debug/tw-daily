// 區公所標案 iPhone 小工具（Scriptable）
// 小工具設定的 Parameter 打「展耀」或「鑫富」，沒填就是展耀。
const BASE = "https://as12372000-debug.github.io/tw-daily/tenders/";
const FIRMS = { "展耀": "a", "鑫富": "xinfu" };
const param = String(args.widgetParameter || "展耀").trim();
const name = FIRMS[param] ? param : "展耀";
const slug = FIRMS[name];
const fam = config.widgetFamily || "large";
const ROWS = { small: 2, medium: 3, large: 6, extraLarge: 6 }[fam] || 6;

const C = {
  bg: Color.dynamic(new Color("#ffffff"), new Color("#1a1f24")),
  ink: Color.dynamic(new Color("#1b2129"), new Color("#e8ebee")),
  mut: Color.dynamic(new Color("#6b7480"), new Color("#98a2ac")),
  acc: Color.dynamic(new Color("#0f766e"), new Color("#2dd4bf")),
  red: new Color("#d6333a"),
  amb: new Color("#d97706"),
};

async function load() {
  const fm = FileManager.local();
  const cache = fm.joinPath(fm.cacheDirectory(), "tenders-" + slug + ".json");
  try {
    const r = new Request(BASE + slug + "/widget.json");
    r.timeoutInterval = 15;
    const d = await r.loadJSON();
    if (!d || !Array.isArray(d.items)) throw new Error("bad data");
    fm.writeString(cache, JSON.stringify(d));
    return { d, offline: false };
  } catch (e) {
    if (fm.fileExists(cache)) return { d: JSON.parse(fm.readString(cache)), offline: true };
    return { d: null, offline: true };
  }
}

function left(iso) {
  if (!iso) return { t: "看公告", c: C.mut, ms: Infinity };
  const ms = new Date(iso) - new Date();
  if (ms < 0) return { t: "已截止", c: C.mut, ms };
  const d = Math.floor(ms / 864e5), h = Math.floor((ms % 864e5) / 36e5);
  const c = ms < 3 * 864e5 ? C.red : ms < 7 * 864e5 ? C.amb : C.mut;
  return { t: d > 0 ? "剩" + d + "天" : "剩" + h + "時", c, ms };
}

function txt(stack, s, size, color, bold) {
  const t = stack.addText(s);
  t.font = bold ? Font.boldSystemFont(size) : Font.systemFont(size);
  t.textColor = color;
  t.lineLimit = 1;
  return t;
}

const w = new ListWidget();
w.backgroundColor = C.bg;
w.setPadding(12, 14, 10, 14);
w.url = BASE + slug + "/";
w.refreshAfterDate = new Date(Date.now() + 2 * 3600e3);

const { d, offline } = await load();
// 天數由網站資料決定（目前 7 天），之後要改不用重貼程式碼。
const DAYS = (d && d.days) || 7;
const all = d ? d.items.filter(i => left(i.dl).ms > 0) : [];
const items = all.filter(i => left(i.dl).ms < DAYS * 864e5);
const soon = items.length;

const hd = w.addStack();
hd.centerAlignContent();
txt(hd, name + " 標案", fam === "small" ? 13 : 15, C.ink, true);
hd.addSpacer();
if (d) txt(hd, "⏰" + soon, fam === "small" ? 12 : 13, soon ? C.red : C.mut, true);
if (fam !== "small" && d) {
  const sub = w.addStack();
  txt(sub, DAYS + " 天內截止 " + soon + " 件・全部可投 " + all.length + " 件" + (d.counts && d.counts.new ? "・新 " + d.counts.new : ""), 11, C.mut, false);
}
w.addSpacer(6);

if (!d) {
  txt(w, "無法更新，稍後再試", 13, C.mut, false);
} else if (!items.length) {
  txt(w, DAYS + " 天內沒有要截止的標案", 13, C.mut, false);
} else {
  items.slice(0, ROWS).forEach((i, n) => {
    const l = left(i.dl);
    if (fam === "small") {
      const t = w.addText(i.title);
      t.font = Font.semiboldSystemFont(12); t.textColor = C.ink; t.lineLimit = 1;
      const s = w.addStack();
      txt(s, i.amount, 11, C.acc, true); s.addSpacer(4); txt(s, l.t, 11, l.c, true);
    } else {
      const r = w.addStack();
      r.centerAlignContent();
      if (i.url) r.url = i.url;
      txt(r, (i.new ? "🆕" : "") + i.title, 13, C.ink, false);
      r.addSpacer(6);
      txt(r, i.amount, 12, C.acc, true);
      r.addSpacer(6);
      txt(r, l.t, 12, l.c, true);
      if (fam !== "medium" && (i.unit || i.needs)) {
        const s = w.addStack();
        txt(s, i.unit + (i.needs ? "・需：" + i.needs : ""), 10.5, i.needs ? C.amb : C.mut, false);
      }
    }
    if (n < ROWS - 1) w.addSpacer(fam === "small" ? 3 : 4);
  });
}
w.addSpacer();
if (d) txt(w, (offline ? "離線，顯示上次資料・" : "") + d.updated + " 更新", 9.5, C.mut, false);

if (config.runsInWidget) Script.setWidget(w);
else await w.presentLarge();
Script.complete();
