// Checks server/Code.gs with small stand-ins for the Google services: node tests/test_server.js
const fs = require('fs'), path = require('path'), vm = require('vm');

let failed = 0;
function check(cond, msg) { console.log((cond ? 'ok - ' : 'FAIL - ') + msg); if (!cond) failed++; }

class Sheet {
  constructor(rows, maxRows) { this.g = rows.map((r) => r.slice()); this.max = maxRows || 1000; }
  getLastRow() { let n = this.g.length; while (n && this.g[n - 1].every((c) => c === '' || c == null)) n--; return n; }
  getLastColumn() { return Math.max(...this.g.map((r) => r.length)); }
  getMaxRows() { return this.max; }
  insertRowsAfter(_, n) { this.max += n; }
  insertRowAfter(r) { this.g.splice(r, 0, this.g[0].map(() => '')); this.max++; }
  appendRow(r) { this.g.splice(this.getLastRow(), 0, r.slice()); }
  getRange(r, c, h = 1, w = 1) {
    if (r + h - 1 > this.max) throw new Error('outside the sheet');
    const g = this.g;
    const get = () => Array.from({ length: h }, (_, i) => Array.from({ length: w }, (_, j) => ((g[r - 1 + i] || [])[c - 1 + j] ?? '')));
    const set = (vals) => vals.forEach((row, i) => row.forEach((v, j) => {
      while (g.length < r + i) g.push(g[0].map(() => ''));
      g[r - 1 + i][c - 1 + j] = v;
    }));
    const range = {
      getValues: get, getDisplayValues: () => get().map((x) => x.map(String)),
      setValues: (v) => { set(v); return range; }, setValue: (v) => { set([[v]]); return range; },
      getBackgrounds: () => get().map((x) => x.map(() => '#7f6000')), createFilter: () => { this.filter = [r, c, h, w].join(); },
      setNumberFormat: () => range, setBorder: () => range, clearContent: () => { set(get().map((x) => x.map(() => ''))); return range; },
    };
    ['setFontSize', 'setFontWeight', 'setFontColor', 'setBackgrounds', 'setHorizontalAlignment', 'setVerticalAlignment', 'setWrap'].forEach((k) => { range[k] = () => range; });
    return range;
  }
  getParent() { return this.parent; }
  getFilter() { return this.filter || null; }
  getMaxColumns() { return 99; }
}
['setColumnWidth', 'setColumnWidths', 'setFrozenRows', 'setFrozenColumns'].forEach((k) => { Sheet.prototype[k] = function () {}; });

function server({ lmu, ams2, alias, secret = '__SECRET__', props = { SECRET: 'pw' }, csvOk = true } = {}) {
  const head = [['', '', '', '', '', '', '', '타이어', '내 칸'], ['서킷', '클래스', '차량', '베스트랩', '등급', '기록일시', '세션', '공기압 앞', '메모']];
  const tabs = {
    LMU: new Sheet(head.concat(lmu || []), lmu && lmu.max),
    '이름 바꾸기': new Sheet([['게임', '종류', '게임 속 이름', '시트에 쓸 이름']].concat(alias || [])),
  };
  const other = { 오모빌2: new Sheet(head.concat(ams2 || [])) };
  const file = (t) => ({ getSheetByName: (n) => { if (t[n]) t[n].parent = file(t); return t[n] || null; }, getSheets: () => Object.values(t),
    insertSheet: (n) => { const x = new Sheet([[]]); x.getLastColumn = () => Math.max(0, ...x.g.map((y) => y.length)); return (t[n] = x); }, getName: () => 'f', getUrl: () => 'https://x' });
  const cache = {}, stats = { fetches: 0, locks: 0 };
  const w = (s) => s.split(',');
  const csv = [w(',,,,L M G T 3'), w(',Track,Patch,Class avgW,~100%')]
    .concat([['Bahrain (wec)', '1:58.86'], ['Bahrain (outer)', '1:12.33'], ['Circuit de la Sarthe', '3:54.55'], ['Circuit de la Sarthe (straight)', '3:39.29'],
      ['COTA', '2:06.01'], ['COTA (national)', '1:30.43'], ['Fuji (chicane)', '1:40.12'], ['Fuji (classic)', '1:36.21'], ['Interlagos', '1:33.69'],
      ['Monza', '1:48.81'], ['Monza (curvagrande)', '1:39.18'], ['Portimao', '1:43.55'], ['Qatar', '1:54.41'], ['Qatar (short)', '1:09.00'],
      ['Paul Ricard', '2:03.58'], ['Paul Ricard (1A)', '1:50.43'], ['Paul Ricard (1A v2 short)', '1:46.12'], ['Silverstone (GP)', '1:58.23'],
      ['Silverstone (National)', '0:53.02'], ['Silverstone (International)', '1:01.19'], ['Sebring', '2:00.30'], ['Sebring (school)', '1:02.82'], ['Spa', '2:17.65']]
      .map(([t, l]) => [t + 'LMGT3', t, '1.4+', '', l]));
  const ctx = {
    console: { log() {}, warn() {} },
    SpreadsheetApp: { getActiveSpreadsheet: () => file(tabs), openById: () => file(other), flush() {}, BorderStyle: { SOLID_MEDIUM: 1 } },
    PropertiesService: { getScriptProperties: () => ({ getProperty: (k) => props[k] ?? null, setProperty: (k, v) => { props[k] = v; } }) },
    LockService: { getScriptLock: () => ({ tryLock: () => { stats.locks++; return true; }, releaseLock() {} }) },
    CacheService: { getScriptCache: () => ({ get: (k) => cache[k] ?? null, put: (k, v) => { cache[k] = v; }, remove: (k) => { delete cache[k]; } }) },
    UrlFetchApp: { fetch: () => { stats.fetches++; return { getResponseCode: () => (csvOk ? 200 : 500), getContentText: () => '' }; } },
    Utilities: { parseCsv: () => csv, formatDate: () => 'now' }, Session: { getScriptTimeZone: () => 'Asia/Seoul' },
    ContentService: { createTextOutput: (t) => ({ setMimeType: () => t }), MimeType: { JSON: 1 } },
    setupLapTabs() {},
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'server', 'Code.gs'), 'utf8').replace("SECRET = '__SECRET__'", `SECRET = '${secret}'`), ctx);
  const post = (p) => JSON.parse(ctx.doPost({ postData: { contents: JSON.stringify(Object.assign({ secret: 'pw' }, p)) } }));
  return { ctx, tabs, other, props, cache, stats, post };
}
const rec = (o) => Object.assign({ action: 'record', game: 'LMU', circuit: 'Fuji Speedway', car: 'BMW M4 LMGT3', cls: 'GT3', lap: 101.5, time: 't2', fields: {} }, o);
const row = (circuit, car, lap, extra) => Object.assign([circuit, 'LMGT3', car, lap, 'D2', 't1', '', '190', 'my note'], extra);

