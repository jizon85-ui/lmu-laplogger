/**
 * 레이싱 랩타임 자동 기록기 (LMU · 오토모빌리스타2) — 구글시트 연결용 Apps Script v6
 *
 * - LMU 기록: 이 파일의 'LMU' 탭 (서킷 + 차량 한 줄). 차량별 탭은 차량탭.gs 가 자동으로 만들어 줌
 * - 오모빌2 기록: 별도 파일(AMS2_FILE_ID)의 '오모빌2' 탭. AMS2_FILE_ID 가 비어 있으면 이 파일의 '오모빌2' 탭
 * - 더 빠른 기록일 때만 그 줄 전체(랩타임 + 세팅)를 바꿈
 * - 기록이 바뀔 때마다 같은 파일의 'LMU 이력' / '오모빌2 이력' 탭에 한 줄씩 쌓음 (탭은 자동으로 만들어짐)
 * - '이름 바꾸기' 탭: 게임 속 서킷/차량 이름 → 시트 이름 연결
 * - LMU 등급: 공개 'LMU laptimes spreadsheet'(REF_CSV_URL)의 ~100% 랩을 실시간으로 읽어 기준으로 씀 (100% = D1, 101% = D2 …)
 *   서킷 이름이 안 맞으면 '이름 바꾸기' 탭에 종류 '기준 서킷' 줄이 생기니 오른쪽 칸에 기준 시트의 서킷 이름을 적으면 됨
 *   기준 시트를 못 읽거나 서킷을 못 찾으면 등급 칸은 빈칸 (자체 기준은 쓰지 않음). 오모빌2 는 등급 없음
 * - 처음 한 번: 편집기에서 testRefSheet 를 실행해 외부 주소 읽기 권한을 허용
 *
 * 비밀번호: SECRET 을 한 번 채워서 배포하면 첫 요청 때 스크립트 속성에 저장됨.
 *   그다음부터는 SECRET 을 '__SECRET__' 그대로 둔 새 코드를 붙여 넣어도 저장된 비밀번호를 씀
 *
 * 배포: 저장 → [배포] → [배포 관리] → 연필 → 버전 '새 버전' → [배포]  (웹 앱 / 실행: 나 / 액세스: 모든 사용자)
 */
const SECRET = '__SECRET__';
const VERSION = 6;  // 앱(config.py 의 SERVER_VERSION)이 옛 코드인지 알아보는 번호
// 오모빌2 기록을 따로 두는 파일. 비우면 이 시트의 '오모빌2' 탭에 저장 (다른 사람에게 주는 코드는 비워서 만듦)
const AMS2_FILE_ID = '';
const ALIAS_SHEET = '이름 바꾸기';
// LMU 기준 랩 (Ohne Speed 의 LMU laptimes spreadsheet, Laptimes 탭) — 공개 시트라 비밀값 아님
const REF_CSV_URL = 'https://docs.google.com/spreadsheets/d/e/2PACX-1vTN03UvJDm99byA6vQPZHKOCYVvfxLu1zkJAzdaKyROykzEKY2-Xl1rl1q5znZEf36m88dxMKsY2eaO/pub?gid=1766901750&single=true&output=csv';
const REF_CACHE_SECONDS = 600;
const REF_ALIAS_KIND = '기준 서킷';

function doGet(e) { return handle_(e.parameter || {}); }
function doPost(e) {
  let p = {};
  try { p = JSON.parse(e.postData.contents); } catch (err) {}
  return handle_(p);
}

function out_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

/** 지금 쓰는 비밀번호. 코드에 적혀 있으면 스크립트 속성에도 저장해 다음 붙여 넣기 때 다시 적지 않게 함 */
function secret_() {
  const props = PropertiesService.getScriptProperties();
  const saved = props.getProperty('SECRET') || '';
  if (SECRET && !/^__.*__$/.test(SECRET)) {
    if (saved !== SECRET) props.setProperty('SECRET', SECRET);
    return SECRET;
  }
  return saved;
}

let LOCKED_ = false;  // 이 실행이 이미 잠금을 갖고 있는지

/** 여러 요청이 동시에 시트를 고치지 않게 함. 풀기 전에 flush 해야 다음 요청이 방금 쓴 값을 봄 */
function withLock_(fn) {
  if (LOCKED_) return fn();
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(25000)) throw new Error('시트가 바빠서 처리하지 못했습니다. 잠시 뒤 다시 보냅니다');
  LOCKED_ = true;
  try {
    const res = fn();
    SpreadsheetApp.flush();
    return res;
  } finally {
    LOCKED_ = false;
    lock.releaseLock();
  }
}

function handle_(p) {
  try {
    const secret = secret_();
    if (!p || !secret || p.secret !== secret) return out_({ ok: false, error: '비밀번호가 맞지 않습니다' });
    if (typeof prepareSheet_ === 'function') prepareSheet_(p);  // 빈 새 시트면 탭부터 만듦 (시트준비.gs)
    switch (p.action) {
      case 'ping': return out_(ping_());
      case 'record': return out_(withLock_(function () { return record_(p); }));
      case 'best': return out_(best_(p));
    }
    return out_({ ok: false, error: '알 수 없는 요청 — Apps Script 를 새 버전으로 배포했는지 확인하세요' });
  } catch (err) {
    return out_({ ok: false, error: String(err && err.message || err) });
  }
}

function ping_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let ams2 = null;
  try { ams2 = ams2File_().getName(); } catch (e) {}
  return { ok: true, version: VERSION, name: ss.getName(), url: ss.getUrl(), ams2: ams2 };
}

/* ---------- 시트 찾기 ---------- */

function ams2File_() {
  return AMS2_FILE_ID ? SpreadsheetApp.openById(AMS2_FILE_ID) : SpreadsheetApp.getActiveSpreadsheet();
}

function targetSheet_(game) {
  if (game === 'AMS2') {
    const sh = ams2File_().getSheetByName('오모빌2');
    if (!sh) throw new Error("오모빌2 파일에 '오모빌2' 탭이 없습니다");
    return sh;
  }
  const sh = SpreadsheetApp.getActiveSpreadsheet().getSheetByName('LMU');
  if (!sh) throw new Error("'LMU' 탭이 없습니다");
  return sh;
}

