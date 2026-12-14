// 糰糰：桌面養成小寵物（Scriptable）
// 安裝：小工具長按 → 編輯小工具 → Script 選這支、When Interacting 選「Run Script」。
// 點小工具會跳出選單：吃飯、點心、清便便、吃藥、陪牠玩、看牠跑。
// 會餓、會大便、會生病，放著不管大約半天就會死。睡覺時間（預設 0:00–7:00）牠也在睡，不會死也不會吵你。

// ===== 糰糰：共用畫法（小工具和網頁用同一份）=====
// 六種蛋：蛋 → 寶寶蛋 → 好小孩蛋／壞小孩蛋 → 天使蛋／惡魔蛋
const FORMS = {
  egg:   { name: "蛋",       body: "#FFF7EC", acc: "spots" },
  baby:  { name: "寶寶蛋",   body: "#FFE6EF", acc: "crack" },
  good:  { name: "好小孩蛋", body: "#FFCFE2", acc: "bow",   how: "寶寶蛋時期照顧得好" },
  bad:   { name: "壞小孩蛋", body: "#CDB9F4", acc: "nubs",  how: "寶寶蛋時期常被放著不管" },
  angel: { name: "天使蛋",   body: "#FFF7FB", acc: "angel", how: "小孩時期也照顧得好" },
  devil: { name: "惡魔蛋",   body: "#D9A6F0", acc: "devil", how: "小孩時期被疏忽" },
};
const DEX = ["good", "bad", "angel", "devil"];
// 五種心情（對應圖片的五欄）
const MOODS = ["happy", "hungry", "sick", "sleep", "angry"];
const MOOD_NAME = { happy: "開心", hungry: "肚子餓", sick: "生病", sleep: "睡覺", angry: "生氣／髒兮兮" };
// 換成自己的圖：網站 pet/img/ 放「形態-心情.png」，例如 good-hungry.png；道具 poop、grave、food、medicine、heart.png
function spriteKey(form, mood) { return form + "-" + mood; }
const INK = { line: "#8C5A72", eye: "#4A2B3A", blush: "#FF9DB8", ear: "#FFB3CB", mouth: "#C0506E" };

