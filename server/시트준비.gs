/**
 * 빈 구글시트에 기록용 탭(LMU, 오모빌2, 이름 바꾸기, 트랙 목록)을 만듦. 앱이 처음 연결할 때 한 번 실행됨.
 * 이미 있는 탭은 건드리지 않음. 표 구조는 laplogger/sheet_format.py 와 같아야 함 (tests/test_logic.py 가 비교).
 */
const NEW_LMU_GROUPS = [
  ["기록", "1F3864", ["서킷", "클래스", "차량", "베스트랩", "등급", "기록일시", "세션"]],
  ["주행 중(휠 조작)", "385723", ["TC", "TC Slip", "TC Cut", "ABS", "모터맵", "브레이크 바이어스(앞%)", "ARB 앞/뒤", "타이어", "연료(L)"]],
  ["타이어", "7F6000", ["공기압 앞", "공기압 뒤", "캠버 앞", "캠버 뒤", "토 앞", "토 뒤"]],
  ["공력", "2E75B6", ["프론트 윙", "리어 윙", "라디에이터", "브레이크 덕트"]],
  ["브레이크", "C00000", ["밸런스", "압력", "마이그레이션"]],
  ["전자장비(차고)", "7030A0", ["TC", "TC Cut", "TC Slip", "ABS"]],
  ["엔진", "843C0C", ["엔진 믹스처", "엔진 브레이크", "회생", "모터맵"]],
  ["구동계", "525252", ["파이널", "기어셋", "디프 프리로드", "디프 파워", "디프 코스트"]],
  ["서스펜션", "1F4E79", ["ARB 앞", "ARB 뒤", "스프링 앞", "스프링 뒤", "차고 앞", "차고 뒤", "패커 앞", "패커 뒤", "3rd 스프링 앞/뒤"]],
  ["댐퍼", "305496", ["슬로우 범프 앞", "슬로우 범프 뒤", "패스트 범프 앞", "패스트 범프 뒤", "슬로우 리바운드 앞", "슬로우 리바운드 뒤", "패스트 리바운드 앞", "패스트 리바운드 뒤"]],
  ["연료", "806000", ["연료", "가상 에너지"]],
  ["기타", "595959", ["그 밖의 세팅"]]
];
const NEW_AMS2_GROUPS = [
  ["기록", "1F3864", ["서킷", "클래스", "차량", "베스트랩", "등급", "기록일시", "세션"]],
  ["주행 중 설정", "385723", ["브레이크 바이어스(앞%)", "ABS", "TC", "ERS 모드"]],
  ["타이어", "7F6000", ["컴파운드", "공기압 앞(kPa·주행 중)", "공기압 뒤(kPa·주행 중)"]],
  ["공력", "2E75B6", ["윙 앞/뒤(0~1)"]],
  ["연료", "806000", ["연료(L)", "탱크(L)"]],
  ["주행 환경", "3A3A3A", ["기온(℃)", "노면(℃)", "비"]]
];
const NEW_WIDTHS = [210, 90, 190, 85, 50, 120, 100];
const NEW_ALIAS_HEAD = ["게임 (LMU / AMS2)", "종류 (서킷 / 차량)", "게임 속 이름", "시트에 쓸 이름"];
const NEW_TRACK_HEAD = ["기준 시트의 트랙", "차량 탭에 쓰는 이름 (LMU 탭의 서킷 이름과 같아야 함)", "메모"];
const NEW_TRACK_NOTES = ["차량 탭은 이 목록의 B열 순서대로 트랙을 보여 줍니다. 줄 순서를 바꾸면 모든 차량 탭에 반영됩니다.", "출처: Ohne Speed's LMU laptimes spreadsheet, Laptimes 탭"];
const NEW_TRACKS = ["Bahrain (wec)", "Bahrain (endurance)", "Bahrain (outer)", "Bahrain (paddock)", "Barcelona", "Circuit de la Sarthe", "Circuit de la Sarthe (straight)", "COTA", "COTA (national)", "Daytona", "Fuji (chicane)", "Fuji (classic)", "Imola", "Indianapolis", "Interlagos", "Laguna Seca", "Long Beach", "Monza", "Monza (curvagrande)", "Paul Ricard", "Paul Ricard (1A)", "Paul Ricard (1A v2)", "Paul Ricard (1A v2 short)", "Paul Ricard (3A)", "Portimao", "Qatar", "Qatar (short)", "Road Atlanta", "Silverstone (GP)", "Silverstone (National)", "Silverstone (International)", "Sebring", "Sebring (school)", "Spa", "Watkins Glen", "Watkins Glen (short)"];

