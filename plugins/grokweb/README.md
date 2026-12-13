# 세션톡 — grok.com/build(클라우드) 연결 (실험판)

grok.com/build 의 클라우드 작업 세션을 세션톡에 연결한다. 구독만으로 동작한다(별도 API 키 없음).
이 클라우드는 `grok` 프로그램이 아니라 저장소의 `.cursor/hooks.json` 훅을 실행하는 환경이다
(〔실측 2026-12-13 · 회장님 계정〕 `grok` 명령·`~/.grok` 없음 · `~/.cursor` 있음 · 훅이 같은 창에서 바로 돎).
그래서 컴퓨터용 Grok 플러그인(`plugins/grok`)과 따로 둔다.

## 설치 ① — Grok Build Marketplace (심사 등재 후 · 권장)
grok.com/build 왼쪽 **Customize** → «SessionTalk» 찾기 → **Install**(사용자 범위). 계정에 한 번 설치하면 클라우드 작업마다 실린다
(공식 문서: «Hosted Cloud Agents load only the plugins installed for your account and team»).
꾸러미 형식: `.cursor-plugin/plugin.json`(이름 `sessiontalk` · Apache-2.0) + `hooks/hooks.json`(`./scripts/st_cursor.sh` 하나 — 훅 이름은 입력의 `hook_event_name` 으로 판별).
〔미확인〕 마켓플레이스로 설치한 플러그인의 훅이 클라우드에서 도는지는 문서에 없다 — 등재 후 실측.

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