function norm_(s) {
  // 악센트는 떼고 비교 (São → sao). NFC 로 되돌려야 한글이 자모로 풀리지 않음
  return String(s == null ? '' : s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').normalize('NFC').toLowerCase().replace(/[^0-9a-z\u3131-\u318e\uac00-\ud7a3]/g, '');
}

function bigrams_(s) {
  const m = {};
  for (let i = 0; i < s.length - 1; i++) { const g = s.substr(i, 2); m[g] = (m[g] || 0) + 1; }
  return m;
}
function similarity_(a, b) {
  if (a === b) return 1;
  if (a.length < 2 || b.length < 2) return 0;
  const A = bigrams_(a), B = bigrams_(b);
  let inter = 0, na = 0, nb = 0;
  Object.keys(A).forEach(function (k) { na += A[k]; if (B[k]) inter += Math.min(A[k], B[k]); });
  Object.keys(B).forEach(function (k) { nb += B[k]; });
  return 2 * inter / (na + nb);
}

function aliases_(game, kind) {
  const sh = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(ALIAS_SHEET);
  const map = {};
  if (!sh || sh.getLastRow() < 2) return map;
  sh.getRange(2, 1, sh.getLastRow() - 1, 4).getDisplayValues().forEach(function (r) {
    if ((r[0] === game || r[0] === '' || r[0] === '전체') && r[1] === kind && r[2] && r[3]) map[norm_(r[2])] = r[3];
  });
  return map;
}

/** 이 단어가 한쪽 이름에만 있으면 비슷해 보여도 다른 레이아웃 / 다른 차 */
const LAYOUT_WORDS = [
  'classic', 'short', 'national', 'outer', 'paddock', 'endurance', 'school', 'straight', 'mulsanne', 'curvagrande',
  'historic', 'oval', 'kart', 'club', 'indy', 'north', 'south', 'east', 'west', 'sprint', 'junior', 'reverse', 'chicane',
  '클래식', '쇼트', '숏', '내셔널', '아우터', '패독', '스쿨', '히스토릭', '오벌', '카트', '클럽', '인디',
  '노스', '사우스', '이스트', '웨스트', '스프린트', '주니어'
];

function digits_(s) { return s.replace(/[^0-9]/g, ''); }

/** a, b 는 norm_ 을 거친 이름. 붙이면 안 되는 두 이름인지 */
function different_(a, b, kind) {
  function oneSided(w) { return (a.indexOf(w) >= 0) !== (b.indexOf(w) >= 0); }
  if (kind === '서킷') return digits_(a) !== digits_(b) || LAYOUT_WORDS.some(oneSided);
  return ['gt4', 'gte'].some(oneSided);
}

/** 이름 목록에서 가장 맞는 이름 찾기: 이름 바꾸기 → 똑같음 → (LMU 만) 앞부분 일치(하나뿐일 때) → 오타 수준 비슷함 */
function matchName_(incoming, candidates, alias, kind, game) {
  const list = [].concat(incoming).filter(function (x) { return norm_(x); });
  for (let i = 0; i < list.length; i++) {
    const a = alias[norm_(list[i])];
    if (a) return a;
  }
  const uniq = {};
  candidates.forEach(function (c) { if (norm_(c)) uniq[norm_(c)] = c; });
  for (let i = 0; i < list.length; i++) { const n = norm_(list[i]); if (uniq[n]) return uniq[n]; }
  // 오모빌2 에는 앞부분이 같은 다른 차/서킷이 많아서 (Formula Trainer / Formula Trainer Advanced) 여기까지만 봄
  if (game === 'AMS2') return null;
  for (let i = 0; i < list.length; i++) {
    const n = norm_(list[i]);
    const hits = Object.keys(uniq).filter(function (k) {
      return Math.min(k.length, n.length) >= 4 && (n.indexOf(k) === 0 || k.indexOf(n) === 0) && !different_(n, k, kind);
    });
    if (hits.length === 1) return uniq[hits[0]];
  }
  for (let i = 0; i < list.length; i++) {
    const n = norm_(list[i]);
    let best = null, score = 0;
    Object.keys(uniq).forEach(function (k) {
      if (digits_(n) !== digits_(k) || different_(n, k, kind)) return;
      const s = similarity_(n, k);
      if (s > score) { score = s; best = k; }
    });
    if (best && score >= 0.9) return uniq[best];
  }
  return null;
}

/* ---------- 랩타임 ---------- */

function toSec_(v) {
  if (v === '' || v == null) return null;
  if (v instanceof Date) return v.getHours() * 3600 + v.getMinutes() * 60 + v.getSeconds() + v.getMilliseconds() / 1000;
  if (typeof v === 'number') return v < 1 ? v * 86400 : v;
  // 손으로 적은 1:38,5 / 1'38"500 / 1.38.500 도 읽음
  const t = String(v).trim().replace(/,/g, '.').replace(/^(\d+)\s*['′’]\s*(\d+)\s*["″”.]?\s*(\d*)["″”]?$/, '$1:$2.$3')
    .replace(/^(\d+)\.(\d{2})\.(\d+)$/, '$1:$2.$3').replace(/\.$/, '');
  const m = t.match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/);
  if (!m) return null;
  return (m[1] ? Number(m[1]) * 60 : 0) + Number(m[2]);
}
/** 한 줄의 랩타임(초). 시간 서식 칸은 옛 시간대 때문에 Date 값이 어긋나므로 보이는 글자를 먼저 읽음 */
function lapOf_(r, c) {
  return (r.values[c] instanceof Date ? toSec_(r.disp[c]) : null) || toSec_(r.values[c]);
}
function fmtLap_(sec) {
  const ms = Math.round(sec * 1000);
  const m = Math.floor(ms / 60000), s = Math.floor(ms / 1000) % 60, r = ms % 1000;
  return m + ':' + (s < 10 ? '0' : '') + s + '.' + ('00' + r).slice(-3);
}

function gradeFrom_(sec, ref) {
  return 'D' + Math.max(1, Math.floor((sec / ref - 1) * 100 + 1e-9) + 1);
}

/** 등급: LMU 만 공개 기준 시트(실시간)로 매기고, 기준을 못 찾으면 빈칸. names = 이 서킷을 부르는 이름들, classes = 클래스 후보 */
function grade_(game, names, classes, sec) {
  if (game !== 'LMU') return '';
  try {
    const ref = liveRef_(names, classes);
    if (ref) return gradeFrom_(sec, ref);
  } catch (e) {
    console.warn('기준 시트 읽기 실패: ' + e);
  }
  return '';
}

/* ---------- LMU 기준 시트 (실시간) ---------- */

/** 게임/시트의 클래스 이름 → 기준 시트 클래스 (LMGT3, LMH, LMP3, LMP2WEC, LMP2ELMS, GTE, NASCAR) */
function refClass_(s) {
  const u = String(s || '').toUpperCase().replace(/[^0-9A-Z]/g, '');
  if (!u) return '';
  if (u.indexOf('ELMS') >= 0) return 'LMP2ELMS';
  if (u.indexOf('LMP2') >= 0) return 'LMP2WEC';
  if (u.indexOf('LMP3') >= 0) return 'LMP3';
  if (u.indexOf('NASCAR') >= 0) return 'NASCAR';
  if (u.indexOf('GTE') >= 0) return 'GTE';
  if (u.indexOf('GT3') >= 0) return 'LMGT3';
  if (u.indexOf('HYPER') >= 0 || u === 'LMH' || u === 'LMDH' || u === 'HY') return 'LMH';
  return u;
}

/** CSV → [{track, cls, ref(초)}]. 'Track' 과 '~100%' 가 있는 줄을 머리줄로 보고 그 아래 줄들을 읽음 */
function parseRefCsv_(rows) {
  const out = [];
  let tIdx = -1, pIdx = -1, title = '';
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i].map(function (c) { return String(c == null ? '' : c).trim(); });
    const t = r.indexOf('Track'), p = r.indexOf('~100%');
    if (t >= 0 && p >= 0) {
      tIdx = t; pIdx = p; title = '';
      for (let j = i - 1; j >= Math.max(0, i - 4) && !title; j--) {
        rows[j].forEach(function (c) {
          const v = String(c || '').trim();
          if (!title && /^[A-Z0-9](?: [A-Z0-9])+(?:\s+[A-Z0-9](?: [A-Z0-9])*)*$/.test(v)) title = v.replace(/\s+/g, '');
        });
      }
      continue;
    }
    if (tIdx < 0 || !r[tIdx]) continue;
    const ref = toSec_(r[pIdx]);
    if (!ref) continue;
    const track = r[tIdx];
    const key = tIdx > 0 ? r[tIdx - 1] : '';
    const cls = key.indexOf(track) === 0 && key.length > track.length ? key.slice(track.length) : title;
    out.push({ track: track, cls: refClass_(cls), ref: ref });
  }
  return out;
}