// --- password
let s = server({ secret: 'pw', props: {} });
check(s.post({ action: 'ping' }).version === 6 && s.props.SECRET === 'pw', 'password in the code is remembered');
check(server().post({ action: 'ping' }).ok, 'pasted code without a password uses the remembered one');
check(!server({ props: {} }).post({ action: 'ping', secret: '__SECRET__' }).ok, 'unset password refuses everyone');
check(!server().post({ action: 'ping', secret: 'no' }).ok, 'wrong password refused');

// --- saving
s = server({ lmu: [row('Fuji Speedway', 'BMW M4', '1:42.000')] });
let r = s.post(rec({ fields: {}, known: ['공기압 앞'] }));
check(r.updated && r.car === 'BMW M4' && s.tabs.LMU.g[2][3] === '1:41.500' && r.grade === 'D2', 'faster lap replaces the row, short car name still links');
check(s.tabs.LMU.g[2][7] === '' && s.tabs.LMU.g[2][8] === 'my note', 'old setup value cleared, own notes column kept');
r = s.post(rec({ lap: 101.6 }));
check(!r.updated && !r.held && r.prev === 101.5, 'slower lap leaves the row');
s = server({ lmu: [row('Fuji Speedway', 'BMW M4', '1:42.000')] });
s.post(rec({}));
check(s.tabs.LMU.g[2][8] === '', 'an older app (no column list) behaves as before');
s = server({ lmu: [row('Fuji Speedway', 'BMW M4', '약 1분 38')] });
r = s.post(rec({}));
check(r.ok && r.held && !r.updated && /읽을 수 없어/.test(r.note) && s.tabs.LMU.g[2][3] === '약 1분 38', 'unreadable record is not overwritten, and the app is told to hold the lap');
s.tabs.LMU.g[2][3] = '1:42.000';
r = s.post(rec({}));
check(r.updated && !r.held && s.tabs.LMU.g[2][3] === '1:41.500', 'the same lap is saved once the record is readable again');
const full = [row('Fuji Speedway', 'BMW M4', '1:42.000')]; full.max = 3;
s = server({ lmu: full });
check(s.post(rec({ circuit: 'Sebring International Raceway' })).updated, 'new circuit when the sheet has no empty rows');
s = server({ lmu: [row('Fuji Speedway', 'BMW M4', '1:42.000'), row('Spa', 'BMW M4', '2:20.000')] });
r = s.post(rec({ car: 'Ferrari 296 LMGT3' }));
check(r.newCar && s.tabs.LMU.g[3][2] === 'Ferrari 296 LMGT3' && s.tabs.LMU.g[4][0] === 'Spa', 'new car goes under its circuit');