function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
function hx(h) { h = h.replace("#", ""); return [0, 2, 4].map(i => parseInt(h.substr(i, 2), 16)); }
function mix(a, b, t) {
  const A = hx(a), B = hx(b);
  return "#" + A.map((v, i) => Math.round(v + (B[i] - v) * t).toString(16).padStart(2, "0")).join("");
}
function rng(seed) { // 固定種子的亂數
  let a = seed >>> 0;
  return function () { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
}

// 時段場景
const SCENES = {
  sleep:     { sky: ["#141B3A", "#2E3A6E"], ground: "#24402F", moon: 1, stars: 1, ink: "#EEF0FF", pose: "sleep", msgs: ["Zzz…", "呼嚕…", "（睡得很香）"] },
  night:     { sky: ["#22305E", "#4A4F8C"], ground: "#2F5238", moon: 1, stars: 1, ink: "#EEF0FF", pose: "idle", msgs: ["放鬆一下", "今天辛苦了", "要睡了嗎？"] },
  morning:   { sky: ["#FFD2A1", "#BEE6FF"], ground: "#8ACB76", sun: "rise", ink: "#3A2A1A", pose: "wave", msgs: ["早安！", "起床囉～", "今天也慢慢來"] },
  day:       { sky: ["#7EC8F2", "#D8F1FF"], ground: "#7CC26B", sun: "high", clouds: 1, ink: "#1E3445", pose: "run", msgs: ["出門跑一圈！", "衝衝衝～", "我去探路"] },
  noon:      { sky: ["#8FD3F7", "#E6F6FF"], ground: "#7CC26B", sun: "high", clouds: 1, ink: "#1E3445", pose: "idle", msgs: ["中午了耶", "你吃飯了嗎？", "曬太陽～"] },
  afternoon: { sky: ["#86CBEF", "#F3EBCB"], ground: "#86C46F", sun: "high", clouds: 1, ink: "#1E3445", pose: "run", msgs: ["下午也要喝水", "跑跑跑！", "休息一下眼睛"] },
  evening:   { sky: ["#F2946A", "#FFD8A0"], ground: "#6FA85E", sun: "set", ink: "#3A1E12", pose: "idle", msgs: ["收工囉", "晚餐吃什麼？", "夕陽好漂亮"] },
};
function sceneOf(h, sleeping) {
  if (sleeping) return SCENES.sleep;
  if (h >= 5 && h < 9) return SCENES.morning;
  if (h >= 9 && h < 12) return SCENES.day;
  if (h >= 12 && h < 14) return SCENES.noon;
  if (h >= 14 && h < 17) return SCENES.afternoon;
  if (h >= 17 && h < 19) return SCENES.evening;
  return SCENES.night;
}

function rrect(x, y, w, h, r) {
  return [["M", x + r, y], ["L", x + w - r, y], ["Q", x + w, y, x + w, y + r], ["L", x + w, y + h - r], ["Q", x + w, y + h, x + w - r, y + h],
    ["L", x + r, y + h], ["Q", x, y + h, x, y + h - r], ["L", x, y + r], ["Q", x, y, x + r, y]];
}
function starPts(x, y, R, r) {
  const c = [];
  for (let i = 0; i < 10; i++) {
    const a = -Math.PI / 2 + i * Math.PI / 5, rr = i % 2 ? r : R;
    c.push([i ? "L" : "M", x + Math.cos(a) * rr, y + Math.sin(a) * rr]);
  }
  return c;
}
function heart(G, x, y, r, col) {
  G.shape([["M", x, y + r * 0.9], ["Q", x - r * 1.5, y - r * 0.1, x - r * 0.7, y - r * 0.8], ["Q", x - r * 0.1, y - r * 1.2, x, y - r * 0.35],
    ["Q", x + r * 0.1, y - r * 1.2, x + r * 0.7, y - r * 0.8], ["Q", x + r * 1.5, y - r * 0.1, x, y + r * 0.9]], col, null, 0);
}

// 背景：天空、太陽/月亮/星星、雲、草地
function drawBackdrop(G, W, H, gy, sc, s, t, top) {
  t = t || 0; top = top || 0;
  G.sky(sc.sky[0], sc.sky[1], W, H);
  const R = rng(7);
  if (sc.stars) for (let i = 0; i < 22; i++) {
    const x = R() * W, y = R() * gy * 0.75, tw = 0.6 + 0.4 * Math.sin(t * 2 + i);
    G.ell(x, y, 1.3 * s * tw + 0.4, 1.3 * s * tw + 0.4, "#FFFBE0", null, 0);
  }
  if (sc.moon) {
    const mx = W * 0.84, my = top ? top + 20 * s : Math.min(H * 0.2, 34 * s);
    G.ell(mx, my, 12 * s, 12 * s, "#FFF4C2", null, 0);
    G.ell(mx + 5 * s, my - 3 * s, 10.5 * s, 10.5 * s, mix(sc.sky[0], sc.sky[1], my / H), null, 0);
  }
  if (sc.sun === "high") G.ell(W * 0.86, top ? top + 20 * s : Math.min(H * 0.18, 30 * s), 13 * s, 13 * s, "#FFE45C", null, 0);
  if (sc.sun === "rise") G.ell(W * 0.82, gy - 4 * s, 17 * s, 17 * s, "#FFC94A", null, 0);
  if (sc.sun === "set") G.ell(W * 0.16, gy - 2 * s, 19 * s, 19 * s, "#FF7A45", null, 0);
  if (sc.clouds) for (let i = 0; i < 2; i++) {
    const cx = ((R() * W + t * 6 * (i + 1)) % (W + 80 * s)) - 40 * s, cy = (14 + R() * 26) * s + H * 0.08 + top;
    G.ell(cx, cy, 16 * s, 7 * s, "#FFFFFFDD", null, 0);
    G.ell(cx + 10 * s, cy - 5 * s, 11 * s, 8 * s, "#FFFFFFDD", null, 0);
    G.ell(cx - 9 * s, cy - 2 * s, 9 * s, 6 * s, "#FFFFFFDD", null, 0);
  }
  G.rect(0, gy, W, H - gy, sc.ground);
  G.rect(0, gy, W, 2 * s, mix(sc.ground, "#000000", 0.12));
  const tuft = mix(sc.ground, "#000000", 0.2);
  for (let i = 0; i < Math.round(W / (26 * s)); i++) {
    const x = R() * W, y = gy + (6 + R() * Math.max(4, (H - gy) / s - 12)) * s;
    G.line([["M", x - 3 * s, y], ["L", x - 1 * s, y - 5 * s], ["L", x + 1 * s, y], ["L", x + 3 * s, y - 4 * s]], tuft, 1.4 * s);
  }
}

// 小星星閃光
function sparkle(G, x, y, r, col) {
  G.shape([["M", x, y - r], ["Q", x + r * 0.18, y - r * 0.18, x + r, y], ["Q", x + r * 0.18, y + r * 0.18, x, y + r], ["Q", x - r * 0.18, y + r * 0.18, x - r, y], ["Q", x - r * 0.18, y - r * 0.18, x, y - r]], col, null, 0);
}

function eggPath(x, cy, rx, ry) {
  return [["M", x, cy - ry], ["Q", x + rx * 0.96, cy - ry * 0.98, x + rx, cy + ry * 0.12], ["Q", x + rx, cy + ry * 0.96, x, cy + ry * 0.96],
    ["Q", x - rx, cy + ry * 0.96, x - rx, cy + ry * 0.12], ["Q", x - rx * 0.96, cy - ry * 0.98, x, cy - ry]];
}

// 蛋寶本體。x = 中心，gy = 地面。o.form = egg/baby/good/bad/angel/devil，o.mood = 五種心情之一
// o.img 有圖（裁好的那一格）就直接畫圖，沒有就用下面畫的
function drawPet(G, x, gy, s0, o) {
  const key = FORMS[o.form] ? o.form : "egg", fm = FORMS[key];
  const k = { egg: 0.8, baby: 0.76, good: 0.9, bad: 0.9, angel: 1, devil: 1 }[key];
  const s = s0 * k, d = o.dir || 1, f = o.f || 0, pose = o.pose || "idle", mood = o.mood || "happy";
  const L = 2.4 * s0, lift = o.lift || 0;
  G.ell(x, gy + 2 * s0, 34 * s * (lift ? 0.6 : 1), 5 * s, "#00000022", null, 0);
  if (o.img && G.img) { const sz = 112 * s, w = sz * (o.sx || 1), h = sz * (o.sy || 1); G.img(o.img, x - w / 2, gy - h + 6 * s - lift - (pose === "run" && f ? 4 * s : 0), w, h, d < 0); return; }
  const sleep = mood === "sleep";
  let cy = gy - 47 * s - lift, rx = 39 * s, ry = 47 * s;
  if (pose === "run" && f) cy -= 4 * s;
  if (sleep) { cy += 4 * s; ry = 44 * s; rx = 41 * s; }
  const X = dx => x + d * dx * s, Y = dy => cy + dy * s, acc = fm.acc, BODY = mood === "sick" ? mix(fm.body, "#B8E0C8", 0.35) : fm.body;

  // 翅膀、尾巴（在身體後面）
  if (acc === "angel") [-1, 1].forEach(sd => {
    const wx = dx => x + sd * dx * s;
    G.ell(wx(46), Y(-12), 15 * s, 10 * s, "#FFFFFF", INK.line, L * 0.8);
    G.ell(wx(52), Y(-2), 13 * s, 8 * s, "#FFFFFF", INK.line, L * 0.8);
    G.ell(wx(48), Y(7), 10 * s, 7 * s, "#FFFFFF", INK.line, L * 0.8);
  });
  if (acc === "devil") {
    [-1, 1].forEach(sd => {
      const wx = dx => x + sd * dx * s;
      G.shape([["M", wx(30), Y(-16)], ["L", wx(60), Y(-30)], ["Q", wx(58), Y(-18), wx(64), Y(-10)], ["Q", wx(54), Y(-12), wx(54), Y(-2)], ["Q", wx(46), Y(-6), wx(38), Y(2)]], "#B884DE", INK.line, L * 0.8);
    });
    G.line([["M", X(-30), Y(30)], ["Q", X(-58), Y(36), X(-54), Y(12)]], INK.line, L * 1.4);
    G.line([["M", X(-30), Y(30)], ["Q", X(-58), Y(36), X(-54), Y(12)]], "#B884DE", L * 0.7);
    G.shape([["M", X(-54), Y(0)], ["L", X(-47), Y(13)], ["L", X(-61), Y(13)]], "#FF7FAE", INK.line, L * 0.7);
  }
  // 腳
  if (!sleep) {
    const fy = gy - 3 * s - lift, foot = (fx, yy) => G.ell(fx, yy, 9 * s, 6 * s, BODY, INK.line, L);
    if (pose === "run") { if (f) { foot(X(-20), fy - 5 * s); foot(X(16), fy); } else { foot(X(-10), fy); foot(X(22), fy - 5 * s); } }
    else { foot(X(-14), fy); foot(X(14), fy); }
  }
  // 角（在身體前畫會比較清楚，但根部要藏，所以先畫）
  if (acc === "nubs" || acc === "devil") [-1, 1].forEach(sd => {
    const hx2 = dx => x + sd * dx * s, big = acc === "devil" ? 1.5 : 1;
    G.shape([["M", hx2(8), Y(-40)], ["Q", hx2(10), Y(-40 - 14 * big), hx2(5), Y(-42 - 16 * big)], ["Q", hx2(18), Y(-40 - 6 * big), hx2(22), Y(-34)]], acc === "devil" ? "#FF7FAE" : "#B79AE8", INK.line, L * 0.8);
  });
  // 蛋身
  G.shape(eggPath(x, cy, rx, ry), BODY, INK.line, L);
  // 花紋
  if (acc === "spots") { G.ell(X(-18), Y(-26), 6 * s, 4.5 * s, "#FFD3B8", null, 0); G.ell(X(22), Y(-16), 5 * s, 4 * s, "#FFD3B8", null, 0); G.ell(X(-24), Y(22), 4.5 * s, 3.5 * s, "#FFD3B8", null, 0); G.ell(X(20), Y(28), 6 * s, 4 * s, "#FFD3B8", null, 0); }
  if (acc === "crack") {
    G.line([["M", x - 33 * s, Y(-22)], ["L", x - 22 * s, Y(-15)], ["L", x - 12 * s, Y(-24)], ["L", x - 1 * s, Y(-15)], ["L", x + 10 * s, Y(-24)], ["L", x + 21 * s, Y(-15)], ["L", x + 33 * s, Y(-22)]], INK.line, 1.8 * s);
    G.line([["M", x, Y(-46)], ["Q", x + 7 * s, Y(-60), x + 2 * s, Y(-60)], ["Q", x - 4 * s, Y(-58), x - 1 * s, Y(-53)]], INK.line, L);
  }
  if (acc === "bow") { G.ell(X(-24), Y(26), 3 * s, 3 * s, "#FFFFFF", null, 0); G.ell(X(24), Y(30), 2.6 * s, 2.6 * s, "#FFFFFF", null, 0); heart(G, X(18), Y(-30), 4 * s, "#FFFFFF"); }
  if (acc === "nubs") G.line([["M", x - 38 * s, Y(24)], ["L", x - 26 * s, Y(18)], ["L", x - 14 * s, Y(26)], ["L", x - 2 * s, Y(18)], ["L", x + 10 * s, Y(26)], ["L", x + 22 * s, Y(18)], ["L", x + 37 * s, Y(24)]], "#9C80DB", 2.6 * s);
  if (acc === "devil") G.line([["M", x - 38 * s, Y(24)], ["L", x - 26 * s, Y(18)], ["L", x - 14 * s, Y(26)], ["L", x - 2 * s, Y(18)], ["L", x + 10 * s, Y(26)], ["L", x + 22 * s, Y(18)], ["L", x + 37 * s, Y(24)]], "#B884DE", 2.6 * s);
  if (acc === "bow") {
    const bx = X(-14), byy = Y(-42);
    G.shape([["M", bx, byy], ["L", bx - 12 * s, byy - 8 * s], ["Q", bx - 15 * s, byy, bx - 12 * s, byy + 8 * s]], "#FF7FAE", INK.line, L * 0.7);
    G.shape([["M", bx, byy], ["L", bx + 12 * s, byy - 8 * s], ["Q", bx + 15 * s, byy, bx + 12 * s, byy + 8 * s]], "#FF7FAE", INK.line, L * 0.7);
    G.ell(bx, byy, 4 * s, 4 * s, "#FFB3CF", INK.line, L * 0.7);
  }
  if (acc === "angel") G.ell(x, Y(-56), 16 * s, 5 * s, null, "#FFCF4D", 3.2 * s);

  // 臉
  const fx = dx => x + d * 6 * s + dx * s, ey = Y(-2);
  const naughty = acc === "nubs" || acc === "devil";
  [-13, 13].forEach(dx => {
    const ex = fx(dx);
    if (mood === "sleep" || mood === "sick") G.line([["M", ex - 5 * s, ey], ["Q", ex, ey + 4 * s, ex + 5 * s, ey]], INK.eye, 2.2 * s);
    else if (mood === "happy" && (pose === "wave" || pose === "eat" || lift || o.joy)) G.line([["M", ex - 5 * s, ey + 1 * s], ["Q", ex, ey - 5 * s, ex + 5 * s, ey + 1 * s]], INK.eye, 2.2 * s);
    else {
      G.ell(ex, ey, 4.8 * s, 5.6 * s, INK.eye, null, 0);
      G.ell(ex + 1.7 * s, ey - 2 * s, 1.9 * s, 1.9 * s, "#FFFFFF", null, 0);
      G.ell(ex - 1.5 * s, ey + 2.2 * s, 0.9 * s, 0.9 * s, "#FFFFFF", null, 0);
    }
  });
  if (mood === "angry") [-1, 1].forEach(sd => G.line([["M", fx(sd * 20), ey - 11 * s], ["L", fx(sd * 8), ey - 7 * s]], INK.eye, 2 * s));
  else if (naughty && mood !== "sleep") [-1, 1].forEach(sd => G.line([["M", fx(sd * 19), ey - 10 * s], ["L", fx(sd * 9), ey - 8 * s]], INK.eye, 1.6 * s));
  const bl = mood === "sick" ? "#A9C7E8" : INK.blush;
  G.ell(fx(-21), ey + 9 * s, 6 * s, 3.6 * s, bl, null, 0);
  G.ell(fx(21), ey + 9 * s, 6 * s, 3.6 * s, bl, null, 0);
  const my = ey + 10 * s;
  if (pose === "eat") G.ell(fx(0), my + 1 * s, 4 * s, 3.4 * s, INK.mouth, null, 0);
  else if (mood === "hungry") { G.ell(fx(0), my + 2 * s, 3.4 * s, 4 * s, INK.mouth, INK.eye, 1.2 * s); G.shape([["M", fx(3), my + 5 * s], ["Q", fx(5), my + 11 * s, fx(3), my + 12 * s], ["Q", fx(1), my + 11 * s, fx(3), my + 5 * s]], "#9AD8FF", null, 0); }
  else if (mood === "sick" || mood === "angry") G.line([["M", fx(-5), my + 3 * s], ["Q", fx(0), my - 2 * s, fx(5), my + 3 * s]], INK.eye, 1.8 * s);
  else if (mood === "sleep") G.ell(fx(0), my + 1 * s, 2.2 * s, 1.6 * s, INK.mouth, null, 0);
  else if (naughty) { G.line([["M", fx(-6), my], ["Q", fx(1), my + 5 * s, fx(6), my - 2 * s]], INK.eye, 1.8 * s); G.shape([["M", fx(2), my + 2 * s], ["L", fx(4), my + 6 * s], ["L", fx(5), my + 1 * s]], "#FFFFFF", INK.eye, 1 * s); }
  else G.line([["M", fx(-5), my], ["Q", fx(-2.5), my + 4 * s, fx(0), my], ["Q", fx(2.5), my + 4 * s, fx(5), my]], INK.eye, 1.8 * s);
  // 心情的小記號
  if (mood === "sick") { [-8, 0, 8].forEach(dx => G.line([["M", fx(dx), Y(-28)], ["L", fx(dx), Y(-20)]], "#7C9BE0", 1.8 * s)); G.shape(rrect(X(26), Y(-30), 14 * s, 9 * s, 3 * s), "#FFFFFF", INK.line, 1.2 * s); G.line([["M", X(33), Y(-28)], ["L", X(33), Y(-23)], ["M", X(30.5), Y(-25.5)], ["L", X(35.5), Y(-25.5)]], "#FF6B8A", 1.4 * s); }
  if (mood === "hungry" || mood === "sick") G.shape([["M", X(-30), Y(-22)], ["Q", X(-35), Y(-13), X(-30), Y(-11)], ["Q", X(-25), Y(-13), X(-30), Y(-22)]], "#8FD0FF", null, 0);
  if (mood === "angry") {
    G.ell(X(-22), Y(30), 5 * s, 3 * s, "#B9926A99", null, 0); G.ell(X(16), Y(36), 4 * s, 2.5 * s, "#B9926A99", null, 0);
    const ax = X(28), ay = Y(-36);
    [[0, -1], [1, 0], [0, 1], [-1, 0]].forEach(([a, b]) => G.line([["M", ax + a * 2 * s + b * 3 * s, ay + b * 2 * s - a * 3 * s], ["Q", ax + a * 5 * s, ay + b * 5 * s, ax + a * 2 * s - b * 3 * s, ay + b * 2 * s + a * 3 * s]], "#FF5C6C", 1.8 * s));
  }
  // 手
  if (pose === "wave") { G.ell(X(38), Y(f ? -12 : -6), 6 * s, 8 * s, BODY, INK.line, L); G.ell(X(-38), Y(12), 6 * s, 5 * s, BODY, INK.line, L); }
  if (pose === "eat") G.ell(X(30), Y(18), 6 * s, 5 * s, BODY, INK.line, L);
  if ((acc === "angel" || acc === "bow") && mood === "happy") {
    sparkle(G, X(46), Y(-42), 6 * s, "#FFD84D");
    sparkle(G, X(-50), Y(-30), 4.5 * s, "#FFB3CF");
    if (acc === "angel") sparkle(G, X(54), Y(16), 3.5 * s, "#B9E6FF");
  }
}

function drawFood(G, x, y, s) { G.shape([["M", x, y - 13 * s], ["Q", x + 16 * s, y + 9 * s, x, y + 9 * s], ["Q", x - 16 * s, y + 9 * s, x, y - 13 * s]], "#FFFFFF", INK.line, 2 * s); G.rect(x - 6 * s, y + 1 * s, 12 * s, 8 * s, "#2F4A3A"); }
function drawMedicine(G, x, y, s) { G.shape(rrect(x - 13 * s, y - 6 * s, 26 * s, 12 * s, 6 * s), "#FFFFFF", INK.line, 1.8 * s); G.shape([["M", x, y - 6 * s], ["L", x + 7 * s, y - 6 * s], ["Q", x + 13 * s, y - 6 * s, x + 13 * s, y], ["Q", x + 13 * s, y + 6 * s, x + 7 * s, y + 6 * s], ["L", x, y + 6 * s]], "#FF8FB1", INK.line, 1.8 * s); }

function drawPoop(G, x, gy, s, old) {
  const c = "#8A5A2E", l = "#5A3818", L = 1.8 * s;
  G.ell(x, gy - 5 * s, 13 * s, 6 * s, c, l, L);
  G.ell(x, gy - 11 * s, 9.5 * s, 5 * s, c, l, L);
  G.ell(x + 1 * s, gy - 16.5 * s, 6 * s, 4 * s, c, l, L);
  G.shape([["M", x - 2 * s, gy - 19 * s], ["Q", x + 3 * s, gy - 22 * s, x + 4 * s, gy - 26 * s], ["Q", x + 6 * s, gy - 20 * s, x + 4 * s, gy - 18 * s]], c, l, L);
  if (old) [-6, 2, 10].forEach((dx, i) => G.line([["M", x + dx * s, gy - 30 * s], ["Q", x + (dx - 4) * s, gy - 35 * s, x + dx * s, gy - 39 * s], ["Q", x + (dx + 4) * s, gy - 43 * s, x + dx * s, gy - 47 * s]], "#7E9A63", 1.6 * s));
}

function drawGrave(G, x, gy, s, name, line2) {
  G.shape(eggPath(x, gy - 34 * s, 28 * s, 36 * s), "#BCC1C9", "#6E747C", 2.4 * s);
  G.rect(x - 34 * s, gy - 4 * s, 68 * s, 6 * s, "#8E949C");
  G.text("R.I.P", x, gy - 48 * s, 11 * s, "#5B6068");
  G.text(name, x, gy - 33 * s, 9.5 * s, "#5B6068");
  if (line2) G.text(line2, x, gy - 20 * s, 7.5 * s, "#5B6068");
  [-40, 38].forEach(dx => { G.line([["M", x + dx * s, gy], ["L", x + dx * s, gy - 12 * s]], "#4E8A3E", 1.6 * s); G.ell(x + dx * s, gy - 14 * s, 4 * s, 4 * s, "#FF8FB1", null, 0); G.ell(x + dx * s, gy - 14 * s, 1.6 * s, 1.6 * s, "#FFE066", null, 0); });
  // 小幽靈
  const gx = x + 40 * s, gyy = gy - 62 * s;
  G.shape([["M", gx - 9 * s, gyy + 10 * s], ["L", gx - 9 * s, gyy], ["Q", gx - 9 * s, gyy - 11 * s, gx, gyy - 11 * s], ["Q", gx + 9 * s, gyy - 11 * s, gx + 9 * s, gyy], ["L", gx + 9 * s, gyy + 10 * s], ["L", gx + 4.5 * s, gyy + 6 * s], ["L", gx, gyy + 10 * s], ["L", gx - 4.5 * s, gyy + 6 * s]], "#FFFFFFE6", "#9AA0AA", 1.4 * s);
  G.ell(gx - 3 * s, gyy - 2 * s, 1.4 * s, 1.8 * s, "#3B3F46", null, 0);
  G.ell(gx + 3 * s, gyy - 2 * s, 1.4 * s, 1.8 * s, "#3B3F46", null, 0);
}

function drawBall(G, x, y, s) {
  G.ell(x, y, 9 * s, 9 * s, "#E8524A", "#7A2A22", 1.8 * s);
  G.line([["M", x - 8 * s, y - 2 * s], ["Q", x, y + 4 * s, x + 8 * s, y - 2 * s]], "#FFFFFF", 2 * s);
}
function drawBowl(G, x, gy, s) {
  G.shape([["M", x - 17 * s, gy - 14 * s], ["Q", x - 15 * s, gy, x, gy], ["Q", x + 15 * s, gy, x + 17 * s, gy - 14 * s]], "#E2574C", INK.line, 2 * s);
  G.ell(x, gy - 15 * s, 15 * s, 5 * s, "#FFFFFF", INK.line, 1.6 * s);
}

// 對話泡泡（x 是泡泡中心）
function drawBubble(G, x, y, text, size, W) {
  const n = [...text].reduce((a, c) => a + (c.charCodeAt(0) < 256 ? 0.55 : 1), 0);
  const w = n * size + size * 1.2, h = size * 1.9;
  let bx = clamp(x - w / 2, 4, W - w - 4);
  const tail = clamp(x, bx + 10, bx + w - 10);
  G.shape([["M", tail - 5, y + h - 1], ["L", tail, y + h + 6], ["L", tail + 5, y + h - 1]], "#FFFFFF", null, 0);
  G.shape(rrect(bx, y, w, h, h / 2), "#FFFFFF", "#00000033", 1);
  G.text(text, bx + w / 2, y + h / 2, size, "#2B2B2B");
}

// 三條狀態條：飽、樂、健
function drawBars(G, x, y, w, s, st, ink) {
  const rows = [["飽", st.hunger], ["樂", st.happy], ["健", st.health]];
  G.shape(rrect(x - 3 * s, y - 4 * s, w + 7 * s, 37 * s, 7 * s), "#FFFFFF66", null, 0);
  rows.forEach((r, i) => {
    const yy = y + i * 11 * s, v = clamp(r[1], 0, 100) / 100;
    G.text(r[0], x + 5 * s, yy + 4 * s, 8.5 * s, ink);
    const bx = x + 13 * s, bw = w - 13 * s;
    G.shape(rrect(bx, yy, bw, 7 * s, 3.5 * s), "#FFFFFF88", null, 0);
    if (v > 0.02) G.shape(rrect(bx, yy, Math.max(7 * s, bw * v), 7 * s, 3.5 * s), v > 0.5 ? "#4CC46A" : v > 0.25 ? "#F2A33A" : "#E5484D", null, 0);
  });
}
// ===== 共用畫法結束 =====

function moodOf(v, sleeping) {
  if (sleeping) return "sleep";
  if (v.sick) return "sick";
  if (v.hunger < 25) return "hungry";
  if (v.poop >= 2 || v.happy < 25 || v.health < 40) return "angry";
  return "happy";
}
// ===== 一天的動作時間表：每 5 分鐘一格，依時段挑動作（心情不好時改秀心情）=====
const ACTS = {
  stretch: { name: "伸懶腰", img: "happy", sx: 0.86, sy: 1.14, msgs: ["嗯～伸個懶腰", "睡飽飽！", "筋骨鬆一鬆"] },
  wave:    { name: "打招呼", img: "happy", lift: 8, prop: "heart", msgs: ["嗨～你好！", "有看到我嗎？", "揮揮手～"] },
  eat:     { name: "吃東西", img: "hungry", msgs: ["開飯囉～", "好香好香", "再一口！"] },
  play:    { name: "玩球",   img: "happy", lift: 14, ball: 1, msgs: ["接球！", "看我的！", "再丟一次～"] },
  walk:    { name: "散步",   img: "happy", lines: 1, msgs: ["出去走走～", "我去探路", "散步好舒服"] },
  nap:     { name: "打瞌睡", img: "sleep", msgs: ["瞇一下…", "呼…好睏", "（小睡中）"] },
  love:    { name: "撒嬌",   img: "happy", prop: "heart", hearts: 2, sx: 1.06, sy: 0.94, msgs: ["最喜歡你了", "摸摸我～", "陪我一下嘛"] },
};
const ACT_PLAN = [ // [開始小時, 這個時段會輪到的動作]
  [5, ["stretch", "wave", "eat", "walk"]],      // 早上起床
  [9, ["walk", "play", "wave", "love"]],
  [11, ["eat", "nap", "love", "wave"]],         // 中午吃飯、午睡
  [13, ["play", "walk", "nap", "love", "stretch"]],
  [17, ["walk", "wave", "eat"]],                // 傍晚散步、晚餐
  [19, ["love", "nap", "stretch", "wave"]],     // 晚上放鬆
];
const ACT_SLOT = 5 * 60000;
function actionOf(now, seed) {
  const d = new Date(now), h = d.getHours(), slot = Math.floor(now / ACT_SLOT);
  let list = ACT_PLAN[ACT_PLAN.length - 1][1];
  for (const [at, l] of ACT_PLAN) if (h >= at) list = l;
  if (h < 5) list = ACT_PLAN[ACT_PLAN.length - 1][1];
  // 每小時洗一次牌，相鄰兩格不會一樣
  const R = rng(Math.floor(now / 3600000) * 97 + (seed || 0)), order = list.slice();
  for (let i = order.length - 1; i > 0; i--) { const j = Math.floor(R() * (i + 1)); [order[i], order[j]] = [order[j], order[i]]; }
  const key = order[slot % order.length];
  return Object.assign({ key }, ACTS[key]);
}

function bubbleOf(v, sleeping, sc, R) {
  if (v.sick) return "不舒服…想吃藥";
  if (sleeping) return R() < 0.5 ? "Zzz…" : "呼嚕…";
  if (v.hunger < 25) return "肚子好餓…";
  if (v.health < 40) return "好累…";
  if (v.poop >= 2) return "好臭！快清掉";
  if (v.want) return "陪我玩嘛！";
  if (v.poop === 1) return "我大便了…";
  if (v.happy < 25) return "好無聊…";
  return sc.msgs[Math.floor(R() * sc.msgs.length)];
}


// ===== 養成規則（數字都在這裡，想調難度改這裡）=====
const RULE = {
  egg: 5 * 60e3,                         // 蛋 5 分鐘孵化
  kidAt: 24 * 36e5, adultAt: 72 * 36e5,  // 1 天變小時候、3 天變成年
  hungerPerH: { baby: 25, kid: 20, adult: 17 }, // 每小時掉多少飽足（睡覺時 1/4）
  happyPerH: 6,
  poopEveryH: { baby: [2, 3], kid: [2.5, 3.5], adult: [3, 4] },
  meal: 35, snack: 8, snackHappy: 15,
  goodMiss: 2, // 一個階段裡疏忽（餓到 0、便便放超過 3 小時、生病拖超過 2 小時）幾次以內算照顧得好
};
const PAGE = "https://as12372000-debug.github.io/tw-daily/pet/";
const H1 = 36e5, DAY = 864e5;
const fm = FileManager.local();
const FILE = fm.joinPath(fm.documentsDirectory(), "tuantuan-save.json");

function fresh(old) {
  const now = Date.now();
  return {
    v: 1, gen: old ? (old.gen || 1) + 1 : 1, name: (old && old.name) || "糰糰",
    born: now, hatch: 0, stage: "egg", form: null,
    hunger: 70, happy: 70, health: 100, poop: 0, poopSince: 0, poopAt: 0, rollAt: 0,
    sick: false, sickSince: 0, want: 0, snacks: 0, plays: 0, miss: 0, flags: {},
    dead: false, diedAt: 0, cause: "", last: now, lastPlayT: 0, lastAlert: 0, log: [],
    dex: (old && old.dex) || {}, best: (old && old.best) || 0, raised: (old && old.raised) || 0,
    cfg: (old && old.cfg) || { s: 0, e: 7, notify: true }, x: 0.5, dir: 1,
  };
}
function load() {
  try { if (fm.fileExists(FILE)) return JSON.parse(fm.readString(FILE)); } catch (e) {}
  return fresh(null);
}
function save(st) { fm.writeString(FILE, JSON.stringify(st)); }

function hourOf(t) { const d = new Date(t); return d.getHours() + d.getMinutes() / 60; }
function isSleep(t, cfg) {
  const h = hourOf(t), s = cfg.s, e = cfg.e;
  if (s === e) return false;
  return s < e ? (h >= s && h < e) : (h >= s || h < e);
}
function nextWake(t, cfg) {
  const d = new Date(t); d.setHours(cfg.e, 5, 0, 0);
  if (d.getTime() <= t) d.setTime(d.getTime() + DAY);
  return d.getTime();
}
function rndRange(r) { return (r[0] + Math.random() * (r[1] - r[0])) * H1; }
function ev(st, t, k) { st.log.push({ t, k }); if (st.log.length > 12) st.log.shift(); }
function age(st, t) { return st.hatch ? (st.dead ? st.diedAt : t) - st.hatch : 0; }
function fmtAge(ms) { const d = Math.floor(ms / DAY), h = Math.floor(ms % DAY / H1); return d ? d + "天" + h + "小時" : h + "小時" + Math.floor(ms % H1 / 6e4) + "分"; }
function formKey(st) { return st.stage === "egg" ? "egg" : st.stage === "baby" ? "baby" : st.form; }
function stageName(st) { return st.stage === "egg" ? "蛋" : FORMS[formKey(st)].name; }

// det = true：預測用，不擲骰子
function step(st, t, h, det) {
  if (st.dead) return;
  if (st.stage === "egg") {
    if (t >= st.born + RULE.egg) {
      st.stage = "baby"; st.hatch = st.born + RULE.egg;
      st.hunger = 90; st.happy = 80;
      st.poopAt = st.hatch + 2 * H1; st.rollAt = st.hatch + H1;
      if (!det) ev(st, t, "hatch");
    }
    return;
  }
  const asleep = isSleep(t, st.cfg);
  if (asleep) {
    // 睡覺：慢慢餓但不會低於 15，便便、生病、想玩的計時都暫停
    const ms = h * H1;
    if (st.hunger > 15) st.hunger = Math.max(15, st.hunger - RULE.hungerPerH[st.stage] * h * 0.25);
    if (st.poopSince) st.poopSince += ms;
    if (st.sickSince) st.sickSince += ms;
    if (st.want) st.want += ms;
    if (st.poopAt < t + ms) st.poopAt += ms;
    if (st.rollAt < t + ms) st.rollAt += ms;
  } else st.hunger = clamp(st.hunger - RULE.hungerPerH[st.stage] * h, 0, 100);
  if (!asleep) st.happy = clamp(st.happy - RULE.happyPerH * h, 0, 100);
  if (!asleep && t >= st.poopAt) {
    if (st.poop < 4) { st.poop++; if (!st.poopSince) st.poopSince = t; if (!det) ev(st, t, "poop"); }
    st.poopAt = t + (det ? 3 * H1 : rndRange(RULE.poopEveryH[st.stage]));
  }
  if (!asleep && t >= st.rollAt) {
    st.rollAt = t + H1;
    if (!det) {
      const dirty = st.poop && t - st.poopSince > 2 * H1;
      const p = 0.03 + (dirty ? 0.2 : 0) + (st.happy < 20 ? 0.1 : 0) + (st.snacks >= 3 ? 0.15 : 0) + (st.hunger < 15 ? 0.08 : 0);
      if (!st.sick && Math.random() < p) { st.sick = true; st.sickSince = t; ev(st, t, "sick"); }
      if (!st.want && !st.sick && Math.random() < 0.15) { st.want = t + H1; ev(st, t, "want"); }
    }
    st.snacks = Math.max(0, st.snacks - 1);
  }
  if (st.want && t > st.want) { st.want = 0; st.happy = clamp(st.happy - 15, 0, 100); }
  if (!asleep) {
    let dh = 0;
    if (st.hunger <= 0) dh -= 15;
    if (st.sick) dh -= 8;
    if (st.poop >= 3) dh -= 6; else if (st.poop && t - st.poopSince > 3 * H1) dh -= 3;
    if (st.happy <= 0) dh -= 3;
    if (dh === 0 && st.hunger > 30) dh = 5;
    st.health = clamp(st.health + dh * h, 0, 100);
  }
  if (st.stage !== "adult" && !asleep) {
    if (st.hunger <= 0 && !st.flags.h) { st.flags.h = 1; st.miss++; }
    if (st.poop && t - st.poopSince > 3 * H1 && !st.flags.p) { st.flags.p = 1; st.miss++; }
    if (st.sick && t - st.sickSince > 2 * H1 && !st.flags.s) { st.flags.s = 1; st.miss++; }
  }
  if (st.health <= 0) {
    st.dead = true; st.diedAt = t;
    st.cause = st.hunger <= 0 ? "餓壞了" : st.sick ? "病得太重" : "環境太髒";
    st.best = Math.max(st.best, t - st.hatch);
    if (!det) ev(st, t, "dead");
    return;
  }
  const a = t - st.hatch;
  // 長大：這個階段疏忽次數 ≤ RULE.goodMiss 就往好的方向長
  if (st.stage === "baby" && a >= RULE.kidAt) {
    st.stage = "kid"; st.form = st.miss <= RULE.goodMiss ? "good" : "bad"; st.miss = 0; st.flags = {};
    if (!det) { st.dex[st.form] = (st.dex[st.form] || 0) + 1; ev(st, t, "kid"); }
  }
  if (st.stage === "kid" && a >= RULE.adultAt) {
    st.stage = "adult"; st.form = st.miss <= RULE.goodMiss ? "angel" : "devil"; st.miss = 0; st.flags = {};
    if (!det) { st.dex[st.form] = (st.dex[st.form] || 0) + 1; st.raised++; ev(st, t, "adult"); }
  }
}
function sim(st, now, det) {
  let t = Math.max(st.last, now - 14 * DAY);
  while (t < now && !st.dead) { const dt = Math.min(5 * 6e4, now - t); t += dt; step(st, t, dt / H1, det); }
  st.last = now;
  if (!st.dead && st.hatch) st.best = Math.max(st.best, now - st.hatch);
}

// ===== 提醒通知 =====
const NIDS = ["tt-hatch", "tt-hungry", "tt-poop", "tt-dirty", "tt-danger", "tt-now"];
function runURL() { return "scriptable:///run/" + encodeURIComponent(Script.name()); }
function notifyAt(st, id, T, title, body) {
  const now = Date.now();
  if (isSleep(T, st.cfg)) T = nextWake(T, st.cfg);
  if (T < now + 60e3) return;
  const n = new Notification();
  n.identifier = id; n.threadIdentifier = "tuantuan";
  n.title = title; n.body = body; n.openURL = runURL();
  n.setTriggerDate(new Date(T)); n.schedule();
}
async function plan(st, now, fresh) {
  try { await Notification.removePending(NIDS); } catch (e) {}
  if (!st.cfg.notify || st.dead) return;
  const nm = st.name;
  if (st.stage === "egg") { notifyAt(st, "tt-hatch", st.born + RULE.egg, nm + "的蛋在動了！", "快來看牠出生"); return; }
  // 現在發生的事（生病、想玩），45 分鐘內只提醒一次
  const hot = fresh.filter(e => e.k === "sick" || e.k === "want");
  if (hot.length && now - st.lastAlert > 45 * 6e4 && !isSleep(now, st.cfg)) {
    const k = hot[hot.length - 1].k;
    const n = new Notification();
    n.identifier = "tt-now"; n.threadIdentifier = "tuantuan"; n.openURL = runURL();
    n.title = k === "sick" ? nm + "生病了 🤒" : nm + "想找你玩 🎾";
    n.body = k === "sick" ? "要吃藥，拖太久會很危險" : "一小時內陪牠玩，牠會很開心";
    n.schedule(); st.lastAlert = now;
  }
  // 預測：如果都不理牠，什麼時候會出事
  const c = JSON.parse(JSON.stringify(st)); let t = now, tH = 0, tP = 0, tD = 0;
  const p0 = c.poop;
  while (t < now + DAY && !c.dead) {
    t += 10 * 6e4; step(c, t, 1 / 6, true);
    if (!tH && c.hunger <= 20 && !isSleep(t, c.cfg)) tH = t;
    if (!tP && c.poop > p0) tP = t;
    if (!tD && c.health <= 35) tD = t;
  }
  if (tH && st.hunger > 20) notifyAt(st, "tt-hungry", tH, nm + "肚子餓了 🍚", "再不吃，牠會開始掉健康");
  if (tP) notifyAt(st, "tt-poop", tP, nm + "大便了 💩", "放太久會生病");
  if (st.poop && st.poopSince) notifyAt(st, "tt-dirty", st.poopSince + 2 * H1, "便便放兩小時了 💩", nm + "很容易生病，快清一下");
  if (tD) notifyAt(st, "tt-danger", tD, nm + "快撐不住了！", "健康剩不到三成，現在救還來得及");
}

// ===== 自己的圖：網站 pet/img/「形態-心情.png」（egg/baby/good/bad/angel/devil × happy/hungry/sick/sleep/angry），道具 poop/grave/food/medicine/heart.png =====
const IMG = {};
async function getImg(key) {
  const f = fm.joinPath(fm.cacheDirectory(), "tuantuan-" + key + ".png"), m = f + ".chk";
  const ok = fm.fileExists(m) && Date.now() - parseInt(fm.readString(m), 10) < 6 * H1;
  if (!ok) {
    try {
      const r = new Request(PAGE + "img/" + key + ".png"); r.timeoutInterval = 8;
      const d = await r.load();
      if (r.response && r.response.statusCode === 200 && d) fm.write(f, d);
      else if (fm.fileExists(f)) fm.remove(f);
      fm.writeString(m, String(Date.now()));
    } catch (e) {}
  }
  try { return fm.fileExists(f) ? fm.readImage(f) : null; } catch (e) { return null; }
}

// ===== 畫小工具 =====
function makeG(dc) {
  const col = h => { h = h.replace("#", ""); return h.length === 8 ? new Color("#" + h.slice(0, 6), parseInt(h.slice(6), 16) / 255) : new Color("#" + h); };
  const build = cmds => { const p = new Path(); for (const c of cmds) { if (c[0] === "M") p.move(new Point(c[1], c[2])); else if (c[0] === "L") p.addLine(new Point(c[1], c[2])); else p.addQuadCurve(new Point(c[3], c[4]), new Point(c[1], c[2])); } return p; };
  return {
    ell(x, y, rx, ry, fill, line, lw) {
      const r = new Rect(x - rx, y - ry, rx * 2, ry * 2);
      if (fill) { dc.setFillColor(col(fill)); dc.fillEllipse(r); }
      if (line) { dc.setStrokeColor(col(line)); dc.setLineWidth(lw); dc.strokeEllipse(r); }
    },
    shape(cmds, fill, line, lw) {
      if (fill) { const p = build(cmds); p.closeSubpath(); dc.addPath(p); dc.setFillColor(col(fill)); dc.fillPath(); }
      if (line) { const p = build(cmds); p.closeSubpath(); dc.addPath(p); dc.setStrokeColor(col(line)); dc.setLineWidth(lw); dc.strokePath(); }
    },
    line(cmds, c, lw) { dc.addPath(build(cmds)); dc.setStrokeColor(col(c)); dc.setLineWidth(lw); dc.strokePath(); },
    img(im, x, y, w, h) { dc.drawImageInRect(im, new Rect(x, y, w, h)); },
    rect(x, y, w, h, fill) { dc.setFillColor(col(fill)); dc.fillRect(new Rect(x, y, w, h)); },
    sky(a, b, W, H) { const n = 28; for (let i = 0; i < n; i++) { dc.setFillColor(col(mix(a, b, i / (n - 1)))); dc.fillRect(new Rect(0, Math.floor(H * i / n), W, Math.ceil(H / n) + 1)); } },
    text(s, x, y, size, c, left) {
      dc.setFont(Font.boldSystemFont(size)); dc.setTextColor(col(c));
      if (left) { dc.setTextAlignedLeft(); dc.drawTextInRect(s, new Rect(x, y - size * 0.62, 400, size * 1.4)); }
      else { dc.setTextAlignedCenter(); dc.drawTextInRect(s, new Rect(x - 200, y - size * 0.62, 400, size * 1.4)); }
    },
  };
}

function viewOf(st) {
  return { hunger: st.hunger, happy: st.happy, health: st.health, poop: st.poop, sick: st.sick, want: !!st.want };
}

function scene(st, now, fam) {
  const SZ = { small: [158, 158], medium: [338, 158], large: [338, 354], extraLarge: [715, 338] }[fam] || [338, 158];
  const [W, H] = SZ, big = fam === "large";
  const s = big ? 1.25 : 0.76;
  const gy = H - (big ? 62 : 32);
  const dc = new DrawContext(); dc.size = new Size(W, H); dc.opaque = true; dc.respectScreenScale = true;
  const G = makeG(dc);
  const asleep = st.stage !== "egg" && !st.dead && isSleep(now, st.cfg);
  const sc = st.dead ? SCENES.night : sceneOf(new Date(now).getHours(), asleep);
  const slot = Math.floor(now / ACT_SLOT), R = rng(slot * 31 + st.gen);
  drawBackdrop(G, W, H, gy, sc, s, 0);
  G.text(st.name + "・" + stageName(st), 10, 13, big ? 14 : 11, sc.ink, true);
  if (st.dead) {
    if (IMG.grave) { const z = 90 * s; G.img(IMG.grave, W / 2 - z / 2, gy + 8 * s - z, z, z); G.text(st.name + "・活了" + fmtAge(st.diedAt - st.hatch), W / 2, gy - 88 * s, 10 * s * 1.2, "#EEF0FF"); }
    else drawGrave(G, W / 2, gy + 4 * s, s * 1.05, st.name, "活了" + fmtAge(st.diedAt - st.hatch));
    G.text("（" + st.cause + "）", W / 2, gy + (big ? 26 : 14) * s, (big ? 10 : 9) * s * 1.2, "#EEF0FF");
    return dc.getImage();
  }
  if (st.stage === "egg") {
    const prog = clamp((now - st.born) / RULE.egg, 0, 1);
    drawPet(G, W / 2 + (slot % 2 ? 3 : -3) * s, gy + 3 * s, s, { form: "egg", mood: "happy", img: IMG.cur });
    drawBubble(G, W / 2, gy - 82 * s - (big ? 12 : 22), prog > 0.6 ? "喀…喀喀…" : "我快出來了！", (big ? 12 : 9.5), W);
    return dc.getImage();
  }
  const v = viewOf(st);
  drawBars(G, W - (big ? 120 : 78), 7, big ? 110 : 70, big ? 1.25 : 0.82, v, sc.ink);
  // 便便放在兩邊
  const spots = [0.1, 0.9, 0.24, 0.76];
  for (let i = 0; i < st.poop; i++) {
    if (IMG.poop) { const z = 34 * s; G.img(IMG.poop, W * spots[i] - z / 2, gy + 6 * s - z, z, z); }
    else drawPoop(G, W * spots[i], gy + 3 * s, s * 0.9, now - st.poopSince > 2 * H1);
  }
  // 每次更新換位置，面向移動方向
  const nx = 0.32 + R() * 0.36;
  if (Math.abs(nx - st.x) > 0.04) st.dir = nx > st.x ? 1 : -1;
  st.x = nx;
  const x = W * nx, mood = moodOf(v, asleep);
  const a = petAct(st, now, v, asleep), act = a.act;
  if (act && act.ball) drawBall(G, x + st.dir * 66 * s, gy - 9 * s - (slot % 2 ? 22 * s : 6 * s), s);
  if (act && act.lines) [-10, 2, 14].forEach(dy => G.line([["M", x - st.dir * 62 * s, gy - 40 * s + dy * s], ["L", x - st.dir * 78 * s, gy - 40 * s + dy * s]], "#FFFFFFCC", 2 * s));
  if (act && act.key === "eat" && IMG.food) { const z = 34 * s; G.img(IMG.food, x + st.dir * 48 * s - z / 2, gy + 6 * s - z, z, z); }
  drawPet(G, x, gy + 3 * s, s, { form: formKey(st), pose: act && act.lines ? "run" : "idle", dir: st.dir, f: slot % 2, mood: a.mood, img: IMG.cur, lift: act && act.lift ? act.lift * s : 0, sx: act && act.sx, sy: act && act.sy });
  if (act && act.prop === "heart") {
    const n = act.hearts || 1;
    for (let i = 0; i < n; i++) { const z = (18 - i * 4) * s, hx2 = x + (i ? -1 : 1) * 46 * s, hy = gy - (70 + i * 18) * s; if (IMG.heart) G.img(IMG.heart, hx2 - z / 2, hy - z / 2, z, z); else heart(G, hx2, hy, z / 2.4, "#FF7FAE"); }
  }
  if (asleep || (act && act.key === "nap")) { G.text("Z", x + 30 * s, gy - 70 * s, 13 * s, "#FFFFFF"); G.text("z", x + 42 * s, gy - 84 * s, 10 * s, "#FFFFFF"); }
  const k = { baby: 0.76, kid: 0.9, adult: 1 }[st.stage] || 1;
  drawBubble(G, x, gy - 100 * k * s - (big ? 12 : 22) - (act && act.lift ? act.lift * s : 0), a.bubble || bubbleOf(v, asleep, sc, R), big ? 12 : 9.5, W);
  return dc.getImage();
}

function buildWidget(st, now) {
  const fam = config.widgetFamily || "medium";
  const w = new ListWidget();
  w.refreshAfterDate = new Date((Math.floor(now / ACT_SLOT) + 1) * ACT_SLOT + 5000); // 要求下一格就換；iPhone 實際大約 15–60 分鐘才換一次
  if (fam.startsWith("accessory")) {
    const t = w.addText(st.dead ? "🪦 " + st.name : st.stage === "egg" ? "🥚 快孵了" : "🍚" + Math.round(st.hunger) + " ❤️" + Math.round(st.health) + (st.poop ? " 💩" + st.poop : "") + (st.sick ? " 🤒" : ""));
    t.font = Font.boldSystemFont(13);
    if (!st.dead && st.hatch) { const d = w.addDate(new Date(st.hatch)); d.applyTimerStyle(); d.font = Font.systemFont(12); }
    return w;
  }
  w.backgroundImage = scene(st, now, fam);
  w.setPadding(0, 10, 7, 10);
  w.addSpacer();
  const row = w.addStack(); row.centerAlignContent();
  const sh = t => { t.textColor = Color.white(); t.shadowColor = new Color("#000000", 0.45); t.shadowRadius = 2; t.shadowOffset = new Point(0, 1); t.font = Font.boldSystemFont(fam === "large" ? 14 : 11); t.lineLimit = 1; };
  let lab, from;
  if (st.dead) { lab = "點我孵一顆新的蛋"; }
  else if (st.stage === "egg") { lab = "孵化倒數 "; from = new Date(st.born + RULE.egg); }
  else { const a = age(st, now), d = Math.floor(a / DAY); lab = "第" + (d + 1) + "天 "; from = new Date(st.hatch + d * DAY); }
  sh(row.addText(lab));
  if (from) { const dt = row.addDate(from); dt.applyTimerStyle(); sh(dt); }
  row.addSpacer();
  return w;
}

// ===== 點小工具後的選單 =====
function bar(v) { const n = Math.round(clamp(v, 0, 100) / 20); return "■".repeat(n) + "□".repeat(5 - n) + " " + Math.round(v); }
function status(st, now) {
  if (st.dead) return st.name + "（" + stageName(st) + "）" + st.cause + "，活了" + fmtAge(st.diedAt - st.hatch) + "。\n最高紀錄：" + fmtAge(st.best);
  if (st.stage === "egg") return "還有 " + Math.max(0, Math.ceil((st.born + RULE.egg - now) / 6e4)) + " 分鐘孵化";
  const lines = ["飽 " + bar(st.hunger), "樂 " + bar(st.happy), "健 " + bar(st.health)];
  const tags = [];
  if (isSleep(now, st.cfg)) tags.push("😴 睡覺中");
  if (st.poop) tags.push("💩 ×" + st.poop);
  if (st.sick) tags.push("🤒 生病");
  if (st.want) tags.push("🎾 想玩");
  if (tags.length) lines.push(tags.join("  "));
  lines.push("活了 " + fmtAge(age(st, now)) + "・最高 " + fmtAge(st.best));
  return lines.join("\n");
}
async function ask(title, msg, opts) {
  const a = new Alert(); a.title = title; a.message = msg || "";
  opts.forEach(o => a.addAction(o)); a.addCancelAction("返回");
  return await a.presentSheet();
}
async function say(title, msg) { const a = new Alert(); a.title = title; a.message = msg || ""; a.addAction("好"); await a.present(); }

function pageURL(st, mode) {
  const d = { n: st.name, st: st.stage, fm: st.form, hu: Math.round(st.hunger), ha: Math.round(st.happy), he: Math.round(st.health), po: st.poop, sk: st.sick ? 1 : 0, wp: st.want ? 1 : 0, dd: st.dead ? 1 : 0, sn: Script.name(), cs: st.cfg.s, ce: st.cfg.e };
  return PAGE + "?m=" + mode + "&d=" + encodeURIComponent(JSON.stringify(d));
}

async function dexScreen(st) {
  const lines = DEX.map(k => (st.dex[k] ? "✅ " + FORMS[k].name + " ×" + st.dex[k] : "❔ ？？？") + "\n　" + FORMS[k].how);
  await say("圖鑑（養大 " + (st.raised || 0) + " 隻）", lines.join("\n") + "\n\n最高紀錄：活了 " + fmtAge(st.best) + "\n現在是第 " + st.gen + " 代");
}
async function settings(st) {
  const i = await ask("設定", "睡覺時間：" + st.cfg.s + ":00 到 " + st.cfg.e + ":00（牠睡覺時不太會餓、不會大便、不會死，也不會吵你）\n通知：" + (st.cfg.notify ? "開" : "關"),
    ["睡覺 23:00–7:00", "睡覺 0:00–7:00", "睡覺 1:00–8:00", st.cfg.notify ? "關掉通知" : "打開通知", "放生，重新開始（會清掉這隻）"]);
  if (i === 0) st.cfg.s = 23, st.cfg.e = 7;
  if (i === 1) st.cfg.s = 0, st.cfg.e = 7;
  if (i === 2) st.cfg.s = 1, st.cfg.e = 8;
  if (i === 3) st.cfg.notify = !st.cfg.notify;
  if (i === 4) {
    const a = new Alert(); a.title = "確定放生？"; a.message = "這隻會不見，圖鑑和最高紀錄會留著。"; a.addDestructiveAction("放生"); a.addCancelAction("算了");
    if (await a.present() === 0) return fresh(st);
  }
  return st;
}

async function menu(st) {
  let note = "";
  while (true) {
    const now = Date.now();
    sim(st, now, false); save(st);
    const title = st.name + "・" + stageName(st) + (st.dead ? "" : st.stage === "egg" ? "" : "・第" + (Math.floor(age(st, now) / DAY) + 1) + "天");
    const msg = (note ? note + "\n\n" : "") + status(st, now);
    note = "";
    let acts;
    if (st.dead) acts = [["🥚 孵一顆新的蛋", "new"], ["📖 圖鑑", "dex"], ["🖼 預覽小工具", "pre"]];
    else if (st.stage === "egg") acts = [["🥚 摸摸蛋", "pat"], ["📖 圖鑑", "dex"], ["⚙️ 設定", "set"], ["🖼 預覽小工具", "pre"]];
    else {
      acts = [["🍚 吃飯", "meal"], ["🍬 點心", "snack"]];
      if (st.poop) acts.push(["🧹 清便便", "clean"]);
      acts.push(["💊 吃藥", "med"], ["🎾 陪牠玩（小遊戲）", "game"], ["👀 看牠跑", "watch"], ["✏️ 改名字", "name"], ["📖 圖鑑", "dex"], ["⚙️ 設定", "set"], ["🖼 預覽小工具", "pre"]);
    }
    const i = await ask(title, msg, acts.map(a => a[0]));
    if (i < 0) break;
    const k = acts[i][1], asleep = isSleep(now, st.cfg);
    if (k === "meal") {
      if (st.hunger >= 92) { st.happy = clamp(st.happy - 5, 0, 100); note = "吃不下了啦！（樂 −5）"; }
      else { st.hunger = clamp(st.hunger + RULE.meal, 0, 100); note = "好好吃！（飽 +" + RULE.meal + "）"; if (asleep) { st.happy = clamp(st.happy - 5, 0, 100); note += "\n被你叫醒吃飯，有點不爽（樂 −5）"; } }
      if (st.hunger > 30) st.flags.h = 0;
    }
    if (k === "snack") {
      st.hunger = clamp(st.hunger + RULE.snack, 0, 100); st.happy = clamp(st.happy + RULE.snackHappy, 0, 100); st.snacks++;
      note = "開心！（樂 +" + RULE.snackHappy + "）" + (st.snacks >= 3 ? "\n點心吃太多容易生病喔" : "");
    }
    if (k === "clean") { st.poop = 0; st.poopSince = 0; st.flags.p = 0; st.happy = clamp(st.happy + 5, 0, 100); note = "乾淨了！（樂 +5）"; }
    if (k === "med") {
      if (st.sick) { st.sick = false; st.sickSince = 0; st.flags.s = 0; st.happy = clamp(st.happy - 8, 0, 100); note = "好苦…但舒服多了（病好了，樂 −8）"; }
      else { st.happy = clamp(st.happy - 10, 0, 100); note = "我又沒生病！（樂 −10）"; }
    }
    if (k === "game" || k === "watch") { save(st); Safari.open(pageURL(st, k)); return st; }
    if (k === "name") {
      const a = new Alert(); a.title = "幫牠取名字"; a.addTextField("名字", st.name); a.addAction("好"); a.addCancelAction("算了");
      if (await a.present() === 0) { const n = a.textFieldValue(0).trim().slice(0, 8); if (n) st.name = n; }
    }
    if (k === "dex") await dexScreen(st);
    if (k === "set") st = await settings(st);
    if (k === "new") { st = fresh(st); note = "新的蛋來了！5 分鐘後孵化。"; }
    if (k === "pat") note = "蛋暖暖的，好像在動。";
    if (k === "pre") { await loadImgs(st, Date.now()); const w = buildWidget(st, Date.now()); await w.presentMedium(); }
    save(st);
  }
  return st;
}

// 從小遊戲回來
function claimPlay(st, q, now) {
  const score = parseInt(q.play, 10), t = parseInt(q.t, 10);
  if (!(score >= 0) || !(t > st.lastPlayT) || Math.abs(now - t) > 30 * 6e4 || st.dead || st.stage === "egg") return "";
  st.lastPlayT = t; st.plays++;
  const gain = clamp(Math.round(score * 1.5), 5, 40);
  st.happy = clamp(st.happy + gain, 0, 100);
  st.hunger = clamp(st.hunger - 5, 0, 100);
  let msg = "玩得好開心！（樂 +" + gain + "，飽 −5）";
  if (st.want) { st.want = 0; st.happy = clamp(st.happy + 10, 0, 100); msg += "\n剛好牠正想玩，再加 10！"; }
  return msg;
}

// ===== 主程式 =====
let st = load();
const now = Date.now();
const before = st.log.length ? st.log[st.log.length - 1].t : 0;
sim(st, now, false);
const freshEv = st.log.filter(e => e.t > before);
// 這一格要做什麼：心情不好就秀心情；想玩就打招呼；開心又醒著就照時間表換動作
function petAct(st, now, v, asleep) {
  const mood = moodOf(v, asleep);
  if (asleep || mood !== "happy") return { mood, act: null, bubble: null };
  if (v.want) return { mood: "happy", act: ACTS.wave, bubble: "陪我玩嘛！" };
  const act = actionOf(now, st.gen);
  const R = rng(Math.floor(now / ACT_SLOT) * 13 + st.gen);
  const bubble = v.poop === 1 ? "我大便了…" : v.happy < 25 ? "好無聊…" : act.msgs[Math.floor(R() * act.msgs.length)];
  return { mood: act.img, act, bubble };
}
async function loadImgs(st, now) {
  const asleep = st.stage !== "egg" && isSleep(now, st.cfg);
  const a = st.stage === "egg" || st.dead ? null : petAct(st, now, viewOf(st), asleep);
  IMG.cur = st.dead ? null : await getImg(spriteKey(formKey(st), st.stage === "egg" ? "happy" : a.mood));
  IMG.food = a && a.act && a.act.key === "eat" ? await getImg("food") : null;
  IMG.heart = a && a.act && a.act.prop === "heart" ? await getImg("heart") : null;
  IMG.poop = st.poop ? await getImg("poop") : null;
  IMG.grave = st.dead ? await getImg("grave") : null;
}
if (config.runsInWidget) {
  await loadImgs(st, now);
  const w = buildWidget(st, now);
  save(st);
  await plan(st, now, freshEv);
  save(st);
  Script.setWidget(w);
} else {
  const q = args.queryParameters || {};
  if (q.play) { const m = claimPlay(st, q, now); save(st); if (m) await say(st.name, m); }
  st = await menu(st);
  sim(st, Date.now(), false);
  save(st);
  await plan(st, Date.now(), []);
  save(st);
}
Script.complete();
