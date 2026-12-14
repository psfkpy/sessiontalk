# 세션톡 — grok.com/build(클라우드) 연결 (실험판)

grok.com/build 의 클라우드 작업 세션을 세션톡에 연결한다. 구독만으로 동작한다(별도 API 키 없음).
이 클라우드는 `grok` 프로그램이 아니라 저장소의 `.cursor/hooks.json` 훅을 실행하는 환경이다
(〔실측 2026-12-13 · 회장님 계정〕 `grok` 명령·`~/.grok` 없음 · `~/.cursor` 있음 · 훅이 같은 창에서 바로 돎).
그래서 컴퓨터용 Grok 플러그인(`plugins/grok`)과 따로 둔다.

## 쓰는 법 — 명령은 `/sessiontalk` 한 벌(Claude Code·웹 Codex 와 같다)
1. **설치(저장소마다 한 번 · 코드 없음)** — 세션톡 화면(8889 세션톡 › 더보기 › 세션톡 계정 › Grok 웹)의 **«설치 한 줄 복사»** 를
   grok.com/build 작업 창에 붙여 넣는다:
   ```
   이 명령을 실행해 줘: curl -fsSL https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/grokweb/install.sh | sh
   ```
2. **연결** — **«연결 코드 받기»** 로 받은 줄을 그대로 입력한다:
   ```
   /sessiontalk <연결 코드>
   ```
   입력 훅이 그 자리에서 연결하고(코드 소모), 입력은 모델로 통과시킨다. 그 턴이 끝나면 턴 끝 훅이 «연결 상태 + 대기 지시»를
   후속 글로 넣어 **대기 모드**(아래)로 저절로 들어간다. 추가 입력은 없다.
3. 대기 끄기 `/sessiontalk wait off` · 다시 켜기 `/sessiontalk wait` · 상태 `/sessiontalk status` · 떠나기 `/sessiontalk leave`.

| 입력 | 동작 |
|---|---|
| `/sessiontalk <코드>` | 연결 + 대기 모드 자동 진입. 실패하면 입력을 막고(`continue:false`) 실패 한 줄만 보인다 |
| `/sessiontalk wait` · `/sessiontalk wait on` (옛 말 `세션톡 대기 모드`) | 대기 모드 켬/다시 켬 |
| `/sessiontalk wait off` (옛 말 `세션톡 대기 끝`) | 대기 모드 끔 |
| `/sessiontalk status` · `on`/`off` · `leave` · `/sessiontalk`(재연결) | 다른 플러그인과 같다(공통 부품) — 입력을 막고 결과 한 줄만 보인다 |
| `/sessiontalk keepalive on [시간]` / `off` | **깨어 있기**(아래 표) |

**왜 연결 입력을 모델로 보내나**: 입력 훅(`beforeSubmitPrompt`)은 글을 통과/차단만 할 수 있다(바꿔 쓰기·모델용 덧글 칸 없음).
막으면 모델 턴이 안 돌아 턴 끝 훅도 없고, 대기 지시(타이머 걸기·`wait` 실행)를 넣을 길이 없다. 그래서 연결이 **성공한 경우에만**
통과시킨다. 모델은 `/sessiontalk stc_…` 를 보게 되지만 그 코드는 훅이 이미 써 버린 1회용이라 다시 쓸 수 없다 — 후속 글이
«그 코드를 다시 쓰거나 되풀이하지 말라» 고 알린다. 연결 턴이 끝나기 전에 사용자가 다른 글을 쓰면 대기 지시는 거두고(보통 전달로 돈다)
`/sessiontalk wait` 로 다시 켠다.