// --- history of the records
{
  const past = (x, n = 'LMU 이력') => x.tabs[n] ? x.tabs[n].g.slice(0, x.tabs[n].getLastRow()).map((l) => l.map(String)) : [];
  const known = ['타이어|공기압 앞'];
  let x = server({ lmu: [row('Fuji Speedway', 'BMW M4', '1:42.000')] });
  x.post(rec({ lap: 103, known }));
  check(!x.tabs['LMU 이력'], 'a slower lap leaves no history');
  x.post(rec({ fields: { '공기압 앞': '200' }, known }));
  let h = past(x);
  check(h[0].join() === '이력,,,,,,,,타이어' && h[1].join() === '기록일시,서킷,클래스,차량,랩타임,단축(초),등급,세션,공기압 앞', 'the history tab is made, without own note columns');
  check(h.length === 4 && h[2].join() === 't1,Fuji Speedway,LMGT3,BMW M4,1:42.000,,D2,,190' && h[3].join() === 't2,Fuji Speedway,LMGT3,BMW M4,1:41.500,0.500,D2,,200', 'the replaced record is kept with its setup, then the new one');
  x.post(rec({ lap: 101, time: 't3', known }));
  h = past(x);
  check(h.length === 5 && h[4].slice(0, 6).join() === 't3,Fuji Speedway,LMGT3,BMW M4,1:41.000,0.500', 'the next one adds one row');
  x.tabs.LMU.g[2][3] = '1:42.000';  // as if the record row had not been written
  x.post(rec({ lap: 101, time: 't3', known }));
  check(past(x).length === 5, 'a lap sent again is not listed twice');
  x.post(rec({ car: 'Ferrari 296 LMGT3', lap: 102, known }));
  check(past(x).length === 6 && past(x)[5][3] === 'Ferrari 296 LMGT3' && past(x)[5][5] === '', 'a first lap is listed too');
  x.tabs['LMU 이력'].max = 6;
  check(x.post(rec({ lap: 100.5, known })).updated && past(x).length === 7, 'a full history grows');
  x.tabs['LMU 이력'] = new Sheet([['내 메모'], ['x']]);
  check(x.post(rec({ lap: 100.4, known })).updated && x.tabs.LMU.g[2][3] === '1:40.400' && past(x).length === 2, 'another table under that name is left alone and the lap is still saved');
  x = server({ ams2: [row('Spa', 'F-Trainer', '1:42.000')] });
  x.post(rec({ game: 'AMS2', circuit: 'Spa', car: 'F-Trainer' }));
  x.tabs = x.other;
  check(past(x, '오모빌2 이력').length === 4, 'AMS2 history goes into the AMS2 file');
}

// --- setup values for the app window
{
  const heads = ['서킷', '클래스', '차량', '베스트랩', '등급', '기록일시', '세션', 'TC', 'TC Slip', 'TC Cut', 'ABS', '브레이크 바이어스(앞%)', '밸런스', 'TC', 'TC Cut', 'TC Slip', 'ABS'];
  const line = (...v) => ['Spa', 'LMGT3', 'BMW M4', '2:20.000', '', '', ''].concat(v);
  const ask = (l, p) => { const x = server(); x.tabs.LMU = new Sheet([heads.map(() => ''), heads, l]); return x.post(Object.assign({ action: 'best', game: 'LMU', circuit: 'Spa', car: 'BMW M4', cls: 'GT3' }, p)); };
  const live = line('4', '2', '3', '0', '49', '51.0:49.0', '9', '9', '9', '9');
  const want = JSON.stringify({ Bias: '49.0 : 51.0', TC: '4', 'TC Cut': '3', 'TC Slip': '2', ABS: '0' });
  check(JSON.stringify(ask(live).setup) === want, 'the best lap comes with its setup');
  check(JSON.stringify(ask(live, { action: 'record', lap: 150 }).setup) === want, 'also when a slower lap is refused');
  check(JSON.stringify(ask(line('', '', '', '', '', '51.0:49.0', '5', '6', '7', '8')).setup) === JSON.stringify({ Bias: '51.0:49.0', TC: '5', 'TC Cut': '6', 'TC Slip': '7', ABS: '8' }), 'garage values fill in for empty ones');
  check(ask(live, { car: 'Ferrari 296 LMGT3' }).setup === null, 'no record, no setup');
}

// --- names that must stay apart
const split = (game, field, have, came) => {
  const base = row('Fuji Speedway', 'BMW M4', '1:42.000'); base[field === 'car' ? 2 : 0] = have;
  const x = server(game === 'AMS2' ? { ams2: [base] } : { lmu: [base] });
  return x.post(rec({ game, [field]: came, lap: 60 }))[field] === came;
};
check(split('LMU', 'circuit', 'Fuji Speedway', 'Fuji Speedway Classic'), 'Fuji Classic is not saved over Fuji');
check(split('LMU', 'circuit', 'Circuit of the Americas', 'Circuit of the Americas National'), 'COTA National is not COTA');
check(split('AMS2', 'circuit', 'Nurburgring (Nordschleife)', 'Nurburgring (Nordschleife 24h 2025)'), 'Nordschleife 24h is not Nordschleife');
check(split('AMS2', 'car', 'McLaren 720S GT3', 'McLaren 720S GT3 Evo'), 'AMS2 Evo is another car');
check(split('AMS2', 'car', 'Mercedes-AMG GT3', 'Mercedes-AMG GT4'), 'GT4 is not GT3');
check(split('AMS2', 'car', 'Aston Martin Vantage GTE', 'Aston Martin Vantage GT3'), 'GTE is not GT3');
check(split('AMS2', 'car', 'Formula Trainer', 'Formula Trainer Advanced') && split('AMS2', 'car', 'Formula Trainer Advanced', 'Formula Trainer'), 'AMS2 names with the same start stay apart, both ways');
check(split('AMS2', 'circuit', 'Interlagos', 'Interlagos (Grand Prix)'), 'also for circuits');
check(split('AMS2', 'circuit', 'Autodromo Nelson Piquet (Grand Prix A)', 'Autodromo Nelson Piquet (Grand Prix B)'), 'one letter apart is not a typo in AMS2');
s = server({ ams2: [row('인터라고스 (GP)', 'Formula Trainer', '1:42.000')] });
check(s.post(rec({ game: 'AMS2', circuit: 'Interlagos (GP)', circuitAlt: '인터라고스 (gp)', car: 'formula trainer' })).updated, 'AMS2 still links the same name in either language');
s = server({ ams2: [row('Spa', 'F-Trainer', '1:42.000')], alias: [['AMS2', '차량', 'Formula Trainer', 'F-Trainer']] });
check(s.post(rec({ game: 'AMS2', circuit: 'Spa', car: 'Formula Trainer' })).car === 'F-Trainer', 'AMS2 alias tab still works');
check(!split('LMU', 'circuit', 'Autodromo Jose Carlos Pace', 'Autódromo José Carlos Pace'), 'accents are ignored');
s = server({ lmu: [row('Fuji Speedway', 'BMW M4', '1:42.000')], alias: [['LMU', '서킷', 'Fuji Speedway Classic', 'Fuji Speedway']] });
check(s.post(rec({ circuit: 'Fuji Speedway Classic' })).circuit === 'Fuji Speedway', 'a line in the alias tab wins');

