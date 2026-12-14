# 세션톡 — ChatGPT 웹 Codex(chatgpt.com/codex) 연결 (실험판)

ChatGPT 웹 Codex 의 클라우드 작업 하나를 세션톡에 연결해, 세션톡 화면에서 보낸 글에 그 작업이 답하게 한다.
구독만으로 동작한다(별도 API 키 없음).

웹 Codex 는 플러그인 훅을 돌리지 않는다. 그래서 이 판은 훅이 없고, 저장소에 든 작은 도구
`.sessiontalk/st_codexweb.py`(파이썬 표준 라이브러리만 씀)를 **에이전트가 직접 실행**한다. 무엇을 언제 실행할지는
저장소 맨 위 `AGENTS.md` 의 «SessionTalk» 구역에 적혀 있다.

## 처음 한 번
1. **인터넷 허용** — chatgpt.com/codex › 환경(Environments) › 이 저장소의 환경 › 에이전트 인터넷 접근을 켜고
   허용 도메인에 `3-38-60-10.sslip.io` 를 더한다. (기본은 꺼짐 — 이것이 없으면 연결이 «본체에 닿지 못함» 으로 실패한다.)
2. **도구 넣기** — 둘 중 하나:
   - ⓐ **시작 저장소** `psfkpy/sessiontalk-codex-starter` 를 GitHub 에서 **Use this template** 로 내 저장소로 만든다
     (비공개도 된다). 그 저장소로 Codex 작업을 열면 도구와 `AGENTS.md` 가 이미 들어 있다.
   - ⓑ **쓰던 저장소에 넣기** — 그 저장소로 Codex 작업을 열고 이 문장을 보낸다:
     ```
     이 명령을 실행해 줘(세션톡 연결 도구 설치): curl -fsSL https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/codexweb/install.sh | SESSIONTALK_KEEP=1 sh
     그다음 생긴 AGENTS.md 와 .sessiontalk/ 를 "세션톡 연결 추가" 로 커밋해 줘.
     ```
     커밋해 두면 다음 작업부터는 설치 없이 바로 연결만 하면 된다. `SESSIONTALK_KEEP=1` 을 빼면 이번 작업에만 설치하고
     `.git/info/exclude` 로 커밋에서 뺀다. ⚠ 설치에는 `raw.githubusercontent.com` 도 허용 도메인에 있어야 한다
     (Codex 의 «common dependencies» 프리셋에 GitHub 가 들어 있는지 **〔미확인〕**).

## 쓰는 법
| 이 작업에 보내는 글 | 하는 일 |
|---|---|
| `/sessiontalk <코드>` (또는 `세션톡 연결 <코드>`) | 세션톡 화면에서 받은 연결 코드(`stc_…` · 1회용 · 10분)로 연결하고 곧바로 **대기 모드**로 들어간다 |
| `/sessiontalk wait` (또는 `세션톡 대기 모드`) | (턴이 끝나 있으면) 대기를 다시 시작한다 — 받은 글마다 짧게 답하고 다시 기다린다 |
| `/sessiontalk wait off` (또는 `/sessiontalk off` · `세션톡 대기 끝`) | 대기를 멈춘다 |
| `/sessiontalk status` · `/sessiontalk leave` | `status` · `leave` |

명령은 Claude Code·Grok 웹과 같은 `/sessiontalk` 한 벌이다. 괄호 안 옛 한국어 말도 같은 뜻으로 받지만, 도구 출력·안내는 `/sessiontalk` 꼴만 쓴다.

에이전트가 보는 출력(정확한 문구):
- 연결 성공: `세션톡 연결됨(계정 … · 세션 <저장소>·cw-xxxxx)` + `다음: 세션톡 대기 모드로 들어가세요 — …wait 를 실행하고 그 출력의 안내를 따르세요.`
  + `사용자 안내: 대기 끄기 /sessiontalk wait off · 다시 켜기 /sessiontalk wait · 상태 /sessiontalk status · 떠나기 /sessiontalk leave`
- 글 도착: `===== 세션톡 글 (답 번호 d…) =====` 블록 — 본문 + 답 보내는 `reply` heredoc 명령
- 답 보냄: `보냄 · 다시 기다리세요: python3 .sessiontalk/st_codexweb.py wait`
- 시간 끝(기본 10분): `대기 시간 끝 — 같은 명령을 다시 실행해 계속 기다리세요`
- 연결 안 됨: `세션톡에 연결돼 있지 않습니다 — 대기를 멈추고 턴을 끝내세요. 사용자에게: … «/sessiontalk <코드>» 를 보내라고 알려 주세요.`
- 글 블록 끝: `사용자가 «/sessiontalk wait off» 라고 하기 전에는 스스로 턴을 끝내지 마세요.`

