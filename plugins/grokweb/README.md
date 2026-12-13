# 세션톡 — grok.com/build(클라우드) 연결 (실험판)

grok.com/build 의 클라우드 작업 세션을 세션톡에 연결한다. 구독만으로 동작한다(별도 API 키 없음).
이 클라우드는 `grok` 프로그램이 아니라 저장소의 `.cursor/hooks.json` 훅을 실행하는 환경이다
(〔실측 2026-12-13 · 회장님 계정〕 `grok` 명령·`~/.grok` 없음 · `~/.cursor` 있음 · 훅이 같은 창에서 바로 돎).
그래서 컴퓨터용 Grok 플러그인(`plugins/grok`)과 따로 둔다.

## 가장 쉬운 방법 — 한 줄 붙여 넣기(설치+연결)
1. 세션톡 화면(8889 세션톡 › 더보기 › 세션톡 계정 › **연결 코드 받기**)에서 **«한 줄 복사»** 를 누른다.
2. grok.com/build 작업 창에 그대로 붙여 넣는다. 끝.

그 한 줄은 `install.sh <연결 코드>` 를 실행하고 «10초 뒤 "세션톡 연결 확인" 후속» 을 한 번 걸게 한다. 설치 셸은 대화 번호를 몰라
코드를 세션톡 홈의 보관 파일(`pending_connect.json` · 0600 · 10분 지나면 버림)에 두고, 대화 번호를 아는 다음 훅(입력·턴 끝)이
꺼내 연결한 뒤 바로 지운다. 〔실측 2026-12-13〕 같은 턴 안에서 새로 만든 훅은 그 턴 끝에는 돌지 않고 다음 입력부터 돈다 — 그래서 후속을 건다
(후속이 안 걸리면 아무 말이나 한 번 입력하면 연결된다).
**주의**: 이 방법은 연결 코드가 붙여 넣은 문장에 들어 있어 모델에게 보인다(1회용·10분 만료·몇 초 안에 소모). 모델에 안 보이게 하려면 아래 ①·②·③ 처럼 설치 뒤 `/sessiontalk <코드>` 를 따로 입력한다(훅이 가로챔).

## 설치 ① — Grok Build Marketplace (심사 등재 후 · 권장)
grok.com/build 왼쪽 **Customize** → «SessionTalk» 찾기 → **Install**(사용자 범위). 계정에 한 번 설치하면 클라우드 작업마다 실린다
(공식 문서: «Hosted Cloud Agents load only the plugins installed for your account and team»).
꾸러미 형식: `.cursor-plugin/plugin.json`(이름 `sessiontalk` · Apache-2.0) + `hooks/hooks.json`(`./scripts/st_cursor.sh` 하나 — 훅 이름은 입력의 `hook_event_name` 으로 판별).
〔미확인〕 마켓플레이스로 설치한 플러그인의 훅이 클라우드에서 도는지는 문서에 없다 — 등재 후 실측.

## 설치 ③ — 저장소 방식(마켓플레이스 없이 · 한 번 해 두면 새 작업마다 저절로)
grok.com/build 클라우드는 작업 저장소의 `.cursor/hooks.json` 훅을 실행한다(실측). 그래서 세션톡 파일을 **저장소에 커밋해 두면**
그 저장소로 여는 모든 새 작업에 세션톡이 실린다. 두 가지 중 하나:

- **ⓐ 새 저장소로 시작** — GitHub 에서 시작 저장소 `psfkpy/sessiontalk-grok-starter` 를 열고 **Use this template → Create a new repository**
  (내 계정에 비공개로 만들어도 된다). grok.com/build 에서 그 저장소로 작업을 열면 끝 — 바로 `/sessiontalk <연결 코드>`.
- **ⓑ 쓰던 저장소에 한 번 넣기** — 그 저장소로 grok.com/build 작업을 열고 이 문장을 붙여 넣는다:
  ```
  이 명령을 실행한 뒤, 생긴 .cursor/hooks.json 과 .cursor/sessiontalk 폴더를 "세션톡 연결 추가" 로 커밋하고 푸시해줘: curl -fsSL https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/grokweb/install.sh | SESSIONTALK_KEEP=1 sh
  ```
  다음 작업부터는 설치 없이 `/sessiontalk <연결 코드>` 만.