// --- reference laps
const G = server();
const refs = { 'Fuji Speedway': 100.12, 'Fuji Speedway Classic': 96.21, 'Bahrain International Circuit': 118.86, 'Bahrain Outer Circuit': 72.33,
  'Circuit de la Sarthe': 234.55, 'Circuit de la Sarthe Mulsanne': 219.29, 'Circuit of the Americas': 126.01, 'Circuit of the Americas National': 90.43,
  'Autodromo Nazionale Monza': 108.81, 'Monza Curva Grande Circuit': 99.18, 'Autódromo José Carlos Pace': 93.69, 'Algarve International Circuit': 103.55,
  'Lusail International Circuit': 114.41, 'Lusail Short Circuit': 69, 'Silverstone Circuit': 118.23, 'Silverstone International Circuit': 61.19,
  'Circuit de Spa-Francorchamps': 137.65, 'Sebring School Circuit': 62.82, 'Circuit Paul Ricard': 123.58, 'Paul Ricard 1A V2 Short': 106.12 };
Object.keys(refs).forEach((c) => {
  const got = G.post({ action: 'best', game: 'LMU', circuit: c, car: 'x', cls: 'GT3' }).ref;
  check(Math.abs(got - refs[c]) < 1e-6, `reference lap for ${c}` + (Math.abs(got - refs[c]) < 1e-6 ? '' : ` (got ${got})`));
});
check(G.stats.fetches === 1 && G.stats.locks === 0, 'reference sheet is cached, reading needs no lock');
G.post({ action: 'best', game: 'LMU', circuit: 'Moon Base', car: 'x', cls: 'GT3' });
G.post({ action: 'best', game: 'LMU', circuit: 'Moon Base', car: 'x', cls: 'GT3' });
check(G.tabs['이름 바꾸기'].g.filter((x) => x[2] === 'Moon Base').length === 1, 'unknown circuit asks to be linked, once');
s = server({ csvOk: false });
r = s.post({ action: 'best', game: 'LMU', circuit: 'Spa', car: 'x', cls: 'GT3' });
s.post({ action: 'best', game: 'LMU', circuit: 'Spa', car: 'x', cls: 'GT3' });
check(r.ok && r.ref === null && s.stats.fetches === 1, 'reference sheet down: still answers, waits before asking again');

// --- lap text
const T = { '1:38.500': 98.5, '1:38,5': 98.5, '1.38.500': 98.5, "1'38\"500": 98.5, "1'38.500": 98.5, '98.5': 98.5, '0:52.75': 52.75, '-': null, '': null };
Object.keys(T).forEach((k) => check(G.ctx.toSec_(k) === T[k], `lap text ${JSON.stringify(k)}`));
check(G.ctx.lapOf_({ values: [vm.runInContext('new Date(1899, 11, 30, 0, 9, 9)', G.ctx)], disp: ['1:38.500'] }, 0) === 98.5, 'time cells use what is shown');

// --- circuits of the track list
s = server();
s.tabs['트랙 목록'] = new Sheet([['a', 'b'], ['Fuji (chicane)', 'Fuji(wec)'], ['Fuji (classic)', 'Fuji(classic)'], ['Monza', 'Monza'], ['Spa', 'Spa'], ['Bahrain (wec)', 'Bahrain']]);
const listed = (c) => s.post({ action: 'best', game: 'LMU', circuit: c, car: 'x', cls: 'GT3' }).circuit;
check(listed('Fuji Speedway') === 'Fuji(wec)' && listed('Fuji Speedway Classic') === 'Fuji(classic)' && listed('Bahrain International Circuit') === 'Bahrain', 'a new circuit gets its name from the track list');
check(listed('Monza Curva Grande Circuit') === 'Monza Curva Grande Circuit' && listed('Moon Base') === 'Moon Base', 'a layout or circuit that is not listed keeps its own name');