function refTable_() {
  const cache = CacheService.getScriptCache();
  const hit = cache.get('refTable');
  if (hit) return JSON.parse(hit);
  try {
    if (cache.get('refDown')) throw new Error('조금 전에 읽지 못함');  // 1분 동안은 다시 묻지 않음
    return fetchRefTable_(cache);
  } catch (e) {
    try { cache.put('refDown', '1', 60); } catch (e2) {}
    const old = cache.get('refTableOld');  // 마지막으로 잘 읽은 값 (최대 6시간)
    if (old) return JSON.parse(old);
    throw e;
  }
}

function fetchRefTable_(cache) {
  const res = UrlFetchApp.fetch(REF_CSV_URL, { muteHttpExceptions: true, followRedirects: true });
  if (res.getResponseCode() !== 200) throw new Error('기준 시트 응답 ' + res.getResponseCode());
  const table = parseRefCsv_(Utilities.parseCsv(res.getContentText('UTF-8')));
  if (!table.length) throw new Error('기준 시트에서 랩타임을 찾지 못함');
  try {
    cache.put('refTable', JSON.stringify(table), REF_CACHE_SECONDS);
    cache.put('refTableOld', JSON.stringify(table), 21600);
  } catch (e) {}
  return table;
}

/** 이 서킷 + 클래스의 ~100% 랩(초). 서킷을 못 찾으면 '이름 바꾸기' 탭에 빈 줄을 남겨 연결을 부탁함 */
function liveRef_(names, classes) {
  const table = refTable_();
  const cls = classes.map(refClass_).filter(Boolean);
  if (!cls.length) return null;
  const alias = aliases_('LMU', REF_ALIAS_KIND);
  const tracks = table.map(function (x) { return x.track; });
  const track = matchName_(names, tracks, alias, '서킷', 'LMU') || guessRefTrack_(names, tracks);
  if (!track) {
    noteAlias_('LMU', REF_ALIAS_KIND, names[0]);
    return null;
  }
  for (let c = 0; c < cls.length; c++) {
    for (let i = 0; i < table.length; i++) {
      if (table[i].track === track && table[i].cls === cls[c]) return table[i].ref;
    }
  }
  return null;
}

/** 게임 속 서킷 이름 → 기준 시트 이름 추측. 'Fuji Speedway' → 'Fuji (chicane)', 'Bahrain International Circuit' → 'Bahrain (wec)' */
const REF_TRACK_WORDS = {
  circuitdelasarthe: ['sarthe', 'lemans'], cota: ['cota', 'americas'], imola: ['imola', 'enzoedino'],
  interlagos: ['interlagos', 'carlospace', 'saopaulo'], portimao: ['portimao', 'algarve'], qatar: ['qatar', 'lusail'],
  spa: ['spa', 'francorchamps'], paulricard: ['paulricard', 'castellet'], barcelona: ['barcelona', 'catalunya'],
  watkinsglen: ['watkinsglen', 'watkins'], lagunaseca: ['lagunaseca', 'laguna'], roadatlanta: ['roadatlanta', 'atlanta'],
  silverstone: ['silverstone'], sebring: ['sebring'], monza: ['monza'], fuji: ['fuji'], bahrain: ['bahrain'],
  daytona: ['daytona'], indianapolis: ['indianapolis', 'indy'], longbeach: ['longbeach']
};
const REF_LAYOUT_WORDS = { straight: ['straight', 'mulsanne', 'nochicane'], curvagrande: ['curvagrande'] };
const REF_DEFAULT_LAYOUTS = ['', 'wec', 'gp', 'chicane'];

