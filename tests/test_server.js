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
      setNumberFormat: () => range, setBorder: () => range, clearContent: () => { set(get().map((x) => x.map(() => ''))); return range; },
    };
    return range;
  }
}

function server({ lmu, ams2, alias, secret = '__SECRET__', props = { SECRET: 'pw' }, csvOk = true } = {}) {
  const head = [['', '', '', '', '', '', '', '타이어', '내 칸'], ['서킷', '클래스', '차량', '베스트랩', '등급', '기록일시', '세션', '공기압 앞', '메모']];
  const tabs = {
    LMU: new Sheet(head.concat(lmu || []), lmu && lmu.max),
    '이름 바꾸기': new Sheet([['게임', '종류', '게임 속 이름', '시트에 쓸 이름']].concat(alias || [])),
  };
  const other = { 오모빌2: new Sheet(head.concat(ams2 || [])) };
  const file = (t) => ({ getSheetByName: (n) => t[n] || null, getName: () => 'f', getUrl: () => 'https://x' });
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
check(s.post({ action: 'ping' }).version === 5 && s.props.SECRET === 'pw', 'password in the code is remembered');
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

if (failed) { console.log(failed + ' failed'); process.exit(1); }
console.log('all good');