// --- the code given to other people, in an empty sheet of their own
{
  const code = fs.readFileSync(path.join(__dirname, '..', 'assets', 'sheet', 'sheet_code.gs'), 'utf8');
  check(!/1IQQx|1kg8|McLaren|개인용|mergeLmuCars|finishAms2Move/.test(code), 'nothing personal in the code for other people');
  const calls = () => new Proxy(function () {}, { get: (t, k, me) => (k === Symbol.toPrimitive ? () => '' : () => me) });
  class Tab extends Sheet {
    constructor(name) { super([[]]); this.name = name; this.cols = 26; }
    getName() { return this.name; }
    getLastColumn() { return Math.max(0, ...this.g.map((x) => x.length)); }
    getMaxColumns() { return this.cols; }
    insertColumnsAfter(_, n) { this.cols += n; }
    getRange(r, c, h = 1, w = 1) {
      if (c + w - 1 > this.cols) throw new Error('outside the columns');
      const base = super.getRange(r, c, h, w);
      return new Proxy(base, { get: (t, k, me) => (k in t ? (/^get/.test(k) ? t[k] : (...a) => { t[k](...a); return me; }) : k === 'then' ? undefined : (...a) => {
        if (k === 'setFormula') base.setValue(a[0]);
        return me;
      }) });
    }
  }
  ['setColumnWidth', 'setColumnWidths', 'setFrozenRows', 'setFrozenColumns', 'setRowHeight', 'setRowHeightsForced', 'setConditionalFormatRules', 'setTabColor']
    .forEach((k) => { Tab.prototype[k] = function () {}; });
  const book = [new Tab('시트1')], props = {};
  const ss = {
    getSheets: () => book.slice(), getSheetByName: (n) => book.find((t) => t.name === n) || null, getName: () => 'mine', getUrl: () => 'https://mine',
    insertSheet: (n, at) => { const t = new Tab(n); book.splice(at, 0, t); return t; }, deleteSheet: (t) => book.splice(book.indexOf(t), 1), setActiveSheet() {},
  };
  const base = server().ctx;
  const ctx = Object.assign({}, { console: base.console, LockService: base.LockService, CacheService: base.CacheService, UrlFetchApp: base.UrlFetchApp,
    Utilities: base.Utilities, Session: base.Session, ContentService: base.ContentService, Logger: { log() {} },
    PropertiesService: { getScriptProperties: () => ({ getProperty: (k) => props[k] ?? null, setProperty: (k, v) => { props[k] = v; } }) },
    SpreadsheetApp: { getActiveSpreadsheet: () => ss, getActive: () => ss, openById: () => { throw new Error('opened another file'); }, flush() {},
      BorderStyle: {}, newConditionalFormatRule: calls() } });
  vm.createContext(ctx);
  vm.runInContext(code.replace("SECRET = '__SECRET__'", 'SECRET = "mine"'), ctx);
  const post = (p) => JSON.parse(ctx.doPost({ postData: { contents: JSON.stringify(Object.assign({ secret: 'mine' }, p)) } }));
  check(!post({ action: 'ping', secret: 'no' }).ok && book.length === 1, 'a stranger cannot start it');
  let a = post({ action: 'ping' });
  check(a.ok && a.ams2 === 'mine' && book.map((t) => t.name).join() === '이름 바꾸기,트랙 목록,LMU,오모빌2', 'the first connection makes the tabs' + (a.ok ? '' : ': ' + a.error));
  a = post(rec({ fields: { '전자장비(차고)|TC': '5', '주행 중(휠 조작)|TC': '4' } }));
  const lmu = ss.getSheetByName('LMU').g;
  check(a.updated && a.newCar && a.grade === 'D2' && lmu[2][0] === 'Fuji (chicane)' && lmu[2][7] === '4' && lmu[2][29] === '5', 'and laps are saved in them' + (a.ok ? '' : ': ' + a.error));
  check(book[0].name === 'BMW M4 LMGT3' && /^=IFERROR\(LET/.test(book[0].g[2][0]), 'the car gets its own tab');
  a = post(rec({ game: 'AMS2', circuit: 'Spa', car: 'Formula Trainer' }));
  check(a.updated && ss.getSheetByName('오모빌2').g[2][2] === 'Formula Trainer', 'AMS2 laps stay in the same file');
  book.splice(book.findIndex((t) => t.name === '오모빌2'), 1);
  post({ action: 'ping' });
  check(!ss.getSheetByName('오모빌2'), 'tabs are made only once');
}

// --- a first setup that stops halfway, and sheets the older code left unfinished (issue #87)
{
  const code = fs.readFileSync(path.join(__dirname, '..', 'assets', 'sheet', 'sheet_code.gs'), 'utf8');
  const NAMES = '이름 바꾸기,트랙 목록,LMU,오모빌2';
  /** A pretend Google sheet that counts writes. fail = (tab, method, nth write overall) => true to break that call */
  function world({ ready, ams2File = '', tabs = {}, first = '시트1' } = {}) {
    const w = { writes: 0, inserted: [], deleted: [], fail: null, locked: false, lockFree: true, log: [], onLock: null, props: { SECRET: 'mine' } };
    if (ready) w.props.READY = ready;
    const wrote = (tab, what) => {
      if (!w.locked) throw new Error('write without the lock: ' + what);
      w.writes++;
      w.log.push(tab + '.' + what);
      if (w.fail && w.fail(tab, what, w.writes)) throw new Error('서비스 오류');
    };
    class T {
      constructor(name, rows = []) { this.name = name; this.cells = {}; this.cols = Math.max(26, ...rows.map((r) => r.length)); this.rows = 1000; this.frozen = 0; this.merges = [];
        rows.forEach((r, i) => r.forEach((v, j) => { if (v !== '') this.cells[`${i + 1},${j + 1}`] = v; })); }
      used(k) { return Math.max(0, ...Object.keys(this.cells).map((x) => +x.split(',')[k])); }
      getName() { return this.name; }
      getLastRow() { return this.used(0); }
      getLastColumn() { return this.used(1); }
      getMaxColumns() { return this.cols; }
      getMaxRows() { return this.rows; }
      getParent() { return ss; }
      getFilter() { return this.filter || null; }
      getFrozenRows() { return this.frozen; }
      setFrozenRows(n) { wrote(this.name, 'setFrozenRows'); this.frozen = n; }
      insertColumnsAfter(_, n) { wrote(this.name, 'insertColumnsAfter'); this.cols += n; }
      insertRowsAfter(_, n) { wrote(this.name, 'insertRowsAfter'); this.rows += n; }
      insertRowBefore(at) {
        wrote(this.name, 'insertRowBefore');
        const next = {};
        Object.keys(this.cells).forEach((k) => { const [r, c] = k.split(',').map(Number); next[`${r >= at ? r + 1 : r},${c}`] = this.cells[k]; });
        this.cells = next; this.rows++;
      }
      appendRow(v) { wrote(this.name, 'appendRow'); const r = this.getLastRow() + 1; v.forEach((x, j) => { if (x !== '') this.cells[`${r},${j + 1}`] = x; }); }
      text(r, n) { return Array.from({ length: n }, (_, j) => String(this.cells[`${r},${j + 1}`] ?? '')); }
      getRange(r, c, h = 1, width = 1) {
        if (!(r > 0 && c > 0 && h > 0 && width > 0) || r + h - 1 > this.rows || c + width - 1 > this.cols) throw new Error('outside the sheet');
        const read = (f) => Array.from({ length: h }, (_, i) => Array.from({ length: width }, (_, j) => f(this.cells[`${r + i},${c + j}`] ?? '')));
        const formula = (v) => typeof v === 'string' && v[0] === '=';
        const put = (vals) => vals.forEach((row, i) => row.forEach((v, j) => { if (v === '') delete this.cells[`${r + i},${c + j}`]; else this.cells[`${r + i},${c + j}`] = v; }));
        const range = {
          getValues: () => read((v) => (formula(v) ? '' : v)), getDisplayValues: () => read((v) => (formula(v) ? '' : String(v))),
          getFormulas: () => read((v) => (formula(v) ? v : '')),
          setValues: (v) => { wrote(this.name, 'setValues'); if (v.length !== h || v.some((x) => x.length !== width)) throw new Error('size'); put(v); return range; },
          setValue: (v) => { wrote(this.name, 'setValue'); put([[v]]); return range; },
          clearContent: () => { wrote(this.name, 'clearContent'); put(read(() => '')); return range; },
          getBackgrounds: () => read(() => '#1f3864'), createFilter: () => { wrote(this.name, 'createFilter'); this.filter = {}; },
          merge: () => { wrote(this.name, 'merge'); this.merges.push(`${r},${c},${h},${width}`); return range; },
        };
        ['setNumberFormat', 'setFontSize', 'setFontWeight', 'setFontColor', 'setBackground', 'setBackgrounds', 'setHorizontalAlignment', 'setVerticalAlignment', 'setWrap', 'setBorder']
          .forEach((k) => { range[k] = () => { wrote(this.name, k); return range; }; });
        return range;
      }
    }
    ['setColumnWidth', 'setColumnWidths', 'setFrozenColumns'].forEach((k) => { T.prototype[k] = function () { wrote(this.name, k); }; });
    w.T = T;
    w.book = [new T(first)].concat(Object.keys(tabs).map((n) => new T(n, tabs[n])));
    w.tab = (n) => w.book.find((t) => t.name === n) || null;
    const ss = {
      getSheets: () => w.book.slice(), getSheetByName: w.tab, getName: () => 'mine', getUrl: () => 'https://mine',
      insertSheet: (n, at) => { if (w.tab(n)) throw new Error('같은 이름의 탭'); const t = new T(n); w.book.splice(at, 0, t); w.inserted.push(n); wrote(n, 'insertSheet'); return t; },
      deleteSheet: (t) => { wrote(t.name, 'deleteSheet'); w.book.splice(w.book.indexOf(t), 1); w.deleted.push(t.name); },
    };
    const base = server().ctx;
    w.opened = 0;
    const ctx = Object.assign({}, { console: base.console, CacheService: base.CacheService, UrlFetchApp: base.UrlFetchApp, Utilities: base.Utilities,
      Session: base.Session, ContentService: base.ContentService, Logger: { log() {} },
      LockService: { getScriptLock: () => ({
        tryLock: () => { if (!w.lockFree || w.locked) return false; if (w.onLock) { const f = w.onLock; w.onLock = null; f(); } w.locked = true; return true; },
        releaseLock: () => { w.locked = false; } }) },
      PropertiesService: { getScriptProperties: () => ({ getProperty: (k) => w.props[k] ?? null, setProperty: (k, v) => { w.props[k] = v; } }) },
      SpreadsheetApp: { getActiveSpreadsheet: () => ss, getActive: () => ss, flush: () => { if (w.fail && w.fail('', 'flush', w.writes)) throw new Error('flush 오류'); },
        openById: () => { w.opened++; return { getName: () => 'other', getSheetByName: () => null }; }, BorderStyle: {} } });
    vm.createContext(ctx);
    vm.runInContext(code.replace("SECRET = '__SECRET__'", 'SECRET = "mine"').replace("const AMS2_FILE_ID = '';", `const AMS2_FILE_ID = '${ams2File}';`), ctx);
    ctx.setupLapTabs = () => {};
    w.post = (p) => JSON.parse(ctx.doPost({ postData: { contents: JSON.stringify(Object.assign({ secret: 'mine' }, p)) } }));
    w.ping = () => w.post({ action: 'ping' });
    w.lap = (o) => w.post(rec(o));
    w.shape = () => JSON.stringify(w.book.map((t) => [t.name, t.cells, t.frozen, t.cols]));
    return w;
  }
  const js = (name) => vm.runInNewContext(code.match(new RegExp(`^const ${name} = ([\\s\\S]*?^\\]);`, 'm'))[1]);
  const rowsOf = (groups) => [groups.flatMap((g) => g[2].map((_, i) => (i ? '' : g[0]))), groups.flatMap((g) => g[2])];
  const LMU = rowsOf(js('NEW_LMU_GROUPS')), AMS2 = rowsOf(js('NEW_AMS2_GROUPS'));
  const whole = (w, n, want) => [0, 1].every((i) => w.tab(n).text(i + 1, want[i].length).join('|') === want[i].join('|'));
  const good = (w) => whole(w, 'LMU', LMU) && whole(w, '오모빌2', AMS2) && w.tab('이름 바꾸기').text(1, 1)[0] === '게임 (LMU / AMS2)' && w.tab('트랙 목록').getLastRow() === 37;

  let w = world(), a = w.ping();
  const fresh = w.writes, clean = w.shape();
  check(a.ok && good(w) && w.props.READY === '2' && w.book.map((t) => t.name).join() === NAMES, 'a clean first setup is finished and marked');
  for (let i = 0; i < 3; i++) w.ping();
  check(w.writes === fresh && w.shape() === clean, 'asking again changes nothing');
  delete w.props.READY; w.ping();
  check(w.writes === fresh && w.shape() === clean && w.props.READY === '2', 'even when the mark is lost, finished tabs are not written again');

  w = world(); w.lap({ fields: { '전자장비(차고)|TC': '5' } }); w.lap({ lap: 101, time: 't3' });
  const hist = w.tab('LMU 이력');
  check(hist && hist.getLastRow() === 4 && hist.text(1, 9)[8] === '주행 중(휠 조작)' && hist.text(2, 62).every(String) && hist.text(3, 62).includes('5') && hist.text(4, 6).join() === 't3,Fuji (chicane),GT3,BMW M4 LMGT3,1:41.000,0.500' && hist.filter,
    'a new sheet gets its history with every setup column');

  // the reported case: the tab is made, then its first write fails
  [['LMU', 'setNumberFormat'], ['LMU', 'setValues'], ['오모빌2', 'setNumberFormat'], ['이름 바꾸기', 'setValues'], ['트랙 목록', 'setValues']].forEach(([tab, what]) => {
    w = world();
    w.fail = (t, k) => t === tab && k === what;
    a = w.ping();
    const said = !a.ok && a.error.includes(tab) && /이어서/.test(a.error) && !w.props.READY;
    w.fail = null;
    check(said && w.ping().ok && good(w) && w.props.READY === '2' && w.inserted.length === 4, `${tab}: ${what} fails, the app is told, the next try finishes it`);
  });
  // every single write, one after another
  let stuck = 0, marked = 0;
  for (let n = 1; n <= fresh; n++) {
    w = world();
    let hit = false;
    w.fail = (t, k, i) => !hit && k !== 'flush' && i === n && (hit = true);
    if (w.ping().ok || w.props.READY) marked++;
    if (!w.ping().ok || !good(w) || w.props.READY !== '2' || !w.lap({}).updated) stuck++;
  }
  check(stuck === 0 && marked === 0, `a failure at any of the ${fresh} writes can be resumed` + (stuck || marked ? ` (${stuck} stuck, ${marked} marked early)` : ''));
  w = world(); w.fail = (t, k) => k === 'flush';
  a = w.ping();
  check(!a.ok && !w.props.READY && !w.locked, 'a failed flush leaves no mark and no lock');
  w.fail = null;
  check(w.ping().ok && good(w), 'and the next try succeeds');

  // marked as ready by the older code although tabs are unfinished
  w = world({ ready: '1', tabs: { '이름 바꾸기': [], '트랙 목록': [], LMU: [], 오모빌2: [] } });
  check(w.ping().ok && good(w) && w.props.READY === '2' && !w.inserted.length && !w.deleted.length, 'empty tabs behind an old mark are filled in place');
  w = world({ ready: '1', tabs: { '이름 바꾸기': [['LMU', '기준 서킷', 'Moon Base', 'Spa'], ['LMU', '차량', 'a', 'b', '내 메모']], LMU } });
  w.tab('LMU').cols = LMU[0].length;
  w.ping();
  check(w.tab('이름 바꾸기').text(1, 1)[0] === '게임 (LMU / AMS2)' && w.tab('이름 바꾸기').text(2, 4).join() === 'LMU,기준 서킷,Moon Base,Spa' && w.tab('이름 바꾸기').text(3, 5).join() === 'LMU,차량,a,b,내 메모',
    'links written where the title was missing move down one row, unchanged');
  let bad = 0;
  for (let g = 1; g < 12; g++) {
    const cols = js('NEW_LMU_GROUPS').slice(0, g).reduce((n, x) => n + x[2].length, 0);
    [[LMU[0].slice(0, cols), LMU[1].slice(0, cols)], [LMU[0].slice(0, cols + 1), LMU[1].slice(0, cols)]].forEach((part) => {
      w = world({ ready: '1', tabs: { LMU: part } });
      w.tab('LMU').cols = LMU[0].length;
      if (!w.ping().ok || !whole(w, 'LMU', LMU)) bad++;
    });
  }
  check(bad === 0, 'an old LMU tab that stopped after any group is completed');

  // nothing of the user's is touched
  const own = { '이름 바꾸기': [['게임', '종류', '게임 이름', '내 이름'], ['LMU', '차량', 'x', 'y', '메모']], '트랙 목록': [['트랙', '이름'], ['Spa', '스파']],
    LMU: [LMU[0].concat('내 칸'), LMU[1].concat('메모'), ['Spa', 'LMGT3', 'BMW M4', '2:20.000']], 오모빌2: [['기록'], ['서킷', '차량', '베스트랩', '내 칸']] };
  [undefined, '1'].forEach((ready) => {
    w = world({ ready, tabs: own });
    w.book.forEach((t) => { t.cols = 80; });
    const was = w.shape();
    check(w.ping().ok && w.shape() === was && w.writes === 0 && w.props.READY === '2', `records, own links, tracks, notes and columns stay as they are (${ready ? 'old mark' : 'no mark'})`);
  });
  const some = LMU.map((r) => r.slice(0, 7));
  w = world({ ready: '1', tabs: { LMU: some.concat([['Spa', 'LMGT3', 'BMW M4', '2:20.000']]) } });
  w.ping();
  check(w.writes === 0, 'a short table that already has laps is left alone');
  w = world({ ready: '1', tabs: { LMU: some } }); w.tab('LMU').frozen = 2; w.tab('LMU').cols = 60;
  check(w.ping().ok && w.writes === 0, 'columns the user took out of a finished table are not put back');
  w = world({ ready: '1', tabs: { LMU } });
  check(w.ping().ok && !w.inserted.length, 'tabs the user deleted are not made again');

  // a tab that is something else
  w = world({ ready: '1', tabs: { '이름 바꾸기': [['게임']], '트랙 목록': [['트랙']], LMU, 오모빌2: [['장보기'], ['우유', '빵']] } });
  w.tab('LMU').cols = LMU[0].length;
  const was = w.shape();
  a = w.ping();
  check(!a.ok && /'오모빌2' 탭에 다른 내용/.test(a.error) && /이름을 바꾼/.test(a.error) && w.shape() === was && w.props.READY !== '2', 'an unknown table is reported and not touched');
  check(w.lap({}).updated && !w.lap({ game: 'AMS2' }).ok, 'LMU laps are still saved meanwhile, AMS2 laps are refused');
  w.tab('오모빌2').name = '장보기';
  check(w.ping().ok && whole(w, '오모빌2', AMS2) && w.tab('장보기').text(2, 2).join() === '우유,빵' && w.props.READY === '2', 'renaming it as told solves it, and it is kept');
  w = world({ tabs: { LMU: [['=A5']] } });
  a = w.ping();
  check(!a.ok && w.tab('LMU').cells['1,1'] === '=A5', 'a formula that shows nothing counts as content');

  // two at once
  w = world(); w.lockFree = false; a = w.ping();
  check(!a.ok && /바빠서/.test(a.error) && w.writes === 0 && !w.props.READY, 'while another request sets up, this one waits and writes nothing');
  w.lockFree = true;
  let inner;
  w.onLock = () => { inner = w.ping(); };
  a = w.ping();
  check(a.ok && inner.ok && w.inserted.length === 4 && w.writes === fresh && good(w), 'the one that got the lock second does not set up again');

  // AMS2 kept in another file
  w = world({ ams2File: 'other-file', tabs: { 오모빌2: [['숨긴 탭']] } });
  a = w.ping();
  check(a.ok && a.ams2 === 'other' && whole(w, 'LMU', LMU) && w.tab('오모빌2').text(1, 1)[0] === '숨긴 탭' && w.props.READY === '2', 'with a separate AMS2 file, no AMS2 tab is made or checked here');
}

if (failed) { console.log(failed + ' failed'); process.exit(1); }
console.log('all good');
