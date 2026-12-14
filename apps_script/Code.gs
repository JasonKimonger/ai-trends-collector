/**
 * Google Apps Script "inbox" for the AI trends collector.
 * Paste into the sheet's Extensions -> Apps Script editor and deploy as a Web app
 * (Execute as: Me, Who has access: Anyone). Requests must carry TOKEN.
 *
 *   GET  ?token=...                      -> { ok, urls: [...] }   (for de-duplication)
 *   POST { token, header: [...], rows }  -> { ok, written }
 */
const TOKEN = 'PASTE_TOKEN_HERE';
const TAB = 'Trends';

function doGet(e) {
  if (!e || !e.parameter || e.parameter.token !== TOKEN) return json_({ ok: false, error: 'unauthorized' });
  const sh = SpreadsheetApp.getActive().getSheetByName(TAB);
  if (!sh || sh.getLastRow() < 2) return json_({ ok: true, urls: [] });
  const header = sh.getRange(1, 1, 1, sh.getLastColumn()).getValues()[0];
  const col = header.indexOf('url') + 1;
  if (col < 1) return json_({ ok: true, urls: [] });
  const urls = sh.getRange(2, col, sh.getLastRow() - 1, 1).getValues().map(r => r[0]).filter(String);
  return json_({ ok: true, urls: urls });
}

function doPost(e) {
  let body;
  try {
    body = JSON.parse(e.postData.contents);
  } catch (err) {
    return json_({ ok: false, error: 'bad json' });
  }
  if (body.token !== TOKEN) return json_({ ok: false, error: 'unauthorized' });
  const header = body.header || [];
  const rows = body.rows || [];

  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const ss = SpreadsheetApp.getActive();
    const sh = ss.getSheetByName(TAB) || ss.insertSheet(TAB);
    if (sh.getLastRow() === 0) {
      sh.getRange(1, 1, 1, header.length).setValues([header]).setFontWeight('bold');
      sh.setFrozenRows(1);
    } else {
      const existing = sh.getRange(1, 1, 1, header.length).getValues()[0];
      if (existing.join('|') !== header.join('|')) return json_({ ok: false, error: 'header mismatch' });
    }
    if (rows.length) {
      const range = sh.getRange(sh.getLastRow() + 1, 1, rows.length, header.length);
      range.setNumberFormat('@'); // plain text: scraped text is never run as a formula
      range.setValues(rows);
    }
    return json_({ ok: true, written: rows.length });
  } finally {
    lock.releaseLock();
  }
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
