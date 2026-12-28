---
title: LapLogger
---
# LapLogger (랩타임 자동 기록기)

LapLogger는 심레이싱 게임 **르망 얼티밋(Le Mans Ultimate)** 과 **오토모빌리스타2(Automobilista 2)** 의 랩타임을 자동으로 기록하는 무료 윈도우 앱입니다.

- 달리는 동안 세션 베스트랩이 갱신되면 랩타임과 그때의 차량 세팅을 기록합니다.
- 같은 서킷, 같은 차량의 저장된 기록보다 빠를 때만 기록을 바꿉니다.
- 기록은 사용자의 구글시트나 PC의 엑셀 파일에 저장합니다.

[앱 내려받기](https://github.com/jizon85-ui/lmu-laplogger/releases/latest) · [사용 방법](https://github.com/jizon85-ui/lmu-laplogger#readme)

## 구글 계정을 쓰는 이유
기록을 구글시트에 저장하려는 사용자만 구글 계정을 연결합니다. 앱은 사용자의 구글 드라이브에 기록용 시트를 만들고, 그 시트에 랩타임과 세팅을 읽고 씁니다. `drive.file` 권한만 요청하므로 앱이 만들지 않은 다른 파일은 볼 수 없습니다. 구글 계정 없이 엑셀 파일로도 쓸 수 있습니다.

## 안내
- [개인정보처리방침](https://jizon85-ui.github.io/lmu-laplogger/privacy.html)
- [이용약관](https://jizon85-ui.github.io/lmu-laplogger/terms.html)
- 문의: [GitHub Issues](https://github.com/jizon85-ui/lmu-laplogger/issues)

---

## About LapLogger (English)
LapLogger is a free Windows app that records your lap times and car setup from Le Mans Ultimate and Automobilista 2. Records are kept in your own Google Sheet or in an Excel file on your PC.

If you choose Google Sheets, the app asks for one permission, `drive.file`. It creates a spreadsheet in your Google Drive and reads and writes your lap records there. It cannot see files it did not create.

[Privacy policy](https://jizon85-ui.github.io/lmu-laplogger/privacy.html) · [Terms of service](https://jizon85-ui.github.io/lmu-laplogger/terms.html)
