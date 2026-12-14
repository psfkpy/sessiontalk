# 세션톡 — ChatGPT 웹 Codex(chatgpt.com/codex) 연결 (실험판)

ChatGPT 웹 Codex 의 클라우드 작업 하나를 세션톡에 연결해, 세션톡 화면에서 보낸 글에 그 작업이 답하게 한다.
구독만으로 동작한다(별도 API 키 없음).

웹 Codex 는 플러그인 훅을 돌리지 않는다. 그래서 이 판은 훅이 없고, 저장소에 든 작은 도구
`.sessiontalk/st_codexweb.py`(파이썬 표준 라이브러리만 씀)를 **에이전트가 직접 실행**한다. 무엇을 언제 실행할지는
저장소 맨 위 `AGENTS.md` 의 «SessionTalk» 구역에 적혀 있다.

## 처음 한 번 — 내 저장소 그대로(포크·시작 저장소 필요 없음)
chatgpt.com/codex › 환경(Environments) › 내 저장소의 환경 › 편집:
1. **설정 스크립트(Setup script)** 칸에 이 한 줄을 넣는다(유지 관리 스크립트 칸이 있으면 거기에도 같은 줄):
   ```
   curl -fsSL https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/codexweb/install.sh | sh
   ```
2. **에이전트 인터넷 접근** 을 켜고 «추가 허용 도메인» 에 `3-38-60-10.sslip.io` 를 넣는다(HTTP 메서드 제한은 끈다).

끝. 그 뒤로는 **매번 작업에 `/sessiontalk <연결 코드>` 만** 보낸다.

- **git 상태를 더럽히지 않는다**: 도구는 `.sessiontalk/`(`.git/info/exclude`)에 깔린다. `AGENTS.md` 는 저장소 맨 위에 있어야
  Codex 가 읽으므로 —
  · 저장소에 `AGENTS.md` 가 없으면 새로 만들고 `.git/info/exclude` 에 `/AGENTS.md` 를 넣는다(추적 밖).
  · 저장소가 `AGENTS.md` 를 추적하면 표지(`<!-- sessiontalk:start/end -->`) 구역을 덧붙이고 `git update-index --skip-worktree AGENTS.md`
    로 «바뀜» 표시를 끈다 → `git status`·`git add -A`·커밋·PR 에 나오지 않는다. 이 작업에서 사용자 `AGENTS.md` 를 고쳐 커밋해야 하면
    `git update-index --no-skip-worktree AGENTS.md` 로 되돌리고 세션톡 구역을 지운 뒤 고친다.
  · 몇 번을 다시 돌려도 결과가 같다(멱등 — 시험: 추적/미추적 `AGENTS.md` 양쪽에서 3번 돌린 뒤 `git status --porcelain` 이 빈 줄).
- **업데이트는 자동**: 설정 스크립트는 새 컨테이너를 만들 때마다 돌아 늘 최신 도구를 깐다. 받은 파일은 검사(비지 않음·파이썬 문법·JSON·
  AGENTS 표지)를 통과해야만 바꿔 놓는다(실패하면 있던 설치 그대로). 공식 문서: «Codex caches container state for up to 12 hours»,
  캐시된 컨테이너를 다시 쓸 때는 유지 관리 스크립트(maintenance script)만 돈다 — 그래서 같은 줄을 유지 관리 스크립트에도 넣으면 캐시 재사용 때도
  최신이 된다. `/sessiontalk status` 는 도구 판을 보이고, 공개 저장소에 새 판이 있으면 한 줄 알린다(확인 상한 2초 · 실패하면 조용히 넘어감 ·
  끄기 `SESSIONTALK_UPDATE_CHECK=0`).
- **연결은 작업마다 한 번**: 같은 작업의 후속 메시지 사이에는 연결이 이어진다(`.sessiontalk/state/`). 새 작업은 새 컨테이너라 상태가 없다 —
  `/sessiontalk <코드>` 를 다시 보낸다. 연결 토큰을 저장소·환경 변수에 넣어 재사용하는 길은 만들지 않았다(토큰 유출).
- 설정 스크립트가 어느 폴더에서 도는지는 문서에 없다〔미확인〕 — 설치기는 git 저장소 안이면 그 맨 위로, 아니면 바로 아래 저장소가 하나뿐일 때
  그리로 옮겨 깐다.
- 작업 안에서 직접 설치해도 된다: `이 명령을 실행해 줘: curl -fsSL …/install.sh | sh`. 설치 파일을 저장소에 커밋해 두는 옛 방식은
  `SESSIONTALK_KEEP=1`(숨김을 하지 않음).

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
- 설정 스크립트로 깐 `AGENTS.md` 는 에이전트가 시작하기 전에 있으므로 그대로 읽힌다고 본다〔실측 전〕. 작업 안에서 직접 설치한 경우
  **진행 중인 작업**이 새 `AGENTS.md` 를 다시 읽는지는 〔미확인〕 — 첫 연결 글에 «AGENTS.md 의 SessionTalk 구역을 읽고 따라 줘» 를 붙인다.

## 파일
| 파일 | 역할 |
|---|---|
| `scripts/st_codexweb.py` | 도구 — `connect` · `wait` · `reply` · `status`(판·새 판 알림 포함) · `leave` · `version` · 판 `TOOL_VERSION` |
| `scripts/stplugin.py` | 공통 부품 사본(`common/stplugin.py` 와 바이트 동일 — `python3 sessiontalk_plugin/tools/sync_common.py codexweb/scripts/stplugin.py --check`) |
| `AGENTS.md` | 저장소 `AGENTS.md` 에 넣는 구역(표지 `<!-- sessiontalk:start/end -->`) |
| `defaults.json` | 본체 주소 |
| `install.sh` | 설치 — 설정 스크립트용(멱등 · git 상태 그대로 · 검사 후 교체). `SESSIONTALK_SRC` 로 받는 곳 바꾸기(시험용 로컬 경로 가능) · 인자로 연결 코드를 주면 설치 뒤 바로 연결(작업 안에서만) |

시험: `python3 -m unittest discover -s sessiontalk_plugin/codexweb/tests -t sessiontalk_plugin/codexweb/tests`
