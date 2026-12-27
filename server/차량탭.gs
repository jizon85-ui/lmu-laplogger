const CT_SRC = 'LMU';
const CT_FAV = 'McLaren 720s GT3';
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
