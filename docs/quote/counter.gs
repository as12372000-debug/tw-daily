// 估價單共用單號：貼到 Google 試算表的 Apps Script，部署成網頁應用程式
// 第一行改成你自己的密碼，同事在估價單「設定」填一樣的密碼
const KEY = '改成你的密碼';

function doGet(e) {
  const p = (e && e.parameter) || {};
  const out = o => ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
  if (!KEY || KEY === '改成你的密碼' || p.key !== KEY) return out({ ok: false, error: 'key' });
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(25000)) return out({ ok: false, error: 'busy' });
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const t = v => { v = String(v == null ? '' : v).slice(0, 200); return /^[=+\-@]/.test(v) ? "'" + v : v; };
    let log = ss.getSheetByName('單號紀錄');
    if (!log) { log = ss.insertSheet('單號紀錄'); log.appendRow(['取號時間', '公司', '流水號', '單號', '開單人', '工程名稱', '業主', '總計', '最後更新']); }
    const firm = String(p.firm || '').replace(/[^a-z0-9]/gi, '').slice(0, 10);
    if (p.action === 'next') {
      if (!firm) return out({ ok: false, error: 'firm' });
      let cs = ss.getSheetByName('計數器');
      if (!cs) { cs = ss.insertSheet('計數器'); cs.appendRow(['公司', '目前號碼']); }
      const rows = cs.getDataRange().getValues();
      let r = -1;
      for (let i = 1; i < rows.length; i++) if (String(rows[i][0]) === firm) { r = i; break; }
      let n;
      if (r < 0) { n = 1; cs.appendRow([firm, n]); }
      else { n = Number(rows[r][1] || 0) + 1; cs.getRange(r + 1, 2).setValue(n); }
      const no = String(p.prefix || '').replace(/[^A-Za-z0-9]/g, '').slice(0, 6)
        + String(p.date || '').replace(/\D/g, '').slice(0, 7) + '-' + String(n).padStart(4, '0');
      log.appendRow([new Date(), firm, n, no, t(p.by), t(p.project), t(p.client), t(p.total), new Date()]);
      SpreadsheetApp.flush();
      return out({ ok: true, n: n, no: no });
    }
    if (p.action === 'log') {
      const no = String(p.no || '');
      const last = log.getLastRow();
      if (no && last > 1) {
        const col = log.getRange(2, 4, last - 1, 1).getValues();
        for (let i = col.length - 1; i >= 0; i--) if (String(col[i][0]) === no) {
          log.getRange(i + 2, 6, 1, 4).setValues([[t(p.project), t(p.client), t(p.total), new Date()]]);
          SpreadsheetApp.flush();
          return out({ ok: true });
        }
      }
      return out({ ok: false, error: 'notfound' });
    }
    return out({ ok: false, error: 'action' });
  } finally {
    lock.releaseLock();
  }
}
