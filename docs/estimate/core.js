/* 招標文件一鍵估價：讀檔、找欄位、算成本。瀏覽器和 node 共用，不呼叫任何 AI。 */
(function (root) {
'use strict';

/* ---------- 文字整理 ---------- */
const CN = { '零': 0, '〇': 0, '一': 1, '二': 2, '兩': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9 };
function cnNum(s) {
  s = String(s || '').trim();
  if (/^\d+(\.\d+)?$/.test(s)) return parseFloat(s);
  if (!s || !/^[零〇一二兩两三四五六七八九十百]+$/.test(s)) return NaN;
  let total = 0, cur = 0;
  for (const ch of s) {
    if (ch === '百') { total += (cur || 1) * 100; cur = 0; }
    else if (ch === '十') { total += (cur || 1) * 10; cur = 0; }
    else cur = CN[ch];
  }
  return total + cur;
}
function norm(t) {
  return String(t || '')
    .replace(/[\uFF10-\uFF19]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xFEE0))
    .replace(/[\uFF21-\uFF3A\uFF41-\uFF5A]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xFEE0))
    .replace(/，/g, '，').replace(/：/g, '：').replace(/／/g, '/').replace(/．/g, '.').replace(/％/g, '%')
    .replace(/\u3000/g, ' ').replace(/\r\n?/g, '\n').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n');
}
const num = v => { const n = parseFloat(String(v ?? '').replace(/[,\s]/g, '')); return isFinite(n) ? n : NaN; };
const clip = (s, n) => { s = String(s || '').replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n - 1) + '…' : s; };