`SESSIONTALK_KEEP=1` 은 설치 파일을 git 제외 목록에 넣지 않는다(커밋하라고). 업데이트는 같은 문장을 다시 실행해 커밋하면 된다.

## 설치 ② — 등재 전 임시(작업마다)
grok.com/build 에서 작업을 열고 아래 두 가지를 차례로 입력한다.

1. 설치 — 이 문장을 그대로 붙여 넣는다:
   ```
   이 명령을 실행하고 마지막 줄만 알려줘: curl -fsSL https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/grokweb/install.sh | sh
   ```
2. 연결 — 세션톡 화면(`https://3-38-60-10.sslip.io/pm/st/talk`)에서 연결 코드를 받아 입력한다:
   ```
   /sessiontalk <연결 코드>
   ```
   연결 입력은 훅이 막아 모델에 가지 않는다(«세션톡 연결됨(…)» 한 줄만 보인다).

| 입력 | 동작 |
|---|---|
| `/sessiontalk <코드>` · `/sessiontalk` · `status` · `on`/`off` · `leave` | 다른 플러그인과 같다(공통 부품) |
| `/sessiontalk keepalive on [시간]` / `off` | **깨어 있기** — 이 입력은 모델로 보내고, 그 턴이 끝날 때 «`subscribe_timer` 로 3분마다 «세션톡 확인» 후속을 걸어라» 지시를 넣는다. 타이머마다 구독 사용량이 든다. 기본 4시간·최대 24시간 |

## 동작
| 단계 | 훅 | 내용 |
|---|---|---|
| 사용자 입력 | `beforeSubmitPrompt` | `/sessiontalk …` 이면 실행 후 `{"continue": false, "user_message": 결과}` 로 막는다. 아니면 «사용자 턴» 표시 |
| 답 | `afterAgentResponse` | 답 전문(`text`)을 세션 상태에 둔다 |
| 턴 끝 | `stop` | 받아 둔 글이 있으면 `{"followup_message": 글}` → 같은 대화에서 한 실행 더 돈다. 그 실행의 `stop` 이 오면 답을 올린다 |

**수신 확인**: 이 클라우드는 대화 기록 경로를 주지 않고(`transcript_path` = None), 후속 실행에는 입력 훅도 돌지 않는다.
대신 후속 실행의 `stop` 에 `generation_id = "stop-hook-followup:<대화>:<글을 넣은 실행 id>:…"` 가 붙는다(실측).
어댑터는 이것이 **글을 넣은 바로 그 실행 id 로 정확히 이어질 때만** 공통 강한 증거 `engine_followup` 으로 확인한다.
다른 실행으로 이어진 표지·표지 없는 턴은 확인하지 않는다.

## 한계 (정직 표기)
- 실측은 훅 탐침까지다(입력·답·턴 끝 훅 모양과 후속 글 주입). 이 어댑터 전체의 클라우드 왕복은 회장님 계정 실측 전.
- 후속 글 연속 상한(`INJECT_CAP` 4)은 문서값을 못 봐 안전하게 작게 잡았다〔미확인〕.
- 깨어 있기는 모델이 `subscribe_timer` 를 거는 데 기댄다 — 실제로 3분마다 깨는지, 클라우드가 언제 멈추는지는〔미실측〕.
- 외부에서 쉬는 세션을 깨우는 길(웹훅)은 구독만으로는 없다 — 깨어 있기 타이머가 대신한다.
- 새 클라우드 작업(새 VM)마다 설치·연결을 다시 한다.
- `grok.com` 일반 채팅(빌드 모드 포함)에는 훅이 없어 이 방식이 안 된다.

## 시험(개발 저장소 전용 — 이 공개 저장소에는 시험·가짜 본체가 없다)
`python3 -m unittest discover -s sessiontalk_plugin/grokweb/tests -t sessiontalk_plugin/grokweb/tests` — 가짜 본체(`devserver/`)로
설치 → 연결 → 후속 글 주입 → 표지 확인 → 답 업로드, 다른 실행 표지 거부, 연속 상한, 깨어 있기 지시를 본다.
