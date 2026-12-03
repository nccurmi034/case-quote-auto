// 接收「業務案件管理」系統推送的資料，整份重寫到這份試算表。
// 試算表只是檢視用副本：在這裡手動改的內容，下次同步會被覆蓋。
var SPREADSHEET_ID = '1rtP5EbhGLhmzKpqX8IOFAuW0OAYUTMMJbsnu_ujhw74';

function doPost(e) {
  try {
    var body = JSON.parse(e.postData.contents);
    var token = PropertiesService.getScriptProperties().getProperty('SYNC_TOKEN');
    if (!token || body.token !== token) return out_({ ok: false, error: 'token 不正確' });
    var lock = LockService.getScriptLock();
    lock.waitLock(30000);
    try {
      var ss = SpreadsheetApp.openById(SPREADSHEET_ID);
      var total = 0;
      Object.keys(body.tables).forEach(function (name) {
        var t = body.tables[name];
        var sheet = ss.getSheetByName(name) || ss.insertSheet(name);
        var rows = [t.columns].concat(t.rows);
        var width = t.columns.length;
        sheet.clearContents();
        if (sheet.getMaxColumns() < width) sheet.insertColumnsAfter(sheet.getMaxColumns(), width - sheet.getMaxColumns());
        if (sheet.getMaxRows() < rows.length) sheet.insertRowsAfter(sheet.getMaxRows(), rows.length - sheet.getMaxRows());
        sheet.getRange(1, 1, rows.length, width).setValues(rows);
        sheet.setFrozenRows(1);
        sheet.getRange(1, 1, 1, width).setFontWeight('bold').setBackground('#e8f0ee');
        total += t.rows.length;
      });
      return out_({ ok: true, rows: total });
    } finally {
      lock.releaseLock();
    }
  } catch (err) {
    return out_({ ok: false, error: String(err) });
  }
}

function doGet() { return out_({ ok: true, info: '請用 POST 傳資料' }); }

// 只需執行一次：產生同步密鑰並寫入指令碼屬性，密鑰顯示在「執行記錄」，複製到系統設定。
function setupToken() {
  var props = PropertiesService.getScriptProperties();
  var token = Utilities.getUuid().replace(/-/g, '') + Utilities.getUuid().replace(/-/g, '');
  props.setProperty('SYNC_TOKEN', token);
  Logger.log('SHEETS_WEBHOOK_TOKEN = "' + token + '"');
}

function out_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