/* ---------- 讀檔：回傳 [{name, kind, text, rows, note}] ---------- */
function decodeText(u8) {
  try { return new TextDecoder('utf-8', { fatal: true }).decode(u8); } catch (e) {}
  try { return new TextDecoder('big5').decode(u8); } catch (e) {}
  return new TextDecoder('utf-8').decode(u8);
}
function xmlUnesc(s) { return s.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&#(\d+);/g, (m, d) => String.fromCharCode(+d)).replace(/&amp;/g, '&'); }
/* docx 的 document.xml：段落成行，表格每列一行、格子用 tab 分開 */
function docxXmlToText(xml) {
  const rows = [];
  const out = [];
  const body = xml.replace(/<w:tab\/>/g, '\t').replace(/<w:br\/>/g, '\n');
  const parts = body.split(/(<w:tbl>|<\/w:tbl>)/);
  let inTbl = 0;
  for (const p of parts) {
    if (p === '<w:tbl>') { inTbl++; continue; }
    if (p === '</w:tbl>') { inTbl--; continue; }
    if (inTbl > 0) {
      for (const tr of p.split(/<\/w:tr>/)) {
        const cells = tr.split(/<\/w:tc>/).slice(0, -1).map(tc => tc.split(/<\/w:p>/).map(pp => xmlUnesc((pp.match(/<w:t[^>]*>[^<]*<\/w:t>/g) || []).map(x => x.replace(/<[^>]+>/g, '')).join(''))).filter(Boolean).join(' ').trim());
        if (cells.some(Boolean)) { rows.push(cells); out.push(cells.join('\t')); }
      }
    } else {
      for (const pp of p.split(/<\/w:p>/)) {
        const t = xmlUnesc((pp.match(/<w:t[^>]*>[^<]*<\/w:t>|\t|\n/g) || []).map(x => x.replace(/<[^>]+>/g, '')).join(''));
        if (t.trim()) out.push(t);
      }
    }
  }
  return { text: out.join('\n'), rows };
}
/* odt 的 content.xml */
function odtXmlToText(xml) {
  const rows = [];
  const out = [];
  const body = xml.replace(/<text:tab\/>/g, '\t').replace(/<text:line-break\/>/g, '\n').replace(/<text:s(?: text:c="(\d+)")?\/>/g, (m, c) => ' '.repeat(+c || 1));
  const parts = body.split(/(<table:table [^>]*>|<\/table:table>)/);
  let inTbl = 0;
  const ptext = s => xmlUnesc(s.replace(/<\/text:p>/g, '\n').replace(/<\/text:h>/g, '\n').replace(/<[^>]+>/g, ''));
  for (const p of parts) {
    if (/^<table:table /.test(p)) { inTbl++; continue; }
    if (p === '</table:table>') { inTbl--; continue; }
    if (inTbl > 0) {
      for (const tr of p.split(/<\/table:table-row>/)) {
        const cells = [];
        tr.replace(/<table:table-cell([^>]*)(?:\/>|>([\s\S]*?)<\/table:table-cell>)/g, (m, attr, inner) => {
          const rep = /number-columns-repeated="(\d+)"/.exec(attr);
          const v = ptext(inner || '').replace(/\n+/g, ' ').trim();
          const n = Math.min(rep ? +rep[1] : 1, 30);
          for (let i = 0; i < n; i++) cells.push(v);
          return '';
        });
        while (cells.length && !cells[cells.length - 1]) cells.pop();
        if (cells.some(Boolean)) { rows.push(cells); out.push(cells.join('\t')); }
      }
    } else {
      const t = ptext(p).split('\n').map(s => s.trim()).filter(Boolean);
      out.push(...t);
    }
  }
  return { text: out.join('\n'), rows };
}
/* 舊版 Word .doc：找出 UTF-16 的中文字串 */
function docBinToText(u8, XLSX) {
  let data = u8;
  try {
    if (XLSX && XLSX.CFB) {
      const cfb = XLSX.CFB.read(u8, { type: 'array' });
      const e = XLSX.CFB.find(cfb, 'WordDocument');
      if (e && e.content) data = e.content instanceof Uint8Array ? e.content : Uint8Array.from(e.content);
    }
  } catch (e) {}
  const ok = c => c === 9 || c === 10 || c === 13 || (c >= 0x20 && c <= 0x7E) || (c >= 0x4E00 && c <= 0x9FFF) || (c >= 0x3000 && c <= 0x303F) || (c >= 0xFF00 && c <= 0xFFEF) || (c >= 0x2010 && c <= 0x2027) || (c >= 0x3400 && c <= 0x4DBF) || c === 0xB2 || c === 0x33A1;
  const out = [];
  for (let start = 0; start < 2; start++) {
    let run = [];
    let cjk = 0;
    const flush = () => { if (run.length >= 4 && cjk >= 2) out.push(String.fromCharCode.apply(null, run)); run = []; cjk = 0; };
    for (let i = start; i + 1 < data.length; i += 2) {
      const c = data[i] | (data[i + 1] << 8);
      if (ok(c)) { run.push(c === 13 ? 10 : c === 7 ? 9 : c); if (c >= 0x3000) cjk++; if (run.length > 5000) flush(); }
      else flush();
    }
    flush();
    if (out.length) break;
  }
  return out.join('\n');
}
function sheetRows(XLSX, u8) {
  const wb = XLSX.read(u8, { type: 'array' });
  const rows = [];
  const lines = [];
  for (const sn of wb.SheetNames) {
    const r = XLSX.utils.sheet_to_json(wb.Sheets[sn], { header: 1, raw: false, defval: '' });
    lines.push('【' + sn + '】');
    for (const row of r) {
      const cells = row.map(c => String(c ?? '').replace(/\s+/g, ' ').trim());
      while (cells.length && !cells[cells.length - 1]) cells.pop();
      if (cells.some(Boolean)) { rows.push(cells); lines.push(cells.join('\t')); }
    }
    rows.push([]);
  }
  return { text: lines.join('\n'), rows };
}
async function pdfToText(pdfjs, u8, opts) {
  const doc = await pdfjs.getDocument(Object.assign({ data: u8 }, opts || {})).promise;
  const lines = [];
  let chars = 0;
  for (let p = 1; p <= Math.min(doc.numPages, 200); p++) {
    const page = await doc.getPage(p);
    const tc = await page.getTextContent();
    const items = tc.items.filter(i => i.str && i.str.trim()).map(i => ({ s: i.str, x: i.transform[4], y: i.transform[5], w: i.width || 0, h: Math.abs(i.transform[3]) || 10 }));
    items.sort((a, b) => (b.y - a.y) || (a.x - b.x));
    const rowsY = [];
    for (const it of items) {
      const r = rowsY.find(r => Math.abs(r.y - it.y) < Math.max(2.5, it.h * 0.45));
      if (r) r.items.push(it); else rowsY.push({ y: it.y, items: [it] });
    }
    rowsY.sort((a, b) => b.y - a.y);
    for (const r of rowsY) {
      r.items.sort((a, b) => a.x - b.x);
      let s = '', end = null;
      for (const it of r.items) {
        if (end !== null) { const gap = it.x - end; s += gap > it.h * 1.6 ? '\t' : gap > it.h * 0.25 ? ' ' : ''; }
        s += it.s; end = it.x + it.w;
      }
      lines.push(s); chars += s.length;
    }
    lines.push('');
  }
  return { text: lines.join('\n'), pages: doc.numPages, chars };
}
async function zipEntries(JSZip, u8) {
  const zip = await JSZip.loadAsync(u8, {
    decodeFileName: bytes => { const b = bytes instanceof Uint8Array ? bytes : Uint8Array.from(bytes); return decodeText(b); }
  });
  const files = [];
  for (const name of Object.keys(zip.files)) {
    const f = zip.files[name];
    if (f.dir || /(^|\/)(__MACOSX|\._)/.test(name)) continue;
    files.push({ name: name.split('/').pop(), data: await f.async('uint8array') });
  }
  return files;
}
function kindOf(name, u8) {
  const ext = (String(name).toLowerCase().match(/\.([a-z0-9]+)$/) || [])[1] || '';
  if (u8 && u8[0] === 0x25 && u8[1] === 0x50 && u8[2] === 0x44 && u8[3] === 0x46) return 'pdf';
  if (['pdf', 'docx', 'doc', 'odt', 'xlsx', 'xls', 'ods', 'csv', 'txt', 'zip', 'jpg', 'jpeg', 'png', 'heic'].includes(ext)) return ext === 'jpeg' ? 'jpg' : ext;
  if (u8 && u8[0] === 0x50 && u8[1] === 0x4B) return 'zip';
  return ext || 'bin';
}
/* libs: {pdfjs, pdfOpts, XLSX, JSZip}；每種 lib 用到才要 */
async function readFile(name, u8, libs, depth) {
  const k = kindOf(name, u8);
  try {
    if (k === 'zip') {
      if ((depth || 0) > 2) return [{ name, kind: k, text: '', note: '壓縮檔包太多層，沒有打開' }];
      const JSZip = await libs.get('JSZip');
      const z = await JSZip.loadAsync(u8);
      if (z.file('word/document.xml')) return readFile(name.replace(/\.zip$/i, '') + '.docx', u8, libs, depth);
      if (z.file('content.xml') && /\.od[ts]$/i.test(name)) return readFile(name, u8, libs, depth);
      if (z.file('xl/workbook.xml')) return readFile(name.replace(/\.zip$/i, '') + '.xlsx', u8, libs, depth);
      const ents = await zipEntries(JSZip, u8);
      const out = [];
      for (const e of ents) out.push(...await readFile(e.name, e.data, libs, (depth || 0) + 1));
      return out;
    }
    if (k === 'pdf') {
      const pdfjs = await libs.get('pdfjs');
      const r = await pdfToText(pdfjs, u8, libs.pdfOpts);
      const scanned = r.chars < 40 * r.pages;
      return [{ name, kind: k, text: r.text, rows: [], note: scanned ? '看起來是掃描檔（圖片），讀不到字，這份要自己看' : '' }];
    }
    if (k === 'docx') {
      const JSZip = await libs.get('JSZip');
      const z = await JSZip.loadAsync(u8);
      const f = z.file('word/document.xml');
      if (!f) return [{ name, kind: k, text: '', note: '打不開這個 Word 檔' }];
      const r = docxXmlToText(await f.async('string'));
      return [{ name, kind: k, text: r.text, rows: r.rows }];
    }
    if (k === 'odt') {
      const JSZip = await libs.get('JSZip');
      const z = await JSZip.loadAsync(u8);
      const f = z.file('content.xml');
      if (!f) return [{ name, kind: k, text: '', note: '打不開這個 ODT 檔' }];
      const r = odtXmlToText(await f.async('string'));
      return [{ name, kind: k, text: r.text, rows: r.rows }];
    }
    if (k === 'xlsx' || k === 'xls' || k === 'ods' || k === 'csv') {
      const XLSX = await libs.get('XLSX');
      let data = u8;
      if (k === 'csv') { const t = decodeText(u8); const rows = t.split(/\r?\n/).map(l => l.split(',').map(c => c.replace(/^"|"$/g, '').trim())); return [{ name, kind: k, text: t, rows }]; }
      const r = sheetRows(XLSX, data);
      return [{ name, kind: k, text: r.text, rows: r.rows }];
    }
    if (k === 'doc') {
      const XLSX = await libs.get('XLSX').catch(() => null);
      const t = docBinToText(u8, XLSX);
      return [{ name, kind: k, text: t, rows: [], note: t.length < 50 ? '舊版 Word 檔讀不太到字，建議另存成 PDF 或 docx 再丟一次' : '舊版 Word 檔，表格可能讀不完整' }];
    }
    if (k === 'txt') return [{ name, kind: k, text: decodeText(u8), rows: [] }];
    if (['jpg', 'png', 'heic'].includes(k)) return [{ name, kind: k, text: '', note: '照片讀不到字，這份要自己看' }];
    return [{ name, kind: k, text: '', note: '這種檔案讀不了' }];
  } catch (e) {
    return [{ name, kind: k, text: '', note: '讀檔失敗：' + (e && e.message ? e.message : e) }];
  }
}

/* ---------- 找欄位 ---------- */
function sentences(text) {
  const out = [];
  for (const line of norm(text).split('\n')) {
    const l = line.replace(/\t+/g, ' ').trim();
    if (!l) continue;
    for (const s of l.split(/(?<=[。；;])/)) if (s.trim()) out.push(s.trim());
  }
  return out;
}
function rocDate(y, m, d) {
  y = +y; m = +m; d = +d;
  if (!y || !m || !d || m > 12 || d > 31) return null;
  if (y < 1911) y += 1911;
  const dt = new Date(Date.UTC(y, m - 1, d));
  return isNaN(dt) ? null : dt;
}
const DATE_RE = /(?:民國|中華民國)?\s*(\d{2,4})\s*(?:年|\/|-|\.)\s*(\d{1,2})\s*(?:月|\/|-|\.)\s*(\d{1,2})\s*日?/g;
function findDates(s) {
  const out = [];
  let m;
  DATE_RE.lastIndex = 0;
  while ((m = DATE_RE.exec(s))) { const d = rocDate(m[1], m[2], m[3]); if (d) out.push({ d, i: m.index, t: m[0] }); }
  return out;
}
const fmtDate = d => d ? (d.getUTCFullYear() - 1911) + '/' + (d.getUTCMonth() + 1) + '/' + d.getUTCDate() : '';
const PERIOD_KEY = /(履約期限|履約期間|契約期間|履約期程|履約日期|工作期間|服務期間|維護期間|作業期間|執行期間|契約期限|維護期限)/;
const UNITS = ['式', '項', '平方公尺', '立方公尺', '公尺', 'M2', 'm2', '㎡', 'M3', 'm3', 'M', 'm', '公頃', '坪', '株', '棵', '叢', '盆', '次', '處', '噸', '公噸', '公斤', 'KG', 'kg', '工', '人天', '人日', '人', '月', '個月', '天', '日', '週', '車', '車次', '趟', '只', '個', '組', '座', '台', '輛', '批', '塊', '支', '袋', '包', '片', 'km', '公里', '年', '季', '件', '面', '樘'];
const UNIT_RE = UNITS.slice().sort((a, b) => b.length - a.length).map(u => u.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|');
const PER = { '日': 'day', '天': 'day', '週': 'week', '周': 'week', '星期': 'week', '禮拜': 'week', '月': 'month', '個月': 'month', '季': 'quarter', '年': 'year', '半年': 'half', '半月': 'semi', '兩週': 'biweek', '雙週': 'biweek', '二週': 'biweek', '隔週': 'biweek', '兩個月': 'bimonth', '雙月': 'bimonth' };
const PER_LABEL = { day: '日', week: '週', month: '月', quarter: '季', year: '年', half: '半年', semi: '半月', biweek: '兩週', bimonth: '兩個月', total: '全期' };

function extract(files) {
  const F = { name: null, agency: null, budget: null, deadline: null, period: null, bid: null, perf: null, place: null };
  const freqs = [], areas = [], weights = [], people = [], items = [], warns = [];
  const seen = new Set();
  const once = (arr, key, o) => { if (seen.has(key)) return; seen.add(key); arr.push(o); };
  for (const f of files) {
    if (f.note) warns.push(f.name + '：' + f.note);
    const text = norm(f.text || '');
    if (!text.trim()) continue;
    const S = sentences(text);
    const flat = S.join('\n');
    const pick = (re, g) => { const m = re.exec(flat); return m ? { v: clip(m[g || 1], 80), src: clip(lineOf(flat, m.index), 120), file: f.name } : null; };
    if (!F.name) F.name = pick(/(?:標案名稱|採購名稱|案\s*名|工程名稱|勞務名稱)\s*[：:]\s*([^\n]{4,80})/);
    if (!F.agency) F.agency = pick(/(?:機關名稱|招標機關|採購機關)\s*[：:]\s*([^\n\t]{2,40})/);
    if (!F.place) F.place = pick(/(?:履約地點|工作地點|施作地點|維護地點|服務地點)\s*[：:]\s*([^\n]{2,80})/);
    if (!F.budget) { const m = /(?:預算金額|採購金額|預算)\s*(?:為|[：:])?\s*(?:新臺幣|新台幣|NT\$)?\s*([\d,]{4,})\s*元/.exec(flat); if (m) F.budget = { v: num(m[1]), src: clip(lineOf(flat, m.index), 120), file: f.name }; }
    if (!F.deadline) { const m = /截止(?:投標|收件)[^\n]{0,12}?(\d{2,3}\s*[年\/]\s*\d{1,2}\s*[月\/]\s*\d{1,2}\s*日?[^\n]{0,12})/.exec(flat); if (m) F.deadline = { v: clip(m[1], 40), src: clip(lineOf(flat, m.index), 120), file: f.name }; }
    if (!F.bid) { const m = /押標金[^\n。]{0,20}?(?:新臺幣|新台幣)?\s*([\d,]{3,})\s*元/.exec(flat); if (m) F.bid = { v: num(m[1]), src: clip(lineOf(flat, m.index), 120), file: f.name }; else { const m2 = /押標金[^\n。]{0,10}(免|不收|無須|無需)/.exec(flat); if (m2) F.bid = { v: 0, src: clip(lineOf(flat, m2.index), 120), file: f.name }; } }
    if (!F.perf) { const m = /履約保證金[^\n。]{0,20}?(?:新臺幣|新台幣)?\s*([\d,]{3,})\s*元/.exec(flat); if (m) F.perf = { v: num(m[1]), src: clip(lineOf(flat, m.index), 120), file: f.name }; else { const m2 = /履約保證金[^\n。]{0,30}?(\d{1,2})\s*%/.exec(flat); if (m2) F.perf = { v: m2[1] + '%', src: clip(lineOf(flat, m2.index), 120), file: f.name }; } }

    /* 履約期間 */
    if (!F.period) {
      for (const s of S) {
        if (!PERIOD_KEY.test(s)) continue;
        const p = parsePeriod(s);
        if (p) { F.period = Object.assign(p, { src: clip(s, 140), file: f.name }); break; }
      }
    }
    if (!F.period) {
      for (const s of S) {
        if (!/(起至|起迄|起訖|至.{0,12}止)/.test(s)) continue;
        const ds = findDates(s);
        if (ds.length >= 2 && ds[1].d > ds[0].d) { const p = parsePeriod(s); if (p) { F.period = Object.assign(p, { src: clip(s, 140), file: f.name }); break; } }
      }
    }

    /* 頻率 */
    for (const s of S) {
      const found = freqIn(s);
      for (const q of found) once(freqs, f.name + '|' + s + '|' + q.n + q.per, Object.assign(q, { src: clip(s, 140), file: f.name }));
    }
    /* 面積、重量、人數 */
    for (const s of S) {
      let m;
      const reA = /([\d,]+(?:\.\d+)?)\s*(平方公尺|平方米|M2|m2|㎡|公頃|坪)/g;
      while ((m = reA.exec(s))) { const v = num(m[1]); if (v > 0) once(areas, 'a|' + s + m[0], { v, unit: m[2], src: clip(s, 140), file: f.name }); }
      const reW = /([\d,]+(?:\.\d+)?)\s*(公噸|噸|公斤|KG|kg|Kg|t\b)/g;
      while ((m = reW.exec(s))) {
        const v = num(m[1]);
        if (!(v > 0) || /(載重|車重|總重|噸位|噸數以上|吊車|噸級)/.test(s) && !/(清運|廢棄|垃圾|枝葉|樹枝|落葉|雜草)/.test(s)) continue;
        const kg = /噸|t/i.test(m[2]) && !/公斤|kg/i.test(m[2]) ? v * 1000 : v;
        once(weights, 'w|' + s + m[0], { kg, raw: m[0], waste: /(清運|廢棄|垃圾|枝葉|樹枝|落葉|雜草|廢土|土方|殘枝)/.test(s), src: clip(s, 140), file: f.name });
      }
      if (/(人員|工人|清潔員|作業員|派|駐|工作人力|人力)/.test(s)) {
        const reP = /(?:至少|最少|不得少於|不少於|應派|派遣|派駐|配置|每組|每次|共)?\s*([0-9]+|[一二兩三四五六七八九十]+)\s*(名|位|人)(?![次天日份數力])/g;
        while ((m = reP.exec(s))) { const v = cnNum(m[1]); if (v > 0 && v < 100) once(people, 'p|' + s + m[0], { v, raw: m[0].trim(), src: clip(s, 140), file: f.name }); }
      }
    }
    /* 工項表 */
    const its = itemsFromRows((f.rows && f.rows.length) ? f.rows : text.split('\n').map(l => l.split('\t').map(c => c.trim())));
    const its2 = its.length ? [] : itemsFromText(text);
    for (const it of its.concat(its2)) items.push(Object.assign(it, { file: f.name }));
  }
  return { fields: F, freqs, areas, weights, people, items, warns };
}
function lineOf(t, i) { const a = t.lastIndexOf('\n', i) + 1; const b = t.indexOf('\n', i); return t.slice(a, b < 0 ? undefined : b); }
function parsePeriod(s) {
  const ds = findDates(s);
  const y = s.match(/(\d+(?:\.\d+)?|[一二兩三四五六七八九十]+)\s*(個月|日曆天|工作天|天|日|年)(?!起)/);
  if (ds.length >= 2 && ds[1].d > ds[0].d) {
    const days = Math.round((ds[1].d - ds[0].d) / 864e5) + 1;
    return { start: ds[0].d, end: ds[1].d, days, months: +(days / 30.4375).toFixed(1), text: fmtDate(ds[0].d) + '～' + fmtDate(ds[1].d) + '（' + days + ' 天）' };
  }
  if (ds.length === 1 && /(決標|簽約|通知|開工|訂約|生效)[^\n]{0,8}(起|日)/.test(s) && /(至|止|前)/.test(s)) {
    return { start: null, end: ds[0].d, days: null, months: null, text: '開始日看決標或通知日，到 ' + fmtDate(ds[0].d) + ' 止', needStart: true };
  }
  if (y) {
    const n = cnNum(y[1]);
    if (n > 0) {
      if (y[2] === '個月') return { months: n, days: Math.round(n * 30.4375), text: n + ' 個月' };
      if (y[2] === '年') return { months: n * 12, days: Math.round(n * 365.25), text: n + ' 年' };
      if (y[2] === '工作天') return { days: Math.round(n * 7 / 5), months: +(n * 7 / 5 / 30.4375).toFixed(1), text: n + ' 個工作天（換算日曆天約 ' + Math.round(n * 7 / 5) + ' 天）', workdays: n };
      return { days: n, months: +(n / 30.4375).toFixed(1), text: n + ' 天' };
    }
  }
  return null;
}
function freqIn(s) {
  const out = [];
  const N = '([0-9]+|[一二兩三四五六七八九十]+)';
  let m;
  const r1 = new RegExp('每\\s*(兩個月|雙月|半年|半月|兩週|雙週|二週|隔週|星期|禮拜|個月|日|天|週|周|月|季|年)[^。；\\n]{0,14}?' + N + '\\s*(次|回|趟)', 'g');
  while ((m = r1.exec(s))) { const n = cnNum(m[2]); if (n > 0 && n < 400) out.push({ n, per: PER[m[1]] || 'month' }); }
  const r2 = new RegExp('每\\s*' + N + '\\s*(個月|日|天|週|周|星期)\\s*[^。；\\n]{0,6}?(一|1)\\s*次', 'g');
  while ((m = r2.exec(s))) { const k = cnNum(m[1]); if (k > 0) { const u = m[2]; if (u === '個月') out.push({ n: 1 / k, per: 'month', every: k + ' 個月 1 次' }); else if (/週|周|星期/.test(u)) out.push({ n: 1 / k, per: 'week', every: k + ' 週 1 次' }); else out.push({ n: 7 / k, per: 'week', every: k + ' 天 1 次' }); } }
  const r3 = new RegExp('(全年|全期|履約期間|契約期間|合約期間|年度內?|全年度)[^。；\\n]{0,10}?(?:共|計|合計|至少)?\\s*' + N + '\\s*(次|回)', 'g');
  while ((m = r3.exec(s))) { const n = cnNum(m[2]); if (n > 0 && n < 2000) out.push({ n, per: /年/.test(m[1]) ? 'year' : 'total' }); }
  const r4 = new RegExp(N + '\\s*次\\s*/\\s*(週|周|月|年|季|日)', 'g');
  while ((m = r4.exec(s))) { const n = cnNum(m[1]); if (n > 0) out.push({ n, per: PER[m[2]] }); }
  if (!out.length && /每(日|天)/.test(s) && /(清潔|巡查|打掃|清掃|收集|作業|維護|派駐)/.test(s) && !/(違約金|罰|扣款|逾期|處以)/.test(s)) out.push({ n: 1, per: 'day' });
  if (/(違約金|罰款|扣罰|逾期|估驗計價|處以|抽查|查核|督導|會勘|請款|提送|報表|會議|召開|機關得|機關應|機關將)/.test(s)) return [];
  const W = { day: 7, week: 1, biweek: 0.5, semi: 12 / 52.18, month: 12 / 52.18, bimonth: 6 / 52.18, quarter: 4 / 52.18, half: 2 / 52.18, year: 1 / 52.18, total: 0 };
  const seenRate = new Set();
  return out.filter(q => { const k = q.per === 'total' ? 't' + q.n : (q.n * W[q.per]).toFixed(3); if (seenRate.has(k)) return false; seenRate.add(k); return true; });
}
function itemsFromRows(rows) {
  const out = [];
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i] || [];
    const idx = re => r.findIndex(c => re.test(String(c || '').replace(/\s/g, '')));
    const cName = idx(/^(工作項目|項目名稱|項目及說明|項目|名稱|品名|工程項目|工作內容|說明|品項)$/);
    const cUnit = idx(/^(單位)$/);
    const cQty = idx(/^(數量|預估數量|契約數量|估計數量|次數|預估次數)$/);
    if (cName < 0 || cUnit < 0 || cQty < 0) continue;
    const cNo = idx(/^(項次|編號|序號|項)$/);
    const cPrice = idx(/^(單價|單價\(元\)|單價（元）)$/);
    let blank = 0;
    for (let j = i + 1; j < rows.length; j++) {
      const q = rows[j] || [];
      if (!q.some(Boolean)) { if (++blank >= 2) break; continue; }
      blank = 0;
      const name = String(q[cName] || '').trim();
      if (!name) continue;
      if (/^(小計|合計|總計|總價|營業稅|稅|以下空白|備註)/.test(name.replace(/\s/g, ''))) { if (/總計|總價/.test(name)) break; continue; }
      const qty = num(q[cQty]);
      const unit = String(q[cUnit] || '').trim();
      if (!unit && !(qty > 0)) continue;
      out.push({ no: cNo >= 0 ? String(q[cNo] || '').trim() : '', name: clip(name, 60), unit, qty: isFinite(qty) ? qty : '', price: cPrice >= 0 ? num(q[cPrice]) || '' : '' });
    }
    if (out.length) break;
  }
  return out;
}
function itemsFromText(text) {
  const out = [];
  const re = new RegExp('^\\s*(\\d{1,3}|[一二三四五六七八九十]{1,3}|[壹貳參肆伍陸柒捌玖拾]{1,3})(?:[\\.、．]\\s*|\\s+|(?=[\\u4e00-\\u9fff]))([^\\t\\n\\d]{2,40}?)[ \\t]*(' + UNIT_RE + ')[ \\t]+([\\d,]+(?:\\.\\d+)?)(?:[ \\t]|$)', 'gm');
  let m;
  while ((m = re.exec(text))) {
    const name = m[2].trim();
    if (/(元|頁|條|款|日以前|月\d)/.test(name) || /^\d+$/.test(name)) continue;
    out.push({ no: m[1], name: clip(name, 60), unit: m[3], qty: num(m[4]), price: '' });
  }
  return out.length >= 2 ? out : [];
}