### 고급 — 한 번에 설치+연결(옛 한 줄)
`… install.sh | sh -s -- <연결 코드>` 는 지금도 된다. 설치 셸은 대화 번호를 몰라 코드를 세션톡 홈의 보관 파일(`pending_connect.json` · 0600 ·
10분 지나면 버림)에 두고, 대화 번호를 아는 다음 훅(입력·턴 끝)이 꺼내 연결한 뒤 바로 지운다. 〔실측 2026-12-13〕 같은 턴 안에서 새로 만든 훅은
그 턴 끝에는 돌지 않고 다음 입력부터 돈다 — 그래서 이 길은 따로 타이머(`sessiontalk-wait`)를 걸게 해야 대기로 이어진다
(안 이어지면 `/sessiontalk wait` 를 한 번 입력). 기본 길은 위의 `/sessiontalk <코드>` 다.

## 설치 ① — Grok Build Marketplace (심사 등재 후 · 권장)
grok.com/build 왼쪽 **Customize** → «SessionTalk» 찾기 → **Install**(사용자 범위). 계정에 한 번 설치하면 클라우드 작업마다 실린다
(공식 문서: «Hosted Cloud Agents load only the plugins installed for your account and team»).
꾸러미 형식: `.cursor-plugin/plugin.json`(이름 `sessiontalk` · Apache-2.0) + `hooks/hooks.json`(`./scripts/st_cursor.sh` 하나 — 훅 이름은 입력의 `hook_event_name` 으로 판별).
〔미확인〕 마켓플레이스로 설치한 플러그인의 훅이 클라우드에서 도는지는 문서에 없다 — 등재 후 실측.

## 설치 ③ — 저장소 방식(마켓플레이스 없이 · 한 번 해 두면 새 작업마다 저절로)
grok.com/build 클라우드는 작업 저장소의 `.cursor/hooks.json` 훅을 실행한다(실측). 그래서 세션톡 파일을 **저장소에 커밋해 두면**
그 저장소로 여는 모든 새 작업에 세션톡이 실린다(그 뒤로는 `/sessiontalk <연결 코드>` 만). 두 가지 중 하나:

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
   «세션톡 연결됨(…)» + «세션톡 대기 모드 켬 — … (끄려면 /sessiontalk wait off)» 가 보이고, 그 턴 끝에 대기 모드로 들어간다.

| 입력 | 동작 |
|---|---|
| `/sessiontalk keepalive on [시간]` / `off` | **깨어 있기** — 이 입력은 모델로 보내고, 그 턴이 끝날 때 «`subscribe_timer` 로 3분마다 «세션톡 확인» 후속을 걸어라» 지시를 넣는다. 타이머마다 구독 사용량이 든다. 기본 4시간·최대 24시간 |

## 세션톡 대기 모드 — 사용자 입력 없이 받은 글에 답하기
기본 동작은 «대화가 끝날 때» 받은 글을 넣는 것이라, 아무도 입력하지 않으면 답이 없다. 대기 모드는 Grok 창 하나를 세션톡 전용으로 둔다.

| 입력(사용자) | 동작 |
|---|---|
| `/sessiontalk wait` (옛 말 `세션톡 대기 모드` · 연결 직후에는 저절로) | 켬. 입력은 모델로 가고(입력 훅은 글을 바꿔 쓸 수 없다 — 통과/차단만), 그 턴이 끝날 때 턴 끝 훅이 정확한 지시를 후속 글로 넣는다 |
| `/sessiontalk wait off` (옛 말 `세션톡 대기 끝`) | 끔. 돌고 있는 `wait` 는 다음 확인(약 2초) 때 멈추고, 턴 끝에 «타이머 해제» 지시를 넣는다. 그 뒤 `wait` 는 «꺼져 있음» 만 답한다 |

모델이 하는 일(후속 지시·`wait` 출력이 매번 다시 알려 준다):
1. `subscribe_timer` — 이름 `sessiontalk-wait`, `delaySeconds` 60, 반복, 프롬프트 `세션톡 대기 모드(/sessiontalk wait) — 셸에서 python3 .cursor/sessiontalk/st_cursor.py wait 를 실행하고 그 출력의 안내를 따르세요`
   (대기 고리가 끊겨 에이전트가 쉬면 타이머가 다시 연다 · 같은 이름이면 다시 걸지 않는다 · 첫 줄 «세션톡 대기 모드» 를 입력 훅이 `/sessiontalk wait` 와 같은 뜻으로 받는다).