## 상태는 어디에
`.sessiontalk/state/`(저장소 작업 폴더 안) — 토큰(`auth.json`)·세션 키(`codexweb.json`, `cw-`+난수)·받은 글.
같은 작업의 후속 메시지 사이에는 VM·파일이 남으므로(약 7일) 연결이 이어진다. `$HOME` 이 남는지는 〔미확인〕이라 쓰지 않는다.
`state/` 에는 `.gitignore`(`*`)를 두고 `.sessiontalk/.gitignore` 에도 `state/` 를 적어 **커밋·PR 에 들어가지 않는다**.
**새 작업**은 새 VM 이라 상태가 없다 — 작업마다 연결 코드로 한 번 연결한다.
다른 곳에 두려면 환경변수 `SESSIONTALK_HOME`.

## 한계(정직하게)
- **깨우기 없음** — 바깥에서 작업을 깨울 수 없다. 글은 에이전트가 `wait` 를 되풀이하는 동안에만 받는다. 작업의 턴이 끝나면
  (에이전트가 멈췄거나 플랫폼이 턴을 끝냄) 같은 작업에 `/sessiontalk wait` 를 다시 보내야 이어진다.
- 한 번의 `wait` 는 기본 10분(최대 115분 · `--max-min`). 〔실측〕 셸 `sleep 120` 은 끝까지 돌았다. 한 턴이 얼마나 오래
  이어질 수 있는지(대기 되풀이 상한)는 **〔미실측〕**.
- **연속 자동 답 상한**(기본 8 · 하루 100 — 공통 부품): 웹 Codex 에는 «사용자 입력» 신호가 없다. 그래서 사용자 활동으로
  치는 것은 ① `connect` ② 사용자가 직접 `/sessiontalk wait` 를 보낸 뒤 에이전트가 첫 `wait` 에 붙이는 `--resume` 둘뿐이다.
  상한에 닿으면 `wait` 가 받은 글을 꺼내지 않고 «대기를 멈추고 턴을 끝내세요 … «/sessiontalk wait» 를 보내라고 알려 주세요» 를
  찍는다. `--resume` 은 에이전트의 **자기 신고**라 강제력은 AGENTS.md 규칙만큼이다(기계 강제 아님).
- 연결 코드는 사용자가 보낸 글에 들어 있어 모델에게 보인다(1회용·10분·연결 즉시 소모). 출력에서는 가린다.
- 웹 Codex 는 «외부 서버 API 를 GET/POST 로 찔러 보라» 처럼 보이는 요청을 거절한 적이 있다(실측). 그래서 이 판은
  «저장소에 문서화된 도구를 실행» 하는 모양으로 만들었고, `AGENTS.md` 가 세션톡이 사용자 자신의 서비스임을 설명한다.
  그래도 거절되면 `/sessiontalk <코드>` 대신 `AGENTS.md 의 SessionTalk 규칙대로 연결해 줘: <코드>` 처럼 보내 본다 — **〔미확인〕**.
- 새로 만든 `AGENTS.md` 를 **진행 중인 작업**이 다시 읽는지는 〔미확인〕 — ⓑ 를 이번 작업에만 설치한 경우 첫 연결 글에
  «AGENTS.md 의 SessionTalk 구역을 읽고 따라 줘» 를 붙이는 것이 안전하다.

## 파일
| 파일 | 역할 |
|---|---|
| `scripts/st_codexweb.py` | 도구 — `connect` · `wait` · `reply` · `status` · `leave` |
| `scripts/stplugin.py` | 공통 부품 사본(`common/stplugin.py` 와 바이트 동일 — `python3 sessiontalk_plugin/tools/sync_common.py codexweb/scripts/stplugin.py --check`) |
| `AGENTS.md` | 저장소 `AGENTS.md` 에 넣는 구역(표지 `<!-- sessiontalk:start/end -->`) |
| `defaults.json` | 본체 주소 |
| `install.sh` | 설치(`SESSIONTALK_SRC` 로 받는 곳 바꾸기 — 시험용 로컬 경로 가능 · 인자로 연결 코드를 주면 설치 뒤 바로 연결) |

시험: `python3 -m unittest discover -s sessiontalk_plugin/codexweb/tests -t sessiontalk_plugin/codexweb/tests`