/* ---------- 用人成本（公司規章第 11 條） ---------- */
const BRACKETS = [40100, 42000, 43900, 45800, 48200, 50600, 53000, 55400, 57800, 60800, 63800, 66800, 69800, 72800, 76500, 80200, 83900, 87600, 92100, 96600, 101100, 105600, 110100, 115500, 120900, 126300, 131700, 137100, 142500, 147900, 150000];
const bracket = w => BRACKETS.find(b => b >= w) || 150000;
const MIN_DAY = 1640, MIN_MONTH = 30900, MIN_HOUR = 205;
function laborCost(daily, opt) {
  opt = opt || {};
  const workdays = opt.workdays || 238;
  const injury = opt.injury == null ? 0.0025 : opt.injury;
  const monthly = Math.round(daily * 26);
  const b = bracket(monthly);
  const li = Math.round(Math.min(b, 45800) * 0.13 * 0.7);
  const ji = Math.round(Math.min(b, 72800) * injury);
  const hi = Math.round(b * 0.0517 * 0.6 * 1.56);
  const pen = Math.round(b * 0.06);
  const wage = Math.round(Math.min(b, 45800) * 0.00025);
  const extra = li + ji + hi + pen + wage;
  const perDay = (monthly + extra) * 12 / workdays;
  const hourly = monthly / 30 / 8;
  return { daily, monthly, bracket: b, li, ji, hi, pen, wage, extra, workdays, perDay: Math.round(perDay), hourly: Math.round(hourly), ot1: Math.round(hourly * 4 / 3), ot2: Math.round(hourly * 5 / 3), belowMin: daily < MIN_DAY };
}