function guessRefTrack_(names, tracks) {
  const groups = {};
  tracks.forEach(function (t) {
    const m = String(t).match(/^(.*?)\s*(?:\((.*)\))?$/);
    const base = norm_(m[1]), layout = norm_(m[2] || '');
    (groups[base] = groups[base] || {})[layout] = t;
  });
  for (let i = 0; i < names.length; i++) {
    const n = norm_(names[i]);
    if (!n) continue;
    // 가장 길게 맞는 단어의 서킷 ('carlospace' 안의 'spa' 보다 'carlospace' 가 이김)
    let pick = null, len = 0, tie = false;
    Object.keys(groups).forEach(function (b) {
      (REF_TRACK_WORDS[b] || [b]).forEach(function (w) {
        if (n.indexOf(w) < 0) return;
        if (w.length > len) { pick = b; len = w.length; tie = false; } else if (w.length === len && b !== pick) tie = true;
      });
    });
    if (!pick || tie) continue;
    const layouts = groups[pick];
    // 이름에 레이아웃 단어가 있으면 그 레이아웃 (가장 긴 단어부터: 'v2short' 가 'short' 보다 먼저)
    const named = Object.keys(layouts).filter(function (l) {
      return l && (REF_LAYOUT_WORDS[l] || [l]).some(function (w) { return n.indexOf(w) >= 0; });
    }).sort(function (a, b) { return b.length - a.length; });
    if (named.length) return layouts[named[0]];
    for (let d = 0; d < REF_DEFAULT_LAYOUTS.length; d++) {
      if (layouts[REF_DEFAULT_LAYOUTS[d]]) return layouts[REF_DEFAULT_LAYOUTS[d]];
    }
  }
  return null;
}

/** '이름 바꾸기' 탭에 오른쪽 칸이 빈 줄을 남겨 연결을 부탁함 (이미 있으면 그대로) */
function noteAlias_(game, kind, name) {
  if (!name) return;
  withLock_(function () {
    const sh = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(ALIAS_SHEET);
    if (!sh) return;
    const n = sh.getLastRow();
    const rows = n >= 2 ? sh.getRange(2, 1, n - 1, 3).getDisplayValues() : [];
    const nn = norm_(name);
    if (rows.some(function (r) { return r[0] === game && r[1] === kind && norm_(r[2]) === nn; })) return;
    sh.appendRow([game, kind, name, '']);
  });
}

/** 편집기에서 실행: LMU 탭의 모든 기록 등급을 기준 시트로 다시 매김 (기준을 못 찾은 줄은 그대로) */
function regradeLmu() {
  const sh = targetSheet_('LMU');
  const L = layout_(sh);
  const cL = L.col('베스트랩'), cG = L.col('등급');
  if (cG < 0) return;
  let n = 0;
  readRows_(sh, L).forEach(function (r) {
    const sec = lapOf_(r, cL);
    if (!sec || !r.car) return;
    const ref = liveRef_([r.circuit], [r.cls]);
    if (!ref) return;
    const g = gradeFrom_(sec, ref);
    if (g !== r.disp[cG]) { sh.getRange(r.row, cG + 1).setNumberFormat('@').setValue(g); n++; }
  });
  console.log('등급을 다시 매긴 줄: ' + n);
}

/** '이름 바꾸기' 탭에 연결 줄 추가 (같은 게임 속 이름이 있으면 오른쪽 칸만 채움) */
function addAlias_(game, kind, name, target) {
  const sh = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(ALIAS_SHEET);
  if (!sh) return;
  const n = sh.getLastRow();
  const rows = n >= 2 ? sh.getRange(2, 1, n - 1, 4).getDisplayValues() : [];
  for (let i = 0; i < rows.length; i++) {
    if (rows[i][0] === game && rows[i][1] === kind && norm_(rows[i][2]) === norm_(name)) {
      if (rows[i][3] !== target) sh.getRange(i + 2, 4).setValue(target);
      return;
    }
  }
  sh.appendRow([game, kind, name, target]);
}

/** 편집기에서 한 번 실행: 외부 주소 읽기 권한 허용 + 기준 시트를 잘 읽는지 확인 */
function testRefSheet() {
  CacheService.getScriptCache().remove('refTable');
  const table = refTable_();
  const byCls = {};
  table.forEach(function (x) { byCls[x.cls] = (byCls[x.cls] || 0) + 1; });
  console.log('기준 랩 ' + table.length + '개: ' + JSON.stringify(byCls));
  console.log('예) Circuit de la Sarthe / LMGT3 ~100% = ' + fmtLap_(liveRef_(['Circuit de la Sarthe'], ['GT3'])));
}

/* ---------- 표 구조 ---------- */

function layout_(sh) {
  const lastCol = sh.getLastColumn();
  const top = sh.getRange(1, 1, 2, lastCol).getDisplayValues();
  const groups = [], heads = [];
  let g = '';
  for (let c = 0; c < lastCol; c++) {
    if (top[0][c]) g = top[0][c].trim();
    groups.push(g);
    heads.push(String(top[1][c]).trim());
  }
  function col(name) { return heads.indexOf(name); }
  return { lastCol: lastCol, groups: groups, heads: heads, col: col };
}

function readRows_(sh, L) {
  const n = Math.max(sh.getLastRow() - 2, 0);
  if (!n) return [];
  const vals = sh.getRange(3, 1, n, L.lastCol).getValues();
  const disp = sh.getRange(3, 1, n, L.lastCol).getDisplayValues();
  const cC = L.col('서킷'), cK = L.col('클래스'), cV = L.col('차량');
  let circ = '', cls = '';
  return vals.map(function (v, i) {
    const d = disp[i];
    if (d[cC]) circ = d[cC].trim();
    if (cK >= 0 && d[cK]) cls = d[cK].trim();
    return { row: i + 3, circuit: circ, cls: cls, car: String(d[cV]).trim(), ownCircuit: !!d[cC], ownCls: cK >= 0 && !!d[cK], values: v, disp: d };
  }).filter(function (r) { return r.car || r.ownCircuit; });
}

function findRow_(rows, circuit, car) {
  const nc = norm_(circuit), nv = norm_(car);
  for (let i = 0; i < rows.length; i++) if (norm_(rows[i].circuit) === nc && norm_(rows[i].car) === nv) return rows[i];
  return null;
}

