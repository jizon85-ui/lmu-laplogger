/**
 * 빈 구글시트에 기록용 탭(LMU, 오모빌2, 이름 바꾸기, 트랙 목록)을 만듦. 앱이 처음 연결할 때 한 번 실행됨.
 * 이미 내용이 있는 탭은 건드리지 않음. 표 구조는 laplogger/sheet_format.py 와 같아야 함 (tests/test_logic.py 가 비교).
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

/**
 * READY: 없음 = 아직 준비가 안 끝남, '1' = 옛 코드가 남긴 표시(탭이 비어 있어도 남겼을 수 있어 한 번 다시 확인), '2' = 확인까지 끝남.
 * 도중에 실패하면 READY 를 남기지 않고, 다음 요청이 빈 탭이나 만들다 만 탭만 이어서 채움. 내용이 있는 칸은 바꾸거나 지우지 않음.
 */
function prepareSheet_(p) {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('READY') === '2') return;
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  if (!ss) throw new Error('구글시트 안에서 만든 코드가 아닙니다. 시트의 [확장 프로그램] → [Apps Script] 에 붙여 넣어 주세요');
  const problems = withLock_(function () {
    const ready = props.getProperty('READY');
    if (ready === '2') return [];
    const before = ss.getSheets();
    const bad = [];
    // game: 이 탭이 잘못됐을 때 막아야 할 기록. 빈칸이면 모두
    function tab(name, game, fill) {
      try {
        let sh = ss.getSheetByName(name);
        if (!sh && ready) return;  // 준비가 끝난 뒤 사용자가 지운 탭은 다시 만들지 않음
        if (!sh) sh = ss.insertSheet(name, ss.getSheets().length);
        if (!fill(sh)) return;
        SpreadsheetApp.flush();  // 미뤄 둔 쓰기의 오류가 여기서 나옴
        if (fill(sh, true)) throw new Error('쓴 내용이 시트에 남지 않았습니다');
      } catch (e) {
        const text = String(e && e.message || e);
        bad.push({ game: game, unclear: !!(e && e.unclear), text: e && e.unclear ? text
          : "시트 준비를 끝내지 못했습니다 ('" + name + "' 탭: " + text + '). 잠시 뒤 다시 연결하면 이어서 준비합니다' });
      }
    }
    tab(ALIAS_SHEET, '', function (sh, checkOnly) { return fillHeadTab_(sh, [NEW_ALIAS_HEAD], [130, 130, 300, 300], isAliasRow_, checkOnly); });
    tab(CT_TRACKS, '', function (sh, checkOnly) {
      return fillHeadTab_(sh, [NEW_TRACK_HEAD].concat(NEW_TRACKS.map(function (t, i) { return [t, t, NEW_TRACK_NOTES[i] || '']; })), [230, 330, 560], null, checkOnly);
    });
    tab('LMU', 'LMU', function (sh, checkOnly) { return fillRecordTab_(sh, 'LMU', NEW_LMU_GROUPS, checkOnly); });
    if (!AMS2_FILE_ID) tab('오모빌2', 'AMS2', function (sh, checkOnly) { return fillRecordTab_(sh, '오모빌2', NEW_AMS2_GROUPS, checkOnly); });
    if (bad.length) {
      // 안내대로 탭 이름을 바꾸면 새 탭을 만들 수 있게 함
      if (ready && bad.some(function (b) { return b.unclear; })) props.setProperty('READY', '');
      return bad;
    }
    // 새 파일에 원래 있던 빈 '시트1' 은 지움
    if (!ready && before.length === 1 && ss.getSheets().length > 1 && before[0].getLastRow() === 0) ss.deleteSheet(before[0]);
    SpreadsheetApp.flush();
    props.setProperty('READY', '2');
    return [];
  });
  // 연결 확인에는 모두 알리고, 기록 요청은 그 게임의 탭이 잘못됐을 때만 막음
  const game = p && p.game === 'AMS2' ? 'AMS2' : 'LMU';
  const mine = problems.filter(function (b) { return !b.game || !p || p.action === 'ping' || b.game === game; });
  if (mine.length) throw new Error(mine.map(function (b) { return b.text; }).join(' / '));
}

function fitTab_(sh, rows, cols) {
  if (sh.getMaxColumns() < cols) sh.insertColumnsAfter(sh.getMaxColumns(), cols - sh.getMaxColumns());
  if (sh.getMaxRows() < rows) sh.insertRowsAfter(sh.getMaxRows(), rows - sh.getMaxRows());
}

/** 제목 없이 비어 있던 '이름 바꾸기' 탭의 1행에 들어간 연결 줄인지 */
function isAliasRow_(r) {
  return ['LMU', 'AMS2'].indexOf(r[0]) >= 0 && ['서킷', '차량', REF_ALIAS_KIND].indexOf(r[1]) >= 0;
}