/* ---------- 次數換算 ---------- */
function periodsIn(per, months, days) {
  if (per === 'total') return 1;
  if (!(months > 0) && !(days > 0)) return NaN;
  const M = months > 0 ? months : days / 30.4375;
  const D = days > 0 ? days : months * 30.4375;
  switch (per) {
    case 'day': return D;
    case 'week': return D / 7;
    case 'biweek': return D / 14;
    case 'semi': return M * 2;
    case 'month': return M;
    case 'bimonth': return M / 2;
    case 'quarter': return M / 3;
    case 'half': return M / 6;
    case 'year': return M / 12;
  }
  return NaN;
}
/* est: {months, days, daily, injury, perDayOverride, mach, waste, otHours, mgmt, profit, rows:[{name,n,per,trips,people,days,machines}], others:[{name,amt}], budget, firm} */
function calc(est) {
  const L = laborCost(num(est.daily) || 1800, { injury: est.injury });
  const perDay = num(est.perDayOverride) > 0 ? num(est.perDayOverride) : L.perDay;
  const machDay = isFinite(num(est.mach)) ? num(est.mach) : 800;
  const todo = [];
  const lines = [];
  let mandays = 0, machDays = 0, ot = 0, labor = 0, machine = 0, ok = true;
  const otH = Math.max(0, num(est.otHours) || 0);
  const otPer = Math.min(otH, 2) * L.ot1 + Math.max(0, Math.min(otH - 2, 2)) * L.ot2;
  (est.rows || []).forEach((r, i) => {
    const label = r.name || ('工作 ' + (i + 1));
    let trips = num(r.trips);
    if (!(trips > 0)) {
      const n = num(r.n);
      const P = periodsIn(r.per, num(est.months), num(est.days));
      if (n > 0 && P > 0) trips = Math.round(n * P * 10) / 10;
    }
    const ppl = num(r.people), d = num(r.days), mc = isFinite(num(r.machines)) ? num(r.machines) : 0;
    const miss = [];
    if (!(trips > 0)) miss.push(r.per && r.per !== 'total' ? '契約期間（才能算總次數）' : '總次數');
    if (!(ppl > 0)) miss.push('每次幾人');
    if (!(d > 0)) miss.push('每次做幾天');
    if (miss.length) { ok = false; todo.push(label + '：' + miss.join('、')); lines.push({ label, trips, ppl, d, mc, miss }); return; }
    const md = trips * ppl * d;
    mandays += md; machDays += trips * d * mc; ot += trips * ppl * otPer;
    lines.push({ label, trips, ppl, d, mc, md, cost: md * perDay, mcost: trips * d * mc * machDay });
  });
  if (!(est.rows || []).length) { ok = false; todo.push('工作項目：至少要有一列（做什麼、幾次、幾人、幾天）'); }
  labor = mandays * perDay;
  machine = machDays * machDay;
  const kg = num(est.waste);
  let waste = 0;
  if (est.wasteNone) waste = 0;
  else if (kg >= 0 && String(est.waste).trim() !== '') waste = kg * 17;
  else { ok = false; todo.push('廢棄物重量（公斤）：文件沒寫就要自己估，不清運就勾「沒有清運」'); }
  const others = (est.others || []).filter(o => o && (o.name || o.amt)).map(o => ({ name: o.name || '其他', amt: num(o.amt) || 0 }));
  const otherSum = others.reduce((a, o) => a + o.amt, 0);
  const direct = labor + ot + machine + waste + otherSum;
  const mg = (num(est.mgmt) || 0) / 100, pf = (num(est.profit) || 0) / 100;
  const mgmt = Math.round(direct * mg);
  const profit = Math.round((direct + mgmt) * pf);
  const pre = Math.round(direct + mgmt + profit);
  const tax = Math.round(pre * 0.05);
  const total = pre + tax;
  const costTax = Math.round(direct * 1.05);
  const budget = num(est.budget);
  const warns = [];
  if (L.belowMin) warns.push('日薪 ' + L.daily + ' 低於 2027 年最低工資一天 ' + MIN_DAY + ' 元，不能這樣算');
  if (budget > 0 && ok) {
    if (costTax > budget) warns.push('光成本（含稅）' + fmt(costTax) + ' 就超過預算 ' + fmt(budget) + '，照這個人力做會賠錢');
    else if (total > budget) warns.push('建議報價超過預算 ' + fmt(total - budget) + ' 元，要降利潤或減人力，最多只能報到預算');
  }
  if (est.firm === 'xf' && budget > 7200000) warns.push('預算超過 720 萬，鑫富是土木包工業，每件上限 720 萬，工程類不能投');
  return { L, perDay, machDay, otPer, lines, mandays, machDays, labor: Math.round(labor), ot: Math.round(ot), machine: Math.round(machine), kg, waste: Math.round(waste), others, otherSum, direct: Math.round(direct), mgmt, profit, pre, tax, total, costTax, budget, ok, todo, warns,
    margin: budget > 0 && ok ? Math.round(budget / 1.05 - direct) : null };
}
const fmt = n => isFinite(n) ? Math.round(n).toLocaleString('en-US') : '—';