/** 처음 달리는 서킷이면 '트랙 목록' 탭의 이름(B열)을 씀. 그래야 차량 탭의 그 트랙 줄에 기록이 나옴 */
function listedTrack_(names) {
  const sh = SpreadsheetApp.getActiveSpreadsheet().getSheetByName('트랙 목록');
  if (!sh || sh.getLastRow() < 2) return null;
  const rows = sh.getRange(2, 1, sh.getLastRow() - 1, 2).getDisplayValues().filter(function (r) { return r[0] && r[1]; });
  const refs = rows.map(function (r) { return r[0]; });
  const known = names.filter(function (n) { return norm_(n); });
  for (let i = 0; i < known.length; i++) {
    const n = norm_(known[i]);
    const same = rows.filter(function (r) { return norm_(r[0]) === n || norm_(r[1]) === n; })[0];
    if (same) return same[1];
    const t = guessRefTrack_([known[i]], refs);
    if (!t) continue;
    // 목록에 없는 레이아웃을 기본 레이아웃 줄에 섞지 않음
    const layout = norm_((String(t).match(/\((.*)\)$/) || [])[1]);
    const named = layout && (REF_LAYOUT_WORDS[layout] || [layout]).some(function (w) { return n.indexOf(w) >= 0; });
    const rest = n.replace('international', '');  // 'national' 은 레이아웃, 'international' 은 아님
    if (!named && (digits_(n) || LAYOUT_WORDS.some(function (w) { return rest.indexOf(w) >= 0; }))) continue;
    return rows[refs.indexOf(t)][1];
  }
  return null;
}

function resolve_(p, rows) {
  const game = p.game === 'AMS2' ? 'AMS2' : 'LMU';
  const circuits = rows.map(function (r) { return r.circuit; });
  const circuit = matchName_([p.circuit, p.circuitAlt], circuits, aliases_(game, '서킷'), '서킷', game)
    || (game === 'LMU' && listedTrack_([p.circuit, p.circuitAlt])) || p.circuit;
  const carsHere = rows.filter(function (r) { return norm_(r.circuit) === norm_(circuit); }).map(function (r) { return r.car; });
  const allCars = rows.map(function (r) { return r.car; });
  const carAlias = aliases_(game, '차량');
  const car = matchName_([p.car, p.carAlt], carsHere, carAlias, '차량', game) || matchName_([p.car, p.carAlt], allCars, carAlias, '차량', game) || p.car;
  return { game: game, circuit: circuit, car: car };
}

/* ---------- 요청 ---------- */

/** 앱 창의 서킷 베스트 아래에 보여 줄 세팅값. 주행 중 값이 비어 있으면 차고 값을 씀 (games.py 의 setup_values 와 같은 규칙) */
function setup_(L, r) {
  function text(name, nth) {
    let n = 0;
    for (let c = 0; c < L.heads.length; c++) if (L.heads[c] === name && ++n === nth) return String(r.disp[c]).trim();
    return '';
  }
  let bias = text('브레이크 바이어스(앞%)', 1);
  if (bias && !isNaN(Number(bias))) bias = Number(bias).toFixed(1) + ' : ' + (100 - Number(bias)).toFixed(1);
  const out = { Bias: bias || text('밸런스', 1) };
  ['TC', 'TC Cut', 'TC Slip', 'ABS'].forEach(function (h) { out[h] = text(h, 1) || text(h, 2); });
  return out;
}

function best_(p) {
  const sh = targetSheet_(p.game);
  const L = layout_(sh);
  const rows = readRows_(sh, L);
  const k = resolve_(p, rows);
  const r = findRow_(rows, k.circuit, k.car);
  const cL = L.col('베스트랩'), cG = L.col('등급'), cT = L.col('기록일시');
  const best = r ? lapOf_(r, cL) : null;
  // LMU: 기준 시트의 ~100% 랩을 같이 보내 앱이 세션 베스트 등급도 바로 계산하게 함
  let ref = null;
  if (k.game === 'LMU') {
    try {
      ref = liveRef_([p.circuit, p.circuitAlt, k.circuit].filter(Boolean), [p.cls, r ? r.cls : ''].filter(Boolean));
    } catch (e) {
      console.warn('기준 시트 읽기 실패: ' + e);
    }
  }
  return {
    ok: true, circuit: k.circuit, car: k.car, cls: r ? r.cls : '', best: best, ref: ref,
    grade: r && cG >= 0 ? r.disp[cG] : '', time: r && cT >= 0 ? r.disp[cT] : '', setup: r ? setup_(L, r) : null
  };
}

