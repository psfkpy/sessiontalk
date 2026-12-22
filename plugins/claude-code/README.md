# 세션톡 — Claude Code 플러그인 (시제품)

이 Claude Code 세션을 세션톡에 연결한다. 세션톡에서 온 글이 이 세션의 입력으로 들어오고, 이 세션의 답이 세션톡으로 올라간다.
공통 규격 `../spec/PROTOCOL.md` · 공통 부품 설명 `../README.md`.

**모델 API 를 쓰지 않는다.** 답은 이 세션이 사용자의 구독 로그인으로 만든다. 플러그인·세션톡 본체는 모델을 부르지 않고
모델 API 키를 받지 않는다. 글을 기다리는 동안에는 모델 사용이 없다(비용 0). 세션톡에서 온 글에 답하는 것은
이 창에서 직접 물은 것과 똑같이 구독 한도에서 나간다.

상태: **시제품 — 실제 Claude Code 세션에서 돌려 본 적이 없다.** 아래 «실측» 절이 비어 있는 동안 «된다»는 문서와 시험(가짜 본체 + 훅 스크립트 하위 프로세스) 기준이다.

## 폴더
```
claude/
  .claude-plugin/plugin.json      매니페스트(name = sessiontalk)
  skills/sessiontalk/SKILL.md     `/sessiontalk` — 본문은 «훅이 낸 결과 한 줄을 그대로 답하라» 뿐(셸 실행·인자 치환 없음)
  hooks/hooks.json                SessionStart · SessionEnd · UserPromptExpansion · UserPromptSubmit · Stop(동기 1 + asyncRewake 1)
  scripts/st_hook.py              훅 진입점(얇은 어댑터)
  scripts/stplugin.py             공통 부품 **사본**(정본 ../common/stplugin.py — 직접 고치지 말 것)
  defaults.json                   본체 주소 기본값
```

## 설치 (개발용)
```bash
claude --plugin-dir <이 claude/ 폴더의 경로>
```
- 필요한 것: `python3`(표준 라이브러리만 — 시험한 판은 3.12 하나, 더 낮은 판은 미확인)이 PATH 에 있을 것. 다른 설치물 없음.
- 마켓 설치(`claude plugin marketplace add` → `claude plugin install`)는 추후.
- 설정 파일(`~/.claude/settings.json`)을 건드리지 않는다. 플러그인을 빼면 흔적은 `~/.sessiontalk/` 뿐이다.
- 매니페스트 점검: `claude plugin validate <이 폴더>`(모델을 부르지 않는 검사 명령 — 이번 작업에서는 실행하지 않았다).

## 사용
| 입력 | 동작 |
|---|---|
| `/sessiontalk <연결 코드>` | 코드 교환 → 토큰 저장(`~/.sessiontalk/auth.json` 0600) → 이 세션 등록 → `세션톡 연결됨(계정 … · 세션 …)` 한 줄. **입력은 모델로 가지 않는다**(아래 ①) |
| `/sessiontalk` | 등록돼 있으면 상태 한 줄. 이 컴퓨터에 토큰이 있고 이 세션만 미등록이면 **코드 없이 등록** |
| `/sessiontalk status` | 연결 여부·중계 켜짐/꺼짐·받은 글 대기·확인 대기·보낼 글 대기·마지막 왕복 |
| `/sessiontalk off` / `on` | 이 세션의 중계 끄기/켜기(등록은 유지) |
| `/sessiontalk leave` | 이 세션 등록 해제 |
| `/sessiontalk mirror on` / `off` | (규격 밖 편의) 세션톡 글의 답뿐 아니라 이 세션의 모든 답을 올릴지. 기본 off |
| `/sessiontalk keepalive on [시간] [once]` / `off` / `status`(=인자 없음) | **깨어 있기**(클라우드·웹 세션용 · 0.6.12 부터 연결하면 기본 켜짐 — 끄기는 `off`). 켜면 세션이 **haiku 배경 에이전트**를 하나 띄우고, 그 에이전트가 `st_hook.py keepalive-beat` 를 되풀이한다(한 번에 100초 기다렸다 CONTINUE/STOP). 메인 모델은 에이전트를 띄우는 한 턴과 에이전트가 끝났다는 알림 한 턴만 쓰고, 주기 활동은 haiku 사용량이다. 시간 기본 4·최대 24. 끄기·시간 끝·다시 켜기(새 id)면 에이전트가 STOP 을 받고 스스로 끝난다. 인자 없이 치면 마지막 신호 시각을 보여 준다 |