function prepareSheet_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('READY')) return;
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  if (!ss) throw new Error('구글시트 안에서 만든 코드가 아닙니다. 시트의 [확장 프로그램] → [Apps Script] 에 붙여 넣어 주세요');
  withLock_(function () {
    if (props.getProperty('READY')) return;
    const before = ss.getSheets();
    newHeadTab_(ss, ALIAS_SHEET, [NEW_ALIAS_HEAD], [130, 130, 300, 300]);
    newHeadTab_(ss, CT_TRACKS, [NEW_TRACK_HEAD].concat(NEW_TRACKS.map(function (t, i) { return [t, t, NEW_TRACK_NOTES[i] || '']; })), [230, 330, 560]);
    newRecordTab_(ss, 'LMU', NEW_LMU_GROUPS);
    if (!AMS2_FILE_ID) newRecordTab_(ss, '오모빌2', NEW_AMS2_GROUPS);
    // 새 파일에 원래 있던 빈 '시트1' 은 지움
    if (before.length === 1 && ss.getSheets().length > 1 && before[0].getLastRow() === 0) ss.deleteSheet(before[0]);
    props.setProperty('READY', '1');
  });
}

function newHeadTab_(ss, name, rows, widths) {
  if (ss.getSheetByName(name)) return;
  const sh = ss.insertSheet(name, ss.getSheets().length);
  sh.getRange(1, 1, rows.length, rows[0].length).setNumberFormat('@').setValues(rows);
  sh.getRange(1, 1, 1, rows[0].length).setFontWeight('bold').setBackground('#1c2b45').setFontColor('#ffffff');
  widths.forEach(function (w, i) { sh.setColumnWidth(i + 1, w); });
  sh.setFrozenRows(1);
}

function newRecordTab_(ss, name, groups) {
  if (ss.getSheetByName(name)) return;
  const sh = ss.insertSheet(name, ss.getSheets().length);
  let n = 0;
  groups.forEach(function (g) { n += g[2].length; });
  if (sh.getMaxColumns() < n) sh.insertColumnsAfter(sh.getMaxColumns(), n - sh.getMaxColumns());
  sh.getRange(3, 1, sh.getMaxRows() - 2, n).setNumberFormat('@').setFontSize(9).setHorizontalAlignment('center').setVerticalAlignment('middle');
  [1, 3].forEach(function (c) { sh.getRange(3, c, sh.getMaxRows() - 2, 1).setHorizontalAlignment('left'); });
  [1, 4].forEach(function (c) { sh.getRange(3, c, sh.getMaxRows() - 2, 1).setFontWeight('bold'); });
  sh.setColumnWidths(1, n, 100);
  NEW_WIDTHS.forEach(function (w, i) { sh.setColumnWidth(i + 1, w); });
  let c = 1;
  groups.forEach(function (g) {
    const w = g[2].length;
    sh.getRange(1, c).setValue(g[0]);
    sh.getRange(2, c, 1, w).setValues([g[2]]);
    if (w > 1) sh.getRange(1, c, 1, w).merge();
    sh.getRange(1, c, 2, w).setBackground('#' + g[1]).setFontColor('#ffffff').setFontWeight('bold')
      .setHorizontalAlignment('center').setVerticalAlignment('middle').setWrap(true);
    c += w;
  });
  sh.setFrozenRows(2);
  sh.setFrozenColumns(NEW_WIDTHS.length);
}