function record_(p) {
  const sec = Number(p.lap);
  if (!(sec > 0)) return { ok: false, error: '랩타임이 없습니다' };
  const sh = targetSheet_(p.game);
  const L = layout_(sh);
  const rows = readRows_(sh, L);
  const k = resolve_(p, rows);
  const cL = L.col('베스트랩');
  let r = findRow_(rows, k.circuit, k.car);
  const prev = r ? lapOf_(r, cL) : null;
  if (r && !prev && /\d/.test(r.disp[cL])) {  // 읽을 수 없는 기록을 느린 랩으로 덮어쓰지 않음
    return {
      ok: true, updated: false, held: true, prev: null, circuit: k.circuit, car: k.car,  // held: 앱이 이 랩을 지우지 않고 다시 보냄
      note: '시트의 베스트랩 "' + r.disp[cL] + '"을 읽을 수 없어요. 1:38.500 처럼 고쳐 주세요'
    };
  }
  if (prev && prev <= sec + 0.0005) {
    const cG0 = L.col('등급'), cT0 = L.col('기록일시');
    return {
      ok: true, updated: false, prev: prev, circuit: k.circuit, car: k.car,
      grade: cG0 >= 0 ? r.disp[cG0] : '', time: cT0 >= 0 ? r.disp[cT0] : '', setup: setup_(L, r)
    };
  }

  const old = r;
  let newCar = false, rowNum, cls = p.cls || '';
  if (!r) {
    newCar = !rows.some(function (x) { return norm_(x.car) === norm_(k.car); });
    const same = rows.filter(function (x) { return norm_(x.circuit) === norm_(k.circuit); });
    if (same.length) {
      const last = same[same.length - 1];
      sh.insertRowAfter(last.row);
      rowNum = last.row + 1;
      sh.getRange(rowNum, 1, 1, L.lastCol).clearContent();
      // 서킷 사이 굵은 줄은 새 줄 아래로 옮김
      sh.getRange(last.row, 1, 1, L.lastCol).setBorder(null, null, false, null, null, null);
      if (L.col('클래스') >= 0 && norm_(last.cls) !== norm_(cls)) sh.getRange(rowNum, L.col('클래스') + 1).setValue(cls);
    } else {
      rowNum = Math.max(sh.getLastRow(), 2) + 1;
      if (rowNum > sh.getMaxRows()) sh.insertRowsAfter(sh.getMaxRows(), 20);  // 표가 끝까지 찼을 때
      sh.getRange(rowNum, L.col('서킷') + 1).setValue(k.circuit);
      if (L.col('클래스') >= 0) sh.getRange(rowNum, L.col('클래스') + 1).setValue(cls);
      sh.getRange(rowNum, 1, 1, L.lastCol).setBorder(null, null, true, null, null, null, '#404040', SpreadsheetApp.BorderStyle.SOLID_MEDIUM);
    }
    sh.getRange(rowNum, L.col('차량') + 1).setValue(k.car);
  } else {
    rowNum = r.row;
    cls = r.cls || cls;
  }

  const fields = p.fields || {};
  const known = Array.isArray(p.known) ? p.known : null;  // 앱이 채우는 칸 목록 (옛 앱은 안 보냄)
  const values = [];
  for (let c = 0; c < L.lastCol; c++) {
    const h = L.heads[c];
    if (!h || h === '서킷' || h === '클래스' || h === '차량') { values.push(null); continue; }
    let v;
    if (h === '베스트랩') v = fmtLap_(sec);
    else if (h === '등급') v = grade_(k.game, [p.circuit, p.circuitAlt, k.circuit].filter(Boolean), [p.cls, cls].filter(Boolean), sec);
    else if (h === '기록일시') v = p.time || Utilities.formatDate(new Date(), Session.getScriptTimeZone(), 'yyyy-MM-dd HH:mm');
    else if (h === '세션') v = p.session || '';
    else {
      const key = L.groups[c] + '|' + h;
      v = Object.prototype.hasOwnProperty.call(fields, key) ? fields[key]
        : Object.prototype.hasOwnProperty.call(fields, h) ? fields[h] : '';
      // 앱이 모르는 칸(직접 만든 메모 등)은 지우지 않음
      if (v === '' && known && known.indexOf(key) < 0 && known.indexOf(h) < 0) { values.push(null); continue; }
    }
    values.push(v == null ? '' : v);
  }
  // 줄을 바꾸기 전에 이력부터 남김. 이력 탭에 문제가 있어도 기록은 저장함
  try {
    addHistory_(sh, L, k, known, sec, cls, values, old, prev);
  } catch (e) {
    console.warn('이력 남기기 실패: ' + e);
  }
  // null 인 칸(서킷, 클래스, 차량, 메모)은 건드리지 않고 나머지만 씀
  let start = 0;
  while (start < values.length) {
    if (values[start] === null) { start++; continue; }
    let end = start;
    while (end + 1 < values.length && values[end + 1] !== null) end++;
    const chunk = values.slice(start, end + 1);
    const range = sh.getRange(rowNum, start + 1, 1, chunk.length);
    range.setNumberFormat('@');
    range.setValues([chunk.map(function (x) { return String(x); })]);
    start = end + 1;
  }

  if (k.game === 'LMU' && newCar) {
    try { setupLapTabs(); } catch (e) { console.warn('차량 탭 만들기 실패: ' + e); }
  }
  const cG = L.col('등급'), cT = L.col('기록일시');
  return {
    ok: true, updated: true, prev: prev, lap: sec, circuit: k.circuit, car: k.car, newCar: newCar, row: rowNum,
    grade: cG >= 0 ? values[cG] : '', time: cT >= 0 ? values[cT] : ''
  };
}

/* ---------- 갱신 이력 ---------- */

const HISTORY_TABS = { LMU: 'LMU 이력', AMS2: '오모빌2 이력' };
const HISTORY_HEADS = ['기록일시', '서킷', '클래스', '차량', '랩타임', '단축(초)', '등급', '세션'];
const HISTORY_WIDTHS = [120, 210, 90, 190, 85, 70, 50, 100];

/** 새 기록을 이력 탭 맨 아래에 추가. 바뀌는 옛 기록(old)이 이력에 없으면 그 줄도 먼저 넣음. values 는 새 기록의 칸별 값 */
function addHistory_(src, L, k, known, sec, cls, values, old, prev) {
  const base = ['서킷', '클래스', '차량', '베스트랩', '등급', '기록일시', '세션'];
  const mine = [];  // 이력에 같이 남길 세팅 칸 (직접 만든 메모 칸은 빼고)
  L.heads.forEach(function (h, c) {
    const key = L.groups[c] + '|' + h;
    if (h && base.indexOf(h) < 0 && (!known || known.indexOf(key) >= 0 || known.indexOf(h) >= 0)) mine.push({ c: c, key: key });
  });
  function line(lap, circuit, cls, car, gain, cells) {
    const at = function (h) { const c = L.col(h); return c >= 0 && cells[c] != null ? cells[c] : ''; };
    const o = { '기록일시': at('기록일시'), '서킷': circuit, '클래스': cls, '차량': car, '랩타임': fmtLap_(lap), '단축(초)': gain, '등급': at('등급'), '세션': at('세션') };
    mine.forEach(function (m) { o[m.key] = cells[m.c] == null ? '' : cells[m.c]; });
    return { lap: lap, o: o };
  }
  const lines = [];
  if (old && prev) lines.push(line(prev, old.circuit, old.cls, old.car, '', old.disp));
  lines.push(line(sec, k.circuit, cls, k.car, prev ? (prev - sec).toFixed(3) : '', values));

  const ss = src.getParent();
  let sh = ss.getSheetByName(HISTORY_TABS[k.game]);
  if (!sh) sh = ss.insertSheet(HISTORY_TABS[k.game], ss.getSheets().length);
  if (sh.getLastRow() === 0) fillHistoryTab_(sh, src, L, mine);  // 새 탭, 또는 만들다 만 빈 탭
  const H = layout_(sh), keys = [];
  H.heads.forEach(function (h, c) {
    keys.push(!h ? '' : HISTORY_HEADS.indexOf(h) >= 0 && keys.indexOf(h) < 0 ? h : H.groups[c] + '|' + h);
  });
  const cC = keys.indexOf('서킷'), cV = keys.indexOf('차량'), cL = keys.indexOf('랩타임');
  if (cC < 0 || cV < 0 || cL < 0) throw new Error("'" + HISTORY_TABS[k.game] + "' 탭에 서킷, 차량, 랩타임 칸이 없음");
  const last = Math.max(sh.getLastRow(), 2);
  const have = last < 3 ? [] : sh.getRange(3, 1, last - 2, keys.length).getDisplayValues().filter(function (d) {
    return norm_(d[cC]) === norm_(k.circuit) && norm_(d[cV]) === norm_(k.car);
  }).map(function (d) { return toSec_(d[cL]); });
  const rows = lines.filter(function (x) {
    return !have.some(function (t) { return t && Math.abs(t - x.lap) < 0.0006; });  // 다시 보낸 랩은 두 번 적지 않음
  }).map(function (x) { return keys.map(function (key) { return String(key && x.o[key] != null ? x.o[key] : ''); }); });
  if (!rows.length) return;
  if (last + rows.length > sh.getMaxRows()) sh.insertRowsAfter(sh.getMaxRows(), 200);
  sh.getRange(last + 1, 1, rows.length, keys.length).setNumberFormat('@').setValues(rows);
}