**연결 = 곧바로 상주(0.6.12 · 2026-12-22)**: `/sessiontalk <코드>` 로 새로 연결되면 깨어 있기가 기본값(24시간 · 끌 때까지 자동 연장)으로
함께 켜지고, 연결 확인 턴이 대기 작업(`keepalive-hold`)을 띄운다 — 사용자가 `keepalive on` 을 따로 칠 필요가 없다. 그 턴이 놓치면 Stop 훅이
다시 띄우라고 막는다(재무장 상한 3회). 쓰는 양 = 약 2시간(115분)마다 메인 한 턴. 끄기: 그 세션은 `/sessiontalk keepalive off` ·
이 컴퓨터의 새 연결 전부는 설정 `keepalive_on_connect: false`(config.json — 종전 동작).

**깨어 있기 0.6.0(2026-12-18)**: haiku 배경 에이전트를 쓰지 않는다. `keepalive on [시간(기본 24 · 최대 168)]` 을 켜면 세션이 Bash 백그라운드 작업 `st_hook.py keepalive-hold` 를 하나 띄운다(망을 쓰지 않고 기다리기만 한다). 작업은 약 115분 뒤 «REARM» 으로 끝나고, 완료 알림이 연 턴의 Stop 훅이 «대기 작업이 없다» 를 보고 같은 명령을 다시 띄우게 한다(모델 판단 없이 훅이 지시 · 연달아 3번까지). 메인 모델 사용은 약 2시간에 한 턴이다. 받은 글로 세션을 깨우는 일은 그대로 Stop 의 대기 훅(`wait`)이 한다. 위 표의 «haiku 배경 에이전트» 설명과 아래 실측은 0.5.x 기록이다. 근거 실측〔2026-12-17 · 클라우드(웹) Claude Code〕: 턴 없이 백그라운드 작업만 도는 약 1시간 반 동안 VM 이 멈추지 않았고(10초 간격 기록의 최장 간격 11초), 작업 완료 알림이 사용자 입력 없이 새 턴을 열었다. 〔미확인〕 0.6.0 자체의 클라우드 24시간 연속 실측.

**깨어 있기 자동 연장 0.6.9(2026-12-19 · 회장님 지시 «맥스 시간이 끝나면 다시 켜서 24시간 상주»)**: 켠 시간(기본 24 · 한 주기 최대 168)이 끝나도
꺼지지 않고 **같은 길이로 스스로 연장**한다 — 끄는 방법은 `/sessiontalk keepalive off` 하나다. 〔실사례〕 12-18 10:24 KST 에 24시간으로 켠 세션 둘이
12-19 10:24 에 «STOP 깨어 있기 시간이 끝났습니다» 로 끝나 잠들었다(그 뒤 아무도 다시 켜지 않음).
- 연장은 상태 파일(`keepalive_until`) 한 줄 고치기라 **모델 턴을 쓰지 않는다**: 돌고 있는 `keepalive-hold` 가 만료를 보면 그 자리에서 연장하고 계속 돈다
  (같은 id — 다시 띄울 필요 없음). hold 가 없던 경우(강제 종료·VM 멈춤 뒤)는 다음 Stop 훅이 연장한 뒤 기존 REARM 경로(«같은 명령을 다시 띄워라»)를 탄다.
