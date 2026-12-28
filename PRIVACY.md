# 개인정보 처리 안내 (랩타임 자동 기록기 / LapLogger)

LapLogger는 사용자의 PC에서만 동작하는 앱입니다. 개발자가 운영하는 서버가 없고, 개발자는 사용자의 기록, 구글 계정, 시트 내용을 받거나 볼 수 없습니다.

## 구글 계정으로 하는 일
[구글시트 연결]을 누르고 허용하면 앱은 `drive.file` 권한 하나만 받습니다. 이 권한으로는 **앱이 직접 만든 파일만** 볼 수 있습니다.

- 내 구글 드라이브에 기록용 시트 하나를 만들고, 랩타임과 차량 세팅을 그 시트에 읽고 씁니다.
- 연결된 계정을 설정 창에 보여 주기 위해 이메일 주소를 읽습니다.
- 드라이브의 다른 파일은 볼 수 없습니다.

## 저장하는 곳
- 로그인 정보(토큰)와 이메일 주소는 사용자의 PC에만, 윈도우의 사용자별 암호화(DPAPI)로 저장합니다. 로그에는 남기지 않습니다.
- 기록은 사용자의 구글시트에 저장합니다. 아직 보내지 못한 기록은 PC에 보관했다가 보냅니다.
- 구글에서 받은 정보를 다른 사람이나 서비스에 넘기지 않으며, 광고나 AI 학습에 쓰지 않습니다.

## 지우는 방법
- 앱 설정의 [연결 해제]를 누르면 PC에 저장된 로그인 정보를 지웁니다.
- 구글 쪽 권한은 [구글 계정의 연결된 앱](https://myaccount.google.com/connections)에서 지울 수 있습니다.
- 기록 시트는 사용자의 파일이므로 구글 드라이브에서 직접 지우면 됩니다.

문의: [GitHub Issues](https://github.com/jizon85-ui/lmu-laplogger/issues)

---

## Privacy policy (English)
LapLogger runs only on your PC. There is no developer-operated server, and the developer never receives your records, account or sheet contents.
With your consent the app uses a single Google permission, `drive.file`, to create one spreadsheet in your Google Drive and to read and write lap records in it. It cannot see any other file. It reads your email address only to show which account is connected.
Sign-in tokens and the email address are stored only on your PC, encrypted by Windows for your user account (DPAPI). Google user data is not shared, sold, or used for advertising or AI training.
Use [연결 해제] (Disconnect) in the settings to delete the stored sign-in, and [your Google Account](https://myaccount.google.com/connections) to remove the permission.