function fillHistoryTab_(sh, src, L, mine) {
  const n = HISTORY_HEADS.length + mine.length;
  const top = HISTORY_HEADS.map(function (_, i) { return i ? '' : '이력'; });
  const colours = HISTORY_HEADS.map(function () { return '#1f3864'; });
  const from = src.getRange(1, 1, 1, L.lastCol).getBackgrounds()[0];
  let group = null;
  mine.forEach(function (m) {
    const g = L.groups[m.c];
    top.push(g === group ? '' : g);
    if (g !== group) colours.push(from[m.c]); else colours.push(colours[colours.length - 1]);
    group = g;
  });
  if (sh.getMaxColumns() < n) sh.insertColumnsAfter(sh.getMaxColumns(), n - sh.getMaxColumns());
  const body = sh.getMaxRows() - 2;
  sh.getRange(3, 1, body, n).setNumberFormat('@').setFontSize(9).setHorizontalAlignment('center').setVerticalAlignment('middle');
  [2, 4].forEach(function (c) { sh.getRange(3, c, body, 1).setHorizontalAlignment('left'); });
  sh.getRange(3, 5, body, 1).setFontWeight('bold');
  sh.setColumnWidths(1, n, 100);
  HISTORY_WIDTHS.forEach(function (w, i) { sh.setColumnWidth(i + 1, w); });
  sh.getRange(1, 1, 2, n).setValues([top, HISTORY_HEADS.concat(mine.map(function (m) { return L.heads[m.c]; }))])
    .setBackgrounds([colours, colours]).setFontColor('#ffffff').setFontWeight('bold')
    .setHorizontalAlignment('center').setVerticalAlignment('middle').setWrap(true);
  sh.setFrozenRows(2);
  sh.setFrozenColumns(6);
  if (!sh.getFilter()) sh.getRange(2, 1, sh.getMaxRows() - 1, n).createFilter();
}

/* ---------- 한 번만 실행: 탭 준비 ---------- */

function setupHelperTabs() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let a = ss.getSheetByName(ALIAS_SHEET);
  if (!a) {
    a = ss.insertSheet(ALIAS_SHEET);
    a.getRange(1, 1, 1, 4).setValues([['게임 (LMU / AMS2)', '종류 (서킷 / 차량)', '게임 속 이름', '시트에 쓸 이름']])
      .setFontWeight('bold').setBackground('#1c2b45').setFontColor('#ffffff');
    a.setColumnWidths(1, 2, 130); a.setColumnWidths(3, 2, 300); a.setFrozenRows(1);
  }
}