- 연장하지 않는 경우: `keepalive off`(즉시) · `once` 로 켬 · 세션톡 연결 해제(`off`/`leave`) · 재등록 필요(`needs_relink`) · 세션 끝(SessionEnd). 이때 hold 는
  `STOP 깨어 있기 시간이 끝났습니다 — <이유>` 로 끝난다.
- **`keepalive on [시간] once`** = 한 번만(0.6.8 까지의 동작) — 쓰는 양을 정해 두고 싶을 때(예: 밤새 한 번만). 순서는 `on once 8` 도 된다.
- 기록·표시: 상태에 `keepalive_hours`(주기)·`keepalive_auto`·`keepalive_on_at`(처음 켠 시각)·`keepalive_renewals`(연장 횟수)·`keepalive_renewed_at`, 사건 기록 `keepalive_renew`.
  `/sessiontalk keepalive status`(또는 인자 없음) → `켜짐(… · 자동 연장 N회(24시간씩) · 켠 지 X시간 · 대기 작업 신호 …)`.
- 새 상수는 없다: 주기 = 켤 때 준 시간(없으면 `KEEPALIVE_DEFAULT_H`) · 한 주기 상한 `KEEPALIVE_MAX_H` · 재무장 상한 `KEEPALIVE_REARM_MAX`. 누적 상한은 두지 않았다(회장님 결정 사항).
  0.6.8 이하에서 켠 채 판만 올라간 세션도 자동 연장 대상이다(주기 = 기본 24시간).
- 〔미확인〕 실제 클라우드 세션에서 만료 시점을 넘겨 본 실측(시험은 가짜 본체 + 하위 프로세스).

**깨어 있기 실측**〔2026-12-12 · Claude Code 2.1.332 · 대화형 · 가짜 본체〕: keepalive on → `Agent(세션톡 깨어 있기) Haiku` 배경 실행 · 신호 기록 확인 · 에이전트가 도는 중에 온 글도 받아 답이 본체에 올라감 · off → 에이전트가 STOP 을 받고 종료. 〔미확인〕 클라우드(웹) VM 이 이 에이전트 활동으로 실제 깨어 있는지는 클라우드 실측 필요(회장님의 수동 haiku 에이전트 시험에서는 유지됐다). 배경 에이전트의 Bash 실행이 권한 확인을 요구하는 환경이면 한 번 허용해야 한다.

**연결 직후 상태 확인 턴(자동)**: 연결 입력은 막는 입력이라 턴이 아니어서, 예전에는 연결만 하고 말을 걸지 않으면 대기 스크립트가 뜨지 않아 글을 받지 못했다.
지금은 연결 입력에 붙은 둘째 훅(`st_hook.py kick` · `asyncRewake`)이 **새로 연결된 것을 확인하면** 종료 코드 2 로 «연결 상태를 알려라» 턴을 한 번 일으킨다 → Claude 가 연결 상태를 한두 줄로 알려 주고, 그 턴이 끝날 때 대기 스크립트가 뜬다. 상태 조회·켜기/끄기·해제·이미 연결된 세션에서는 일으키지 않는다.
〔실측 2026-12-12 · Claude Code 2.1.332 · 대화형〕 `UserPromptSubmit` 의 `asyncRewake` 훅이 종료 코드 2 로 끝나면 막힌 입력과 별개로 새 턴이 열린다.

**클라우드(웹) 세션이 멈추는 시점**: 〔실측 2026-12-12 · nginx 접근 기록 2회〕 마지막 턴이 끝나고 약 4~5분이면 VM 이 멈춰 대기 조회가 끊긴다(본체 조회만으로는 깨어 있지 않다). 멈춘 세션에 온 글은 본체가 보관했다가 그 세션을 다시 열면 받는다.

