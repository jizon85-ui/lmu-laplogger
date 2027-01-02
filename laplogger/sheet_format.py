"""The record tabs' layout. server/시트준비.gs makes the same tabs in a new Google sheet (tests compare the two)."""

from __future__ import annotations

LMU_TAB, AMS2_TAB, ALIAS_TAB, TRACK_TAB = "LMU", "오모빌2", "이름 바꾸기", "트랙 목록"

BASE = ["서킷", "클래스", "차량", "베스트랩", "등급", "기록일시", "세션"]

# (group, colour, headers)
LMU_GROUPS = [
    ("기록", "1F3864", BASE),
    ("주행 중(휠 조작)", "385723", ["TC", "TC Slip", "TC Cut", "ABS", "모터맵", "브레이크 바이어스(앞%)", "ARB 앞/뒤", "타이어", "연료(L)"]),
    ("타이어", "7F6000", ["공기압 앞", "공기압 뒤", "캠버 앞", "캠버 뒤", "토 앞", "토 뒤"]),
    ("공력", "2E75B6", ["프론트 윙", "리어 윙", "라디에이터", "브레이크 덕트"]),
    ("브레이크", "C00000", ["밸런스", "압력", "마이그레이션"]),
    ("전자장비(차고)", "7030A0", ["TC", "TC Cut", "TC Slip", "ABS"]),
    ("엔진", "843C0C", ["엔진 믹스처", "엔진 브레이크", "회생", "모터맵"]),
    ("구동계", "525252", ["파이널", "기어셋", "디프 프리로드", "디프 파워", "디프 코스트"]),
    ("서스펜션", "1F4E79", ["ARB 앞", "ARB 뒤", "스프링 앞", "스프링 뒤", "차고 앞", "차고 뒤", "패커 앞", "패커 뒤", "3rd 스프링 앞/뒤"]),
    ("댐퍼", "305496", ["슬로우 범프 앞", "슬로우 범프 뒤", "패스트 범프 앞", "패스트 범프 뒤",
                      "슬로우 리바운드 앞", "슬로우 리바운드 뒤", "패스트 리바운드 앞", "패스트 리바운드 뒤"]),
    ("연료", "806000", ["연료", "가상 에너지"]),
    ("기타", "595959", ["그 밖의 세팅"]),
]
AMS2_GROUPS = [
    ("기록", "1F3864", BASE),
    ("주행 중 설정", "385723", ["브레이크 바이어스(앞%)", "ABS", "TC", "ERS 모드"]),
    ("타이어", "7F6000", ["컴파운드", "공기압 앞(kPa·주행 중)", "공기압 뒤(kPa·주행 중)"]),
    ("공력", "2E75B6", ["윙 앞/뒤(0~1)"]),
    ("연료", "806000", ["연료(L)", "탱크(L)"]),
    ("주행 환경", "3A3A3A", ["기온(℃)", "노면(℃)", "비"]),
]
# pixels of the first columns; the rest are 100
WIDTHS = [210, 90, 190, 85, 50, 120, 100]

# every record that was ever saved, one a row, oldest first. Made with the first lap; server/Code.gs does the same
HISTORY_TABS = {"LMU": "LMU 이력", "AMS2": "오모빌2 이력"}
HISTORY_GROUP = ("이력", "1F3864", ["기록일시", "서킷", "클래스", "차량", "랩타임", "단축(초)", "등급", "세션"])
HISTORY_WIDTHS = [120, 210, 90, 190, 85, 70, 50, 100]
HISTORY_FROZEN = 6
GROUP_COLOURS = {g: colour for g, colour, _ in LMU_GROUPS + AMS2_GROUPS}

ALIAS_HEAD = ["게임 (LMU / AMS2)", "종류 (서킷 / 차량)", "게임 속 이름", "시트에 쓸 이름"]
TRACK_HEAD = ["기준 시트의 트랙", "차량 탭에 쓰는 이름 (LMU 탭의 서킷 이름과 같아야 함)", "메모"]
TRACK_NOTES = [
    "차량 탭은 이 목록의 B열 순서대로 트랙을 보여 줍니다. 줄 순서를 바꾸면 모든 차량 탭에 반영됩니다.",
    "출처: Ohne Speed's LMU laptimes spreadsheet, Laptimes 탭",
]
# circuits of the public reference sheet, in its order
TRACKS = [
    "Bahrain (wec)", "Bahrain (endurance)", "Bahrain (outer)", "Bahrain (paddock)", "Barcelona", "Circuit de la Sarthe",
    "Circuit de la Sarthe (straight)", "COTA", "COTA (national)", "Daytona", "Fuji (chicane)", "Fuji (classic)", "Imola",
    "Indianapolis", "Interlagos", "Laguna Seca", "Long Beach", "Monza", "Monza (curvagrande)", "Paul Ricard",
    "Paul Ricard (1A)", "Paul Ricard (1A v2)", "Paul Ricard (1A v2 short)", "Paul Ricard (3A)", "Portimao", "Qatar",
    "Qatar (short)", "Road Atlanta", "Silverstone (GP)", "Silverstone (National)", "Silverstone (International)", "Sebring",
    "Sebring (school)", "Spa", "Watkins Glen", "Watkins Glen (short)",
]