/* 估價單快算的連結 */
function quoteItems(est, c) {
  const items = [];
  if (c.mandays > 0) items.push({ name: '人工（' + (est.rows || []).map(r => r.name).filter(Boolean).slice(0, 3).join('、') + '）', qty: String(+c.mandays.toFixed(2)), unit: '工', price: String(c.perDay) });
  if (c.ot > 0) items.push({ name: '加班費', qty: '1', unit: '式', price: String(c.ot) });
  if (c.machine > 0) items.push({ name: '機具', qty: String(+c.machDays.toFixed(2)), unit: '天', price: String(c.machDay) });
  if (c.waste > 0) items.push({ name: '廢棄物清運處理', qty: String(c.kg), unit: '公斤', price: '17' });
  for (const o of c.others) if (o.amt) items.push({ name: o.name, qty: '1', unit: '式', price: String(Math.round(o.amt)) });
  if (c.mgmt + c.profit > 0) items.push({ name: '管理費及利潤', qty: '1', unit: '式', price: String(c.mgmt + c.profit) });
  return items;
}
function b64url(obj) {
  const bytes = new TextEncoder().encode(JSON.stringify(obj));
  let s = '';
  for (let i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
  const b = typeof btoa === 'function' ? btoa(s) : Buffer.from(s, 'binary').toString('base64');
  return b.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

const API = { cnNum, norm, readFile, kindOf, extract, parsePeriod, freqIn, itemsFromRows, itemsFromText, docxXmlToText, odtXmlToText, docBinToText, laborCost, periodsIn, calc, quoteItems, b64url, fmt, fmtDate, PER_LABEL, MIN_DAY, MIN_MONTH, MIN_HOUR };
if (typeof module === 'object' && module.exports) module.exports = API; else root.EST = API;
})(typeof window !== 'undefined' ? window : globalThis);
