# 선생님용 MCP 모음 (한글 · 구글)

Claude Code에서 **한글(hwp/hwpx) 문서**와 **구글 시트·드라이브**를 다룰 수 있게 해 주는 MCP 서버 모음입니다.
이 폴더를 VS Code로 열면 `.mcp.json` 이 자동으로 읽혀 아래 4개가 연결됩니다.

| 이름 | 하는 일 | 필요한 것 |
|---|---|---|
| `hwp` | 한글 문서 읽기·만들기·고치기 (공개 패키지 [hwp-mcp](https://pypi.org/project/hwp-mcp/)) | 한컴오피스 한글 |
| `hwp-page` | 쪽 방향·여백·글자 크기, 「1) 가. -」 내어쓰기, 표의 짧은 말 가운데 정렬 | 한컴오피스 한글 |
| `google-sheets` | 구글 시트 읽기·쓰기, 시트 만들기, Apps Script | 구글 로그인 (아래 3번) |
| `google-drive` | 구글 문서·슬라이드 만들기·고치기, 드라이브 파일 목록 | 구글 로그인 (아래 3번) |

윈도우 PC에서만 시험했습니다. 한글 MCP는 한컴오피스 한글이 깔린 컴퓨터에서만 동작합니다.

---

## 1. 준비물 설치 (처음 한 번)

1. [VS Code](https://code.visualstudio.com/) 를 설치하고, 확장 탭에서 **Claude Code** 를 설치합니다.
2. [Git](https://git-scm.com/download/win) 을 설치합니다 (설치 중 묻는 것은 전부 기본값으로 [Next]).
3. **uv** 를 설치합니다. 시작 메뉴에서 «PowerShell» 을 열고 아래를 붙여넣은 뒤 Enter:
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
   끝나면 PowerShell 창을 닫았다 다시 여세요.

## 2. 이 저장소 받기

PowerShell 에서 (바탕화면에 받는 예):
```powershell
cd $HOME\Desktop
git clone https://github.com/ghtjdgka-lab/teacher-mcp.git
```
VS Code → [파일] → [폴더 열기] → 바탕화면의 `teacher-mcp` 폴더를 고릅니다.

> Claude Code 에게 «README 보고 설정 도와줘» 라고 해도 됩니다.

## 3. 구글 로그인 설정 (구글 MCP를 쓸 때만)

구글은 사람마다 자기 «OAuth 클라이언트»가 있어야 합니다. 처음 한 번만 하면 됩니다.

1. [구글 클라우드 콘솔](https://console.cloud.google.com/) 에 들어가 새 프로젝트를 만듭니다.
2. [API 및 서비스] → [라이브러리] 에서 아래 5개를 각각 검색해 **[사용]** 을 누릅니다.
   Google Sheets API · Google Drive API · Google Docs API · Google Slides API · Apps Script API
3. [OAuth 동의 화면] 을 «외부» 로 만들고, [테스트 사용자] 에 **본인 구글 주소**를 넣습니다.
4. [사용자 인증 정보] → [사용자 인증 정보 만들기] → [OAuth 클라이언트 ID] → 유형 **데스크톱 앱** → 만들기.
   만든 뒤 나오는 창에서 **[JSON 다운로드]** 를 누릅니다.
5. 받은 파일(`client_secret_….json`)의 이름을 **`credentials.json`** 으로 바꿔 이 폴더의 **`.claude\google-mcp\`** 안에 넣습니다.
6. VS Code 에서 [터미널] → [새 터미널] 을 열고 아래를 실행합니다. 브라우저가 뜨면 본인 구글 계정으로 [허용]:
   ```powershell
   uv run --no-project --with-requirements mcp/google-sheets/requirements.txt python -c "import sys; sys.path.insert(0, 'mcp/google-sheets'); import server; server.creds(); print('로그인 완료')"
   ```
   «로그인 완료» 가 나오면 `.claude\google-mcp\token.json` 이 생깁니다. `credentials.json` 과 `token.json` 은 **절대 남에게 주거나 깃에 올리지 마세요** (`.gitignore` 로 막아 두었습니다).
   «확인되지 않은 앱» 화면이 나오면 [고급] → [(프로젝트 이름)(으)로 이동] 을 누르면 됩니다.

## 4. 연결 확인

1. VS Code 를 **완전히 껐다 다시 켭니다** (MCP 목록은 켤 때 한 번만 읽힙니다).
2. Claude Code 창에서 `/mcp` 를 입력합니다. 처음에는 «이 폴더의 MCP 서버를 쓸까요?» 를 물으면 허용합니다.
3. `hwp` · `hwp-page` · `google-sheets` · `google-drive` 가 보이면 끝입니다.

## 안 될 때

- **잘못하신 게 아닙니다.** 대부분 아래 중 하나입니다.
- `/mcp` 목록에 안 보임 → VS Code 를 껐다 켰는지, `uv` 를 설치한 뒤 PowerShell·VS Code 를 다시 열었는지 확인하세요.
- 구글 서버만 실패 → `.claude\google-mcp\credentials.json` 이 있는지(이름 끝이 `.json.json` 이 아닌지), 3-6 단계를 했는지 확인하세요.
- 한글 서버만 실패 → 한컴오피스 한글이 설치되어 있는지 확인하세요. 처음 쓸 때 한글 «보안 승인» 창이 뜨면 [모두 허용] 을 누르세요.