const CT_SRC = 'LMU';
const CT_FAV = '';
const CT_TRACKS = '트랙 목록';  // B열 이름 순서대로 모든 차량 탭에 트랙을 보여 줌
function ctColLetter(n) {
let s = '';
while (n > 0) { const m = (n - 1) % 26; s = String.fromCharCode(65 + m) + s; n = Math.floor((n - 1) / 26); }
return s;
}
function setupLapTabs() {
const ss = SpreadsheetApp.getActive();
const src = ss.getSheetByName(CT_SRC);
const lastCol = src.getLastColumn();
const hdr = src.getRange(2, 1, 1, lastCol).getDisplayValues()[0].map(function (h) { return String(h).trim(); });
function idx(name, nth) {
let n = 0;
for (let i = 0; i < hdr.length; i++) { if (hdr[i] === name) { n++; if (n === (nth || 1)) return i + 1; } }
return 0;
}
const I = {
circ: idx('서킷'), cls: idx('클래스'), car: idx('차량'), lap: idx('베스트랩'), grade: idx('등급'),
date: idx('기록일시'), sess: idx('세션'),
tc: idx('TC'), slip: idx('TC Slip'), cut: idx('TC Cut'), abs: idx('ABS'),
gtc: idx('TC', 2), gslip: idx('TC Slip', 2), gcut: idx('TC Cut', 2), gabs: idx('ABS', 2),
bias: idx('브레이크 바이어스(앞%)'), bal: idx('밸런스'), fuel: idx('연료'), other: idx('그 밖의 세팅')
};
const used = {};
Object.keys(I).forEach(function (k) { used[I[k]] = true; });
const rng = CT_SRC + '!A3:' + ctColLetter(lastCol);
const C = function (k) { return 'CHOOSECOLS(f,' + (k + 2) + ')'; };
const fill = function (a, b) {
if (!b) return C(a);
return 'MAP(' + C(a) + ',' + C(b) + ',LAMBDA(x,y,IF(x="",y,x)))';
};
const biasExpr = 'MAP(' + C(I.bias) + ',' + C(I.bal || I.bias) +
',LAMBDA(x,y,IF(x="",y,IFERROR(TEXT(VALUE(x),"0.0")&" : "&TEXT(100-VALUE(x),"0.0"),x))))';
const keyCols = [
['서킷', 'CHOOSECOLS(f,1)'],
['베스트랩', C(I.lap)],
['등급', C(I.grade)],
['Bias (앞:뒤)', biasExpr],
['TC', fill(I.tc, I.gtc)],
['TC Cut', fill(I.cut, I.gcut)],
['TC Slip', fill(I.slip, I.gslip)],
['ABS', fill(I.abs, I.gabs)],
['연료비율', C(I.fuel)]
];
const restCols = [
['클래스', 'CHOOSECOLS(f,2)'],
['기록일시', C(I.date)],
['세션', C(I.sess)]
];
for (let k = 1; k <= lastCol; k++) {
if (used[k] || !hdr[k - 1]) continue;
let name = hdr[k - 1];
if (k > I.gtc && (name === '모터맵')) name = '모터맵(차고)';
restCols.push([name, C(k)]);
}
const cols = keyCols.concat(restCols);
const nKey = keyCols.length, nCols = cols.length;
const carVals = src.getRange(3, I.car, Math.max(src.getLastRow() - 2, 1), 1).getDisplayValues();
const count = {};
carVals.forEach(function (r) { const c = String(r[0]).trim(); if (c) count[c] = (count[c] || 0) + 1; });
const cars = Object.keys(count).sort(function (a, b) {
if (a === CT_FAV) return -1; if (b === CT_FAV) return 1; return count[b] - count[a];
});
cars.forEach(function (car, pos) {
let sh = ss.getSheetByName(car);
if (sh) ss.deleteSheet(sh);
sh = ss.insertSheet(car, pos);
const maxRows = 300;
if (sh.getMaxColumns() < nCols) sh.insertColumnsAfter(sh.getMaxColumns(), nCols - sh.getMaxColumns());
if (sh.getMaxRows() < maxRows) sh.insertRowsAfter(sh.getMaxRows(), maxRows - sh.getMaxRows());
sh.getRange(1, 1, 1, nCols).setBackground('#1c2b45').setFontColor('#ffffff').setFontWeight('bold').setVerticalAlignment('middle');
sh.getRange(1, 1, 1, 2).merge().setValue(car).setFontSize(14).setHorizontalAlignment('center');
sh.getRange(1, 3, 1, nKey - 2).merge().setValue('LMU 서킷별 베스트랩 · 세팅 기록').setFontSize(12).setHorizontalAlignment('center');
sh.setRowHeight(1, 40);
const head = sh.getRange(2, 1, 1, nCols);
head.setValues([cols.map(function (c) { return c[0]; })])
.setFontColor('#ffffff').setFontWeight('bold').setHorizontalAlignment('center')
.setVerticalAlignment('middle').setWrap(true);
sh.getRange(2, 1, 1, nKey).setBackground('#2f6db5');
sh.getRange(2, nKey + 1, 1, nCols - nKey).setBackground('#6b7a8f');
sh.setRowHeight(2, 32);
// rec = 이 차의 기록, trk = 트랙 목록. 기록 없는 트랙은 이름만 붙이고, 목록에 없는 서킷의 기록은 맨 아래에 둠
const trk = "'" + CT_TRACKS + "'!B2:B";
const formula = '=IFERROR(LET(d,' + rng +
',a,SCAN("",CHOOSECOLS(d,' + I.circ + '),LAMBDA(p,x,IF(x="",p,x)))' +
',b,SCAN("",CHOOSECOLS(d,' + I.cls + '),LAMBDA(p,x,IF(x="",p,x)))' +
',f,FILTER(HSTACK(a,b,d),TRIM(CHOOSECOLS(d,' + I.car + '))="' + car.replace(/"/g, '""') + '")' +
',rec,HSTACK(' + cols.map(function (c) { return c[1]; }).join(',') + ')' +
',trk,IFERROR(FILTER(' + trk + ',' + trk + '<>""),"")' +
',res,ARRAYFORMULA(IFNA(VSTACK(rec,FILTER(trk,ISNA(XMATCH(trk,CHOOSECOLS(rec,1))))),""))' +
',SORT(res,ARRAYFORMULA(IFNA(XMATCH(CHOOSECOLS(res,1),trk),999)),TRUE)),"")';
sh.getRange(3, 1).setFormula(formula);
const body = sh.getRange(3, 1, maxRows - 2, nCols);
body.setHorizontalAlignment('center').setVerticalAlignment('middle').setFontSize(10);
sh.getRange(3, 1, maxRows - 2, 1).setHorizontalAlignment('left').setFontWeight('bold');
sh.getRange(3, 2, maxRows - 2, 1).setFontWeight('bold').setFontColor('#1c2b45').setNumberFormat('[m]:ss.000');
sh.getRange(3, nKey + 2, maxRows - 2, 1).setNumberFormat('yyyy-mm-dd hh:mm');
sh.setRowHeightsForced(3, maxRows - 2, 24);
const rules = [
SpreadsheetApp.newConditionalFormatRule()
.whenFormulaSatisfied('=AND($A3<>"",ISEVEN(ROW()))')
.setBackground('#e3eefa').setRanges([body]).build()
];
sh.setConditionalFormatRules(rules);
sh.getRange(2, 1, maxRows - 1, nKey).setBorder(null, null, null, true, null, null, '#1c2b45', SpreadsheetApp.BorderStyle.SOLID_MEDIUM);
sh.setColumnWidth(1, 240);
sh.setColumnWidth(2, 95);
sh.setColumnWidth(3, 55);
sh.setColumnWidth(4, 110);
sh.setColumnWidths(5, nKey - 4, 70);
sh.setColumnWidths(nKey + 1, nCols - nKey, 100);
sh.setColumnWidth(nKey + 2, 140);
sh.setFrozenRows(2);
sh.setFrozenColumns(nKey);
sh.setTabColor(car === CT_FAV ? '#ff8000' : '#2f6db5');
});
ss.setActiveSheet(ss.getSheetByName(cars[0]));
Logger.log('완료: ' + cars.join(', '));
}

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