2. `python3 .cursor/sessiontalk/st_cursor.py wait [--max-min N]` — 받은 글이 올 때까지 막고 있다(약 2초마다 본체 엿보기 · 기본 55분 · 최대 115분).
   글이 오면 `===== 세션톡 글 (답 번호 d…) =====` 블록(글·보낸 이·reply 명령)을 찍고 끝난다. 시간이 다 되면 `대기 시간 끝 — 같은 명령을 다시 실행해 계속 기다리세요` 한 줄.
3. 답은 표준 입력으로: `python3 .cursor/sessiontalk/st_cursor.py reply d… <<'ST_REPLY_END'` … `ST_REPLY_END` → `보냄`. 다시 2.

규칙: 받기·임대(holding)·전달 기록·확인(ack delivered)·결속·조각 나눔 올리기는 훅 경로와 같은 공통 부품 함수다. 확인은 `reply` 때 한다
(공통 강한 증거 이름 중 가장 가까운 `engine_followup` 을 쓴다 — 공통 부품은 고치지 않았다). `reply` 는 그 전달에 «답함» 을 적어 두어,
긴 턴이 끝날 때 턴 끝 훅이 같은 답을 또 올리지 않는다. 답 전에 `wait` 를 다시 돌리면 같은 글이 같은 답 번호로 다시 찍힌다. `wait` 가 둘 돌면 나중 것이 이어받는다.
사용자가 다른 글을 입력하면(입력 훅이 돌 때) `wait` 는 멈추라고 알리고 끝난다. 셸 명령은 대화 번호를 모르므로 훅이 마지막으로 본 대화(`grokweb_last.json`)를 쓴다(`--session <대화>` 로 지정 가능).

한계(정직 표기): 그록 한 턴·한 세션의 상한(몇 시간·몇 번의 도구 호출까지 이어지는지)은〔미실측〕. 타이머가 언제까지 살아 있는지(만료)는〔모름〕.
대기 중 사용자가 입력하면 그 글이 바로 입력 훅을 거치는지(아니면 턴이 끝날 때까지 줄 서는지)는〔미실측〕— 안 되면 정지 버튼으로 멈춘다.
연속 자동 답 상한(`consecutive_max` 8 · 사용자 입력 때 0으로)에 닿으면 `wait` 는 글을 더 꺼내지 않고 그 사실을 알린다.

## 동작
| 단계 | 훅 | 내용 |
|---|---|---|
| 사용자 입력 | `beforeSubmitPrompt` | `/sessiontalk …` 이면 실행 후 `{"continue": false, "user_message": 결과}` 로 막는다 — 단 연결 성공(`/sessiontalk <코드>`)·`wait`·`keepalive` 는 `continue: true`(턴 끝 훅이 지시를 넣어야 한다). 아니면 «사용자 턴» 표시 |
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

## 시험(개발 저장소 전용)
`python3 -m unittest discover -s sessiontalk_plugin/grokweb/tests -t sessiontalk_plugin/grokweb/tests` — 가짜 본체(`devserver/`)로
설치 → 연결 → 후속 글 주입 → 표지 확인 → 답 업로드, 다른 실행 표지 거부, 연속 상한, 깨어 있기 지시,
`/sessiontalk <코드>` → 대기 모드 자동 진입·연결 실패 시 막힘·`/sessiontalk wait`/`wait off`/옛 말, 대기 모드(마법 입력·후속 지시·wait 막힘/시간 끝/연결 안 됨·reply 한 번만·턴 끝 이중 올림 없음·따옴표·줄바꿈 답)를 본다.
