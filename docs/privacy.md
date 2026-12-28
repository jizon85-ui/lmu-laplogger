---
title: LapLogger 개인정보처리방침
---
# LapLogger 개인정보처리방침

시행일: 2026년 12월 29일

[LapLogger](https://jizon85-ui.github.io/lmu-laplogger/)는 사용자의 PC에서 동작하는 앱입니다. 개발자가 운영하는 서버가 없으며, 개발자는 사용자의 기록, 구글 계정 정보, 시트 내용을 받거나 볼 수 없습니다.

## 1. 구글 사용자 데이터
사용자가 [구글시트 연결]을 누르고 허용한 경우에만, 앱은 `drive.file` 권한 하나로 다음 정보를 사용합니다.

| 정보 | 사용 목적 | 저장하는 곳 |
|---|---|---|
| 앱이 만든 기록용 시트의 내용 | 랩타임과 차량 세팅을 읽고 쓰기 | 사용자의 구글 드라이브 |
| 구글 계정의 이메일 주소 | 연결된 계정을 설정 창에 표시하고, 그 계정으로 시트를 열기 | 사용자의 PC (암호화) |
| 로그인 토큰 | 매번 로그인하지 않고 시트에 기록하기 | 사용자의 PC (암호화) |

앱이 만들지 않은 드라이브 파일은 볼 수 없습니다. 이메일 주소와 토큰은 윈도우의 사용자별 암호화(DPAPI)로 저장하며, 로그에 남기지 않습니다.

## 2. PC에 저장하는 정보
- 앱 설정, 아직 저장하지 못한 랩 기록, 동작 로그를 `%APPDATA%\LMU_LapLogger` 폴더에 저장합니다. 로그에는 랩타임, 서킷 이름, 오류 내용이 들어갑니다.
- 엑셀 저장을 고르면 기록은 사용자가 정한 파일에 저장합니다.

## 3. 인터넷으로 보내는 정보
- **구글**: 로그인과 기록용 시트 읽기, 쓰기에 필요한 정보를 구글에 직접 보냅니다.
- **공개 기준 시트**: 등급 계산을 위해 공개된 구글시트를 읽습니다. 사용자의 기록은 보내지 않습니다.
- **GitHub**: 새 버전이 있는지 확인하고 내려받습니다. 사용자의 기록이나 계정 정보는 보내지 않습니다.
- 사용자가 Apps Script로 직접 설정한 경우에는 사용자가 입력한 주소로 기록을 보냅니다.

인터넷에 접속할 때 IP 주소 같은 기본 접속 정보는 구글과 GitHub에 전달되며, 각 회사의 방침에 따라 처리됩니다.

## 4. 제공과 판매
구글 사용자 데이터를 제3자에게 제공하거나 판매하지 않습니다. 광고나 AI 모델 학습에 쓰지 않으며, 사람이 열람하지 않습니다.

LapLogger가 구글 API에서 받은 정보를 사용하고 전송할 때는 제한적 사용 요건을 포함한 [Google API 서비스 사용자 데이터 정책](https://developers.google.com/terms/api-services-user-data-policy)을 준수합니다.

## 5. 보관과 삭제
- 앱 설정의 [연결 해제]를 누르면 PC에 저장된 토큰과 이메일 주소를 지웁니다.
- 구글 쪽 권한은 [구글 계정의 연결된 앱](https://myaccount.google.com/connections)에서 취소할 수 있습니다.
- 기록 시트는 사용자의 파일이므로 연결을 해제해도 남습니다. 구글 드라이브에서 직접 지울 수 있습니다.
- PC에 저장된 나머지 정보는 `%APPDATA%\LMU_LapLogger` 폴더를 지우면 없어집니다.

## 6. 변경과 문의
내용이 바뀌면 이 페이지에 반영하고 시행일을 고칩니다. 문의는 [GitHub Issues](https://github.com/jizon85-ui/lmu-laplogger/issues)로 해 주세요. 누구나 볼 수 있는 곳이므로 개인정보는 적지 마세요.

---

# LapLogger Privacy Policy (English)

Effective date: December 29, 2026

LapLogger runs on your PC. There is no developer-operated server, and the developer never receives your records, Google account information or sheet contents.

**Google user data.** Only if you connect Google Sheets, the app uses a single permission, `drive.file`, to
- create a spreadsheet in your Google Drive and read and write lap times and car setups in it,
- read your email address, to show which account is connected and open the sheet with that account,
- keep sign-in tokens, so you don't have to sign in every time.

The app cannot see Drive files it did not create. The email address and tokens are stored only on your PC, encrypted by Windows for your user account (DPAPI), and are never written to the log.

**Other data on your PC.** Settings, laps waiting to be saved and a log (lap times, circuit names, errors) are kept in `%APPDATA%\LMU_LapLogger`.

**Network.** The app talks directly to Google (sign-in and your sheet), reads a public reference spreadsheet to calculate grades, and checks GitHub for new versions. Your records and account information are not sent to the latter two. If you set up your own Apps Script, records go to the address you entered. Google and GitHub receive basic connection data such as your IP address.

**Sharing.** Google user data is not sold or given to third parties, not used for advertising or to train AI models, and not read by humans. LapLogger's use and transfer of information received from Google APIs adheres to the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including the Limited Use requirements.

**Deletion.** [연결 해제] (Disconnect) in the settings deletes the stored tokens and email address. You can withdraw the permission in [your Google Account](https://myaccount.google.com/connections). The spreadsheet is your own file and stays until you delete it in Google Drive. Deleting `%APPDATA%\LMU_LapLogger` removes everything else.

**Contact.** [GitHub Issues](https://github.com/jizon85-ui/lmu-laplogger/issues) (public, so please leave out personal information).