정식 이름은 `/sessiontalk:sessiontalk` 이다(플러그인 스킬은 `/<플러그인>:<스킬>`). 맨이름 `/sessiontalk` 이 되는지는 〔미확인〕.
연결 코드는 프롬프트에 쳐도 되는 유일한 값이다. 토큰은 화면·대화 기록·로그 어디에도 나오지 않는다.
`/sessiontalk …` 입력은 훅이 막는다(`decision:"block"` + `suppressOriginalPrompt`) — 모델 맥락에 들어가지 않고, 결과 한 줄만 사용자에게 보인다.
다만 **공식 문서대로 막힌 입력도 세션 기록·입력 이력 같은 로컬 파일에는 남을 수 있다**(«A blocking hook isn't a way to keep a secret off disk»).
연결 코드는 1회용·600초라 교환이 끝나면 쓸모가 없지만, 로컬 파일에 글자가 남는 것 자체는 막지 못한다.

## 동작 흐름 — 어느 단계가 모델을 거치나
| 단계 | 누가 | 모델 |
|---|---|---|
| ① 활성화: `/sessiontalk <코드>` | `UserPromptExpansion`(또는 `UserPromptSubmit`) 훅 → `st_hook.py prompt` 가 훅 입력 JSON 의 인자를 읽어 코드 교환·등록을 **직접** 한다. 그리고 `{"decision":"block","reason":"<결과 한 줄>","hookSpecificOutput":{"suppressOriginalPrompt":true}}` 로 **입력을 막는다** — 결과 줄은 사용자에게만 보이고 맥락에 넣지 않는다(`additionalContext` 는 쓰지 않는다). 두 사건이 같은 입력에 다 와도 실행은 한 번, 막기는 둘 다 | **거치지 않는다**(막힌 입력 자체는 턴이 아니다). 새로 연결됐으면 둘째 훅(`kick`)이 상태 확인 턴을 한 번 일으키고, 그 턴이 끝날 때 대기 스크립트가 뜬다(위 «연결 직후 상태 확인 턴»). 훅이 돌지 않은 경우의 대비로 스킬 본문(«결과 한 줄을 그대로 답하라»)은 남겨 두었다 |
| ② 보내기: 세션 답 → 세션톡 | `Stop` 훅 → `st_hook.py stop` 이 훅 입력의 `last_assistant_message` 를 outbox 파일로 쓰고 올린다(실패하면 파일을 남겨 다음에) | 거치지 않는다(모델의 도구 호출에 기대지 않는다) |
| ③ 받기(턴 끝): 세션톡 → 세션 | 같은 Stop 훅이 본체를 엿보고(`wait=0`·`limit=1`) 글이 있으면 **한 건**을 `{"decision":"block","reason":"<6-3 형식>"}` 으로 낸다 → Claude 가 그 글로 턴을 이어 간다 | 글에 답하는 턴 1회 |
| ④ 받기(쉬는 창) | Stop 의 둘째 훅(`asyncRewake`) → `st_hook.py wait` 가 배경에서 본체에 긴 대기 조회를 되풀이한다. 글이 오면 그 글을 stderr 에 쓰고 **종료 코드 2** → 쉬던 세션이 깨어나 그 글을 본다 | 기다리는 동안 0. 깨어난 턴 1회 |
| ⑤ 수신 확인 → ack | 넣은 직후 뜨는 보조 프로세스(`stplugin.py companion`)와 다음 Stop 훅이 «넣은 글이 정말 입력으로 들어갔는지» 확인한 뒤에만 `ack delivered` | 거치지 않는다 |

글의 상태는 `pending`(받아 둠·본체에 `holding`) → `offered`(넣으라고 출력함) → `confirmed`(받았다는 증거 있음·본체에 `delivered`) 로 간다.
**넣으라고 출력했다고 받은 것으로 치지 않는다.** 확인되지 않으면 10분(`offer_timeout_s`) 뒤 다시 넣어 보고, 3번(`offer_max`) 해도
확인이 없으면 본체에 `failed(unconfirmed)` 로 알린다.

### 수신 확인 수단(이 어댑터)
대상은 지금 `offered` 인 글뿐이다. 대조 규칙은 공통 부품의 **정확 일치**(`input_matches` — 입력 칸 하나의 글 전체가 넣은 글과 같아야 하고,
앞뒤 공백·줄바꿈만 무시)이고, 표지 `st:<delivery_id>` 가 있다는 것·넣은 글을 품은 더 긴 글은 증거가 아니다.
| 증거 이름 | 내용 | 등급 |
|---|---|---|
| `transcript` | 세션 기록(`transcript_path`)의 **입력 쪽 기록**에서 칸 하나가 넣은 글과 정확히 같다. Stop block 의 기록 모양 `"Stop hook feedback:\n" + reason`(실측, 아래)은 접두어를 떼고 대조한다. 모델의 답·도구 호출·도구 결과·훅 출력 첨부(`hook_success`·`hook_blocking_error` 등) 기록은 보지 않는다 | 강함 |
| `prompt_hook` | `UserPromptSubmit` 훅의 `prompt` 가(앞뒤 공백 제외) 넣은 글과 정확히 같다 | 강함 — 깨운 턴에서 이 훅이 도는지 〔미확인〕 |
| `stop_hook_active` | Stop 으로 넣은 글 + 바로 다음 Stop 입력의 `stop_hook_active=true` + 그 사이 사용자 입력 없음 | 간접 — 설정 `weak_confirm` 이 `true` 일 때만(**기본 `false`**). 다른 플러그인의 Stop 훅이 이어가게 한 경우와 구분하지 못한다 |
| `turn_without_user_prompt` | 깨움으로 넣은 글 + 그 뒤 사용자 입력 훅 없이 Stop 이 왔다 | 간접(같은 설정) |

이름 묶음의 정본은 공통 부품 `STRONG_EVIDENCE`·`WEAK_EVIDENCE` 이고, 공통 부품이 다시 검사한다(어댑터가 약한 증거를 넘겨도 설정이 꺼져 있으면 거부).
Stop 훅 입력에는 턴 번호가 없다. «이번 턴이 그 글로 시작됐나»는 플러그인이 남기는 기록(`turn_origin`)으로 판단한다 —
그 기록은 그 글이 확인되어 답이 결속되거나, 사용자 입력 훅이 돌거나, 세션이 시작·종료되거나, 그 글이 확인 없이 닫힐 때까지 유지된다.
확인 전에 끝난 턴의 답은 붙들어 두었다가 증거가 다음 Stop 에 오면 그 글의 답으로 올린다(공통 README «origin 유지 조건»).

## 되는 범위와 한계
- **첫 턴은 사용자가 시작한다.** 대기 스크립트는 Stop 훅에서 뜨므로, 세션을 열거나 다시 연 뒤 한 번은 이 창에서 턴이 끝나야 한다.
  `/sessiontalk` 입력은 훅이 막아 턴이 되지 않으므로, 연결 직후에는 아무 질문이나 한 번 하고 그 턴이 끝나야 쉬는 창 수신이 시작된다.
- **일하는 중에 온 글은 그 턴이 끝난 뒤** 전달된다. 일하는 동안 플러그인은 조회하지 않고(글은 본체가 보관) 상태 알림으로 «일하는 중»만 알린다.
- **한 번에 한 건.** 넣은 글의 수신이 확인되기 전에는 다음 글을 받지도 넣지도 않는다.
- **받아 둔 글의 «붙들기»(holding)는 플러그인 프로세스가 살아 있을 때만 이어진다.** 턴 종료 훅·쉬는 창 대기 스크립트·보조 프로세스가
  돌 때마다 본체에 «받아 뒀고 접수를 기다리는 중»을 다시 알린다. 창이 닫혀 아무것도 돌지 않으면 연장되지 않고, 본체가 30분 뒤 그 글을
  다시 내보낸다(다음에 창이 열려 턴이 끝날 때 전달). 처음 나간 뒤 24시간이 지나 연장이 거부된 글은 넣지 않는다 — 본체 화면에 «전달 안 됨»으로 남는다.
- **연결 도중 끊기면 같은 코드를 한 번 더.** 코드 교환의 응답을 못 받았을 때 플러그인은 스스로 다시 보내지 않는다(코드를 적어 두지 않는다).
  «연결을 마치려면 같은 연결 코드를 한 번 더 입력하세요(600초 안)» 가 나오면 같은 `/sessiontalk <코드>` 를 다시 친다.
- **창을 닫으면 끝난다.** 대기 스크립트는 `SessionEnd` 표시·부모 프로세스 변화·훅 출력 파이프 끊김 중 하나를 보면 스스로 끝난다. 못 받는 동안의 글은 본체가 보관한다.
- **연속 상한.** 사용자 입력 없이 이어진 자동 턴이 8번(`consecutive_max`)이거나 하루 100번(`daily_max`)이면 멈추고 한 줄로 알린다. 이 창에 직접 입력하면 다시 이어진다.
  Claude Code 자체도 «stop 훅들이 턴을 8번 연속 이어가게 한 뒤의 다음 block 은 무시하고 턴을 끝낸다»(〔확인〕 · 도구 호출마다 계수 초기화 · `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`).
  그래서 이 훅은 «지금까지 연속 이어가기 수 < 상한»일 때만 글을 싣는다 — 이어가기 0~7번 뒤의 Stop 에서는 싣고(8번째 이어가기까지), 8번 뒤에는 싣지 않고 대기 스크립트에 맡긴다.
  연속 이어가기 수는 `stop_hook_active=true` 인 Stop 이 올 때마다 센다 — **다른 플러그인의 Stop 훅이 이어가게 한 것도 센다.**
  도구 호출로 계수가 초기화되는 것은 훅 입력에 없어 세지 못하므로 실제보다 크게 센다(덜 싣는 쪽 — 글은 대기 스크립트가 넘겨받는다).
- **같은 글이 두 번 들어갈 수 있다.** «정확히 한 번»은 약속하지 않는다(확인이 늦어 다시 넣는 경우).
- **사용자가 턴을 중단(Esc)하면** Stop 훅이 돌지 않는다(〔확인〕). 플러그인은 그 턴이 아직 도는 줄 알다가, 세션 기록이 15분(`busy_stale_s`) 멈춰 있으면 끊긴 턴으로 본다 — 그 사이 쉬는 창 수신이 늦어진다.
- **본체 장애·시간 초과는 세션을 막지 않는다.** 훅은 항상 0 으로 끝나고(깨울 때만 2) 답은 파일로 남아 다음에 올라간다.
- **등록되지 않았거나 `off` 인 세션**에서는 모든 훅이 파일 하나를 확인하고 바로 끝난다. 다만 프롬프트·턴 종료마다 `python3` 한 번이 뜬다.
- **토큰 폐기·계정 전환·본체 주소 변경** 뒤에는 `다시 등록 필요` 로 표시되고 아무것도 보내지 않는다 → `/sessiontalk`.

## 공식 문서로 확인한 계약 (2026-12-11 열람 · 이 컴퓨터 `claude --version` 2.1.311)
| # | 항목 | 근거 | 구분 |
|---|---|---|---|
| 1 | 플러그인 구조: `.claude-plugin/plugin.json`(`name` 만 필수), 나머지는 플러그인 루트의 `skills/<이름>/SKILL.md`·`hooks/hooks.json`·`scripts/` | https://code.claude.com/docs/en/plugins-reference «Standard layout»·«Fields» | 확인 |
| 2 | `hooks/hooks.json` 은 사건 지도를 최상위 `"hooks"` 로 감싼다. `description` 선택 | 같은 문서 «hooks» · https://code.claude.com/docs/en/hooks | 확인 |
| 3 | 훅 명령 안의 `${CLAUDE_PLUGIN_ROOT}` 는 치환되고 훅 프로세스 환경에도 실린다. 셸 형식에서는 큰따옴표로 감싼다 | plugins-reference «Environment variables»·«Quoting» | 확인 |
| 4 | `claude --plugin-dir <경로>` 로 폴더를 바로 싣는다 | 이 컴퓨터 `claude --help` | 확인 |
| 5 | 훅 공통 입력 `session_id`·`transcript_path`·`cwd`·`permission_mode`·`hook_event_name` | hooks «common input fields» | 확인 |
| 6 | Stop 입력 `stop_hook_active`·`last_assistant_message`(«transcript 대신 이 칸을 쓰라») | hooks «Stop» | 확인 |
| 7 | Stop 출력 `{"decision":"block","reason":…}` = 멈추지 않고 이어 간다. `reason` 필수 | hooks «Stop decision control» | 확인 |
| 8 | «after stop hooks have continued the turn eight times in a row, Claude Code overrides the next block and ends the turn. The count of consecutive continuations resets each time Claude calls a tool.» `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP` 로 올린다 | hooks «Stop input» | 확인(2026-12-11 재열람) |
| 9 | Stop 은 사용자 중단 때 돌지 않는다 | hooks «Stop» | 확인 |
| 10 | `asyncRewake: true` = 배경 실행, 종료 코드 2 면 Claude 를 깨우고 stderr(비었으면 stdout)를 시스템 알림으로 보여 준다. «wakes an idle session immediately». `timeout` 이 적용된다 | hooks 공통 칸·«Run hooks in the background» | 확인 |
| 11 | 명령 훅 기본 제한 600초, `timeout` 으로 바꾼다. 비동기 훅은 실행마다 새 프로세스 | hooks | 확인 |
| 12 | `UserPromptExpansion`: 사용자가 친 명령이 프롬프트로 펼쳐질 때 돈다. 입력 `command_name`(플러그인 스킬은 `플러그인:스킬`)·`command_args`·`prompt`. 출력 `additionalContext` | hooks «UserPromptExpansion» · 설치본 실행 파일에 이 이름 문자열 있음 | 확인(문서) — 2.1.311 에서 실제로 도는지는 미확인 |
| 13 | `UserPromptSubmit` 입력 `prompt`. 출력 `decision:"block"` = 입력을 거부, `reason` = «Shown to the user … Not added to context», `hookSpecificOutput.suppressOriginalPrompt` = block 안내 끝의 `Original prompt:` 원문을 빼기. «the prompt can still appear in local files such as the session transcript and your prompt history» | hooks «UserPromptSubmit decision control»·«What a blocked prompt leaves behind» | 확인(2026-12-11 재열람) |
| 13b | `UserPromptExpansion` 출력 `decision:"block"` = «prevents the command from expanding», `reason` = 사용자에게 보임 | hooks «UserPromptExpansion» | 확인(문서). 막힌 뒤 같은 입력에 `UserPromptSubmit` 이 도는지·원문이 모델로 가는지는 미확인 → 두 사건 모두에서 막는다 |
| 18 | Stop block 의 `reason` 은 세션 기록에 `{"type":"user","isMeta":true,"message":{"role":"user","content":"Stop hook feedback:\n" + reason}}` 로 남는다. 훅 출력은 따로 첨부 기록(`hook_blocking_error` 등)으로도 남는다 | **실측** — 이 컴퓨터의 Claude Code 기록 중 다른 Stop 훅이 낸 block 468건 전부 이 모양(여러 훅 사유가 한 기록에 합쳐진 사례 0) | 실측(이 플러그인으로 잰 것은 아니다) |
| 14 | `systemMessage` 는 동기 훅에서 사용자에게 보인다 | hooks «async» 절의 대비 문장 | 확인(간접 문장) |
| 15 | `SessionStart` 입력 `source`, `SessionEnd` 기본 예산 1.5초 | hooks | 확인 |
| 16 | 스킬 본문의 `` !`명령` `` 은 모델에 가기 전에 셸에서 돈다. **인자(`$ARGUMENTS`)가 그 명령 안에서 셸 인용된다는 문장은 없다** | https://code.claude.com/docs/en/skills «Inject dynamic context» | 확인(인용 문장 부재) |
| 17 | 플러그인 스킬의 이름은 `/플러그인:스킬` | skills | 확인. 맨이름 `/sessiontalk` 은 미확인 |

**16번 때문에 `/sessiontalk <코드>` 를 스킬 본문의 `` !`…` `` 로 처리하지 않았다.** 인자가 글자 그대로 셸 명령에 끼워진다면
스크립트 안의 검증은 이미 늦다(셸이 먼저 해석한다). 대신 12·13번의 훅 입력 JSON 으로 인자를 받는다 — 인자가 셸에 닿는 길이 없다.

### 미확인 — 실제 세션 실험 필요
1. `UserPromptExpansion`/`UserPromptSubmit` 훅이 플러그인 스킬 `/sessiontalk…` 입력에 도는지, 둘 다 도는지(둘 다 와도 실행은 한 번·막기는 둘 다),
   `UserPromptExpansion` 의 block 뒤에 원문 프롬프트가 모델로 가는지(문서는 «펼치지 않는다»까지만 말한다), 막힌 입력이 세션 기록·입력 이력에 어떤 모양으로 남는지.
2. 맨이름 `/sessiontalk` 이 되는지(안 되면 `/sessiontalk:sessiontalk`).
3. `asyncRewake` 훅이 stdin 으로 Stop 훅 입력을 받는지, 종료 코드 2 가 쉬는 창을 실제로 깨우는지, 깨운 턴에서 `UserPromptSubmit` 이 도는지, 깨움에 8회 상한이 걸리는지, 세션이 일하는 중일 때 종료 코드 2 가 오면 어떻게 되는지.
4. 깨움 stderr 가 세션 기록 파일에 어떤 모양으로 남는지(깨운 글의 `transcript` 증거가 성립하는지 — 접두어가 붙으면 정확 일치가 성립하지 않아 그 글은 확인되지 않는다).
   Stop 의 `reason` 은 다른 훅 기록으로 실측했지만(위 18) **정확 일치의 위험**이 남는다: Claude Code 판이 바뀌어 접두어가 달라지거나,
   여러 Stop 훅이 같은 Stop 에서 동시에 block 해 사유가 한 기록에 합쳐지면(실측 0건이지만 배제 못 함) 정확 일치가 성립하지 않는다.
   그러면 그 글은 `offered` 로 남다가 다시 넣기·`failed(unconfirmed)` 로 끝나고 `delivered` 는 나가지 않는다(안전 쪽 실패).
5. 창을 닫을 때 배경 훅 프로세스가 어떻게 되는지(훅 출력이 파이프인지 · 부모가 바뀌는지), `SessionEnd` 가 도는지.
6. 데스크톱 앱·VS Code 확장에서 `asyncRewake` 가 도는지.
7. 훅 명령의 `python3` 가 Windows(Git Bash 없음 → PowerShell)에서 잡히는지.

## Windows
- 스크립트는 OS 중립으로 짰다: `fcntl` 을 쓰지 않고 잠금은 배타 생성 파일, 쓰기는 임시 파일 → rename, 보조 프로세스는 `DETACHED_PROCESS` 로 띄운다. WSL 이 필요 없게 한 것이 목표다.
- Windows 에서 다르게 도는 곳: ① 잠금 주인의 생사를 pid 로 판정하지 않는다(심박 시각만 본다 — `os.kill(pid, 0)` 이 Windows 에서는 신호를 보내기 때문) ② 창 닫힘 감지 중 «부모 pid 변화»·«파이프 끊김»이 동작하지 않아 `SessionEnd` 표시와 최대 수명에만 기댄다 ③ 파일 권한 0600/0700 은 Windows ACL 로 옮겨지지 않는다.
- **Windows 에서 돌려 본 적이 없다.** `python3` 이라는 이름의 실행 파일이 PATH 에 없으면 훅이 돌지 않는다(〔미확인〕 7번).

## 실측
(비어 있음 — 실제 Claude Code 세션 실험은 승인 대기. 실험 절차는 작업 보고의 ⑦.)
