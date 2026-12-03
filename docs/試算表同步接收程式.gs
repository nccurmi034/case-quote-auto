// 接收「業務案件管理」系統推送的資料，整份重寫到這份試算表並排版。
// 試算表只是檢視用副本：在這裡手動改的內容，下次同步會被覆蓋。
var SPREADSHEET_ID = '1rtP5EbhGLhmzKpqX8IOFAuW0OAYUTMMJbsnu_ujhw74';
var HEADER_BG = '#0f5c52', HEADER_FG = '#ffffff';
var COMPANY_BG = { '聆悅客服管理': '#dbeafe', '霓汐活動製作': '#ede9fe', '木七空間設計': '#fef3c7' };
var TAB_COLOR = { '案件總表': '#0f5c52', '需求確認值': '#2563eb', '擷取結果與原句': '#2563eb', '報價版本（內部）': '#d97706',
                  '核准紀錄': '#d97706', '寄送紀錄': '#7c3aed', '追問紀錄': '#7c3aed', '歷史報價': '#64748b', '異動紀錄': '#64748b' };
var DEFAULT_COLUMNS = {
  '案件總表': ['案號','客戶','登記信箱','負責業務','階段','人工核對','首次接觸日','建立時間'],
  '需求確認值': ['案號','欄位','確認值','確認人','採用理由','版次','確認時間'],
  '擷取結果與原句': ['案號','欄位','擷取值','原句','發言日','約數','來源類型','來源檔'],
  '報價版本（內部）': ['案號','版次','報價日','狀態','成本（內部）','管理費（內部）','未稅建議','未稅底價（內部）','採用未稅','含稅總價','毛利率（內部）','所需核准','建立者','建立時間'],
  '核准紀錄': ['報價','角色','核准人','決定','意見','時間'],
  '寄送紀錄': ['案號','類型','版本','收件','副本','實際投遞','主旨','狀態','錯誤','操作者','時間'],
  '追問紀錄': ['案號','補件信寄出日','回覆期限','缺漏欄位','已回覆日'],
  '歷史報價': ['案號','報價單號','報價日','報價日依據','寄出日','核准欄原值','有核准紀錄','未稅','含稅','異常','處理日'],
  '異動紀錄': ['時間','案號','事件','操作者','內容']
};
var MONEY = /成本|管理費|未稅|含稅|總價|底價/;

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
        if (t.columns.length <= 1 && DEFAULT_COLUMNS[name]) t.columns = ['公司'].concat(DEFAULT_COLUMNS[name]);
        var sheet = ss.getSheetByName(name) || ss.insertSheet(name);
        write_(sheet, t);
        if (TAB_COLOR[name]) sheet.setTabColor(TAB_COLOR[name]);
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

// 估算文字顯示寬度（像素）：中日韓全形字約 14，其餘約 7。
function textWidth_(v) {
  var str = String(v === null || v === undefined ? '' : v), w = 0;
  for (var k = 0; k < str.length; k++) w += str.charCodeAt(k) > 255 ? 14 : 7;
  return w;
}

function write_(sheet, t) {
  var rows = [t.columns].concat(t.rows), width = t.columns.length, n = rows.length;
  if (sheet.getFilter()) sheet.getFilter().remove();
  sheet.getBandings().forEach(function (b) { b.remove(); });
  sheet.clear();
  if (sheet.getMaxColumns() < width) sheet.insertColumnsAfter(sheet.getMaxColumns(), width - sheet.getMaxColumns());
  if (sheet.getMaxRows() < n + 1) sheet.insertRowsAfter(sheet.getMaxRows(), n + 1 - sheet.getMaxRows());
  var all = sheet.getRange(1, 1, n, width);
  all.setValues(rows).setFontFamily('Noto Sans TC').setFontSize(10).setVerticalAlignment('middle').setWrapStrategy(SpreadsheetApp.WrapStrategy.CLIP);
  var head = sheet.getRange(1, 1, 1, width);
  head.setBackground(HEADER_BG).setFontColor(HEADER_FG).setFontWeight('bold').setHorizontalAlignment('center');
  sheet.setRowHeight(1, 32);
  sheet.setFrozenRows(1);
  sheet.setFrozenColumns(Math.min(2, width));
  if (n > 1) {
    sheet.getRange(2, 1, n - 1, width).applyRowBanding(SpreadsheetApp.BandingTheme.LIGHT_GREY, false, false);
    var comp = t.rows.map(function (r) { return [COMPANY_BG[r[0]] || null]; });
    sheet.getRange(2, 1, n - 1, 1).setBackgrounds(comp).setFontWeight('bold');
    sheet.setRowHeights(2, n - 1, 24);
  }
  t.columns.forEach(function (c, i) {
    var col = sheet.getRange(2, i + 1, Math.max(n - 1, 1), 1);
    if (MONEY.test(c)) col.setNumberFormat('#,##0').setHorizontalAlignment('right');
    else if (/毛利率/.test(c)) col.setNumberFormat('0.0%').setHorizontalAlignment('right');
    else if (/版次|版本|^版$/.test(c)) col.setHorizontalAlignment('center');
  });
  for (var i = 1; i <= width; i++) {
    var hw = textWidth_(t.columns[i - 1]) * 1.1 + 40;
    var cw = 0;
    for (var r = 0; r < t.rows.length && r < 300; r++) cw = Math.max(cw, textWidth_(t.rows[r][i - 1]));
    cw = Math.min(cw + 24, 380);
    sheet.setColumnWidth(i, Math.round(Math.max(hw, cw, i === 1 ? 130 : 80)));
  }
  sheet.getRange(1, 1, n, width).createFilter();
}

// 只需執行一次：產生同步密鑰並寫入指令碼屬性，密鑰顯示在「執行記錄」，複製到系統設定。
function setupToken() {
  var props = PropertiesService.getScriptProperties();
  var token = Utilities.getUuid().replace(/-/g, '') + Utilities.getUuid().replace(/-/g, '');
  props.setProperty('SYNC_TOKEN', token);
  Logger.log('SHEETS_WEBHOOK_TOKEN = "' + token + '"');
}

function doGet() { return out_({ ok: true, info: '請用 POST 傳資料' }); }

function out_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