/** 제목이 없으면 채움. 채울 것이 있었으면 true (checkOnly 면 보기만 함). isData: 1행이 제목이 아니라 자료인지 */
function fillHeadTab_(sh, rows, widths, isData, checkOnly) {
  const w = rows[0].length;
  const empty = sh.getLastRow() === 0;
  if (!empty) {
    const cols = Math.min(w, sh.getMaxColumns());
    const first = sh.getRange(1, 1, 1, cols);
    const text = first.getDisplayValues()[0];
    const data = !!isData && isData(text);
    const blank = !text.some(String) && !first.getFormulas()[0].some(String);
    if (!data && !blank) return false;
    if (checkOnly) return true;
    if (data) sh.insertRowBefore(1);  // 자료는 한 줄 아래로 내려가고 그대로 남음
    rows = rows.slice(0, 1);
  }
  if (checkOnly) return true;
  fitTab_(sh, rows.length, w);
  sh.getRange(1, 1, 1, w).setFontWeight('bold').setBackground('#1c2b45').setFontColor('#ffffff');
  if (empty) widths.forEach(function (x, i) { sh.setColumnWidth(i + 1, x); });
  sh.setFrozenRows(1);
  // 글자는 마지막에 한 번에 씀: 글자가 있으면 앞의 일도 끝난 것
  sh.getRange(1, 1, rows.length, w).setNumberFormat('@').setValues(rows);
  return true;
}

/** 빈 탭이나 만들다 만 탭이면 제목을 채움. 채울 것이 있었으면 true (checkOnly 면 보기만 함). 알 수 없는 내용이면 오류 */
function fillRecordTab_(sh, name, groups, checkOnly) {
  const titles = [], heads = [];
  groups.forEach(function (g) { g[2].forEach(function (h, i) { titles.push(i ? '' : g[0]); heads.push(h); }); });
  const n = heads.length, lastRow = sh.getLastRow();
  if (lastRow > 0) {
    const lastCol = sh.getLastColumn();
    const top = sh.getRange(1, 1, 2, lastCol);
    const text = top.getDisplayValues();
    const has = text[1].map(function (h) { return String(h).trim(); });
    const usable = ['서킷', '차량', '베스트랩'].every(function (h) { return has.indexOf(h) >= 0; });
    // 만들다 만 탭: 기록이 없고, 적힌 글자가 모두 만들려던 제목과 같은 자리에 있음
    const ours = lastRow <= 2 && lastCol <= n && !top.getFormulas().some(function (r) { return r.some(String); })
      && [titles, heads].every(function (want, i) { return text[i].every(function (t, c) { return t === '' || t === want[c]; }); });
    const complete = ours && lastCol === n && text[0].every(function (t, c) { return t === titles[c]; }) && text[1].every(function (t, c) { return t === heads[c]; });
    // 틀 고정은 옛 코드가 맨 끝에 했고, 칸 수는 처음에 맞췄음. 이미 했거나 칸이 모자라면 사용자가 고친 표
    if (complete || (usable && (!ours || sh.getFrozenRows() > 0 || sh.getMaxColumns() < n))) return false;
    if (!ours) {
      const err = new Error("'" + name + "' 탭에 다른 내용이 있어 기록 칸을 만들지 않았습니다 (내용은 그대로 있습니다). "
        + '그 탭의 이름을 바꾼 뒤 다시 연결하면 새 탭을 만듭니다. 쓰던 기록 탭이면 2행에 서킷, 차량, 베스트랩 제목을 되돌려 주세요');
      err.unclear = true;
      throw err;
    }
  }
  if (checkOnly) return true;
  fitTab_(sh, 3, n);
  const body = sh.getMaxRows() - 2;
  sh.getRange(3, 1, body, n).setNumberFormat('@').setFontSize(9).setHorizontalAlignment('center').setVerticalAlignment('middle');
  [1, 3].forEach(function (c) { sh.getRange(3, c, body, 1).setHorizontalAlignment('left'); });
  [1, 4].forEach(function (c) { sh.getRange(3, c, body, 1).setFontWeight('bold'); });
  sh.setColumnWidths(1, n, 100);
  NEW_WIDTHS.forEach(function (w, i) { sh.setColumnWidth(i + 1, w); });
  let c = 1;
  groups.forEach(function (g) {
    const w = g[2].length;
    sh.getRange(1, c).setValue(g[0]);
    if (w > 1) sh.getRange(1, c, 1, w).merge();
    sh.getRange(1, c, 2, w).setBackground('#' + g[1]).setFontColor('#ffffff').setFontWeight('bold')
      .setHorizontalAlignment('center').setVerticalAlignment('middle').setWrap(true);
    c += w;
  });
  sh.setFrozenRows(2);
  sh.setFrozenColumns(NEW_WIDTHS.length);
  // 칸 제목은 마지막에 한 번에 씀: 제목이 있으면 앞의 일도 끝난 것
  sh.getRange(2, 1, 1, n).setValues([heads]);
  return true;
}
