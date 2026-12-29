# sessiontalk-grok

**가장 큰 위험.** 연결 코드 교환은 UserPromptSubmit 가 프롬프트 원문을 줄 때만 된다. 설치본의 공통 필드 목록에는 그 필드 이름이 없다. 이 어댑터는 `prompt`, `user_prompt`, `userPrompt` 만 본다. 셋 다 없으면 코드를 교환하지 못하고 프롬프트를 막지 못한다. 실측은 회장님 승인 뒤다.

**0.2.8(12-24)**: `/sessiontalk on`(끈 뒤 다시 켜기)도 연결처럼 모델로 보낸다 — 그 턴 끝 Stop 이 감시를 다시 붙이게 한다(전에는 입력을 막아 턴이 없어 사용자가 다른 글을 칠 때까지 상주가 돌아오지 않았다). 감시 명령은 뜨자마자 «세션톡 감시 시작됨» 한 줄을 찍고, 모델은 그 줄을 본 뒤에만 «붙임» 이라 답한다. 감시가 없으면 두 번째 알림부터 «아직 안 붙음 — 살아 있음 기록이 없습니다» 로 정확히 알린다. 끄기 `/sessiontalk off`(감시도 끝남) · 다시 켜기 `/sessiontalk on`.

**0.2.7(12-23) 쉬는 창 수신**: 연결 줄을 넣으면 그 턴 끝에 플러그인이 «감시 명령(`st_hook.py watch <세션>`)에 모니터를 붙여라» 를 넣는다.
감시 명령은 끝나지 않고 세션톡 본체를 긴 대기로 조회하다가 새 글이 오면 한 줄을 출력하고, 그 알림이 쉬는 창에 새 턴을 연다(PM 실측 · Grok 1.0.116) →
그 턴 끝의 Stop 훅이 평소처럼 글을 넣는다. Stop 계속하기는 한 턴 8회 한도라 Stop 안에서 기다리는 방식은 쓰지 않는다.
Claude Code 세션톡이 함께 깔린 컴퓨터면 세션 시작 때 Grok 설정 기존 [plugins] 표에 disabled = ["sessiontalk"] 를 넣는다(이름 중복 해소 · 다음 시작부터 · 설정 grok_fix_claude_conflict=false 로 끔).
**0.2.10(12-29 · 회장님 실사례 «Hooks loaded with 4 errors»)**: 그 오류는 Grok 이 Claude Code 쪽 세션톡 플러그인(~/.claude 또는 Grok 을 켠 폴더의 .claude 캐시)의 훅을 읽어 Claude 전용 이벤트(UserPromptExpansion 등)를 건너뛰며 내는 것이다 — Grok 플러그인 자체는 정상 로드. 이제 Grok 을 켠 폴더의 .claude 도 판별하고, 설정에 끄기를 «방금 적은» 시작에는 systemMessage 로 «한 번 더 다시 켜면 사라집니다» 를 알린다.

**지금 기준.** 공통 부품 0.5.0 사본 `scripts/stplugin.py`(기준 커밋 8e4a8db). 정본 `common/stplugin.py` 는 고치지 않는다. `idle_receive` 는 false. 쉬는 창 수신은 안 된다. 수신 확인은 입력 칸 하나의 글 전체가 넣은 글과 같을 때만 한다(앞뒤 공백·줄바꿈만 무시). Grok 1.0.106 headless 실측 접두어는 `Stop hook feedback:\n- ` 이고, 빈 문자열과 함께 `prefixes` 로 넘긴다. Claude 의 `Stop hook feedback:\n`(불릿 없음)은 맞지 않는다. 증거 이름은 `transcript` 만 넘긴다. `stopHookActive` 와 모델 답은 증거가 아니다. 한 턴 주입은 7회(`may_offer`)에서 멈춘다. origin 은 공통 부품이 확인까지 유지한다. holding 은 훅이 돌 때만 다시 보낸다. 명령은 `decision:block` 으로 막고, 모델에 붙이는 additionalContext 는 없다.

이 폴더는 표준 라이브러리만 쓰고, worknote2 `lib/`·`server.py`·pmhub 를 import 하지 않는다.

## 설치

```bash
grok plugin install psfkpy/sessiontalk#plugins/grok --trust
```

받아 둔 저장소라면 `grok plugin install <저장소>/plugins/grok --trust`. 훅은 **새 세션부터** 읽는다(2026-12-12 이 서버 Grok CLI 실측 — `sessiontalk-grok` 0.2.0 설치). 마켓플레이스(`grok plugin marketplace add psfkpy/sessiontalk`)에는 Claude 플러그인만 있어 `sessiontalk-grok` 을 찾지 못한다.

기본 주소는 `defaults.json` 의 `https://sessiontalk.app/sessiontalk/pm/api/v1/st/plugin/v1` 이다(0.2.5 · 정식 도메인 · 그대로 부르면 401 = 인증 필요 · 정상). 세션톡 화면은 `https://sessiontalk.app/sessiontalk`. 다른 본체를 쓰려면 `SESSIONTALK_BASE_URL`.

## 쓰는 법

- `/sessiontalk <연결 코드>` — 공통 부품이 교환·등록한다. 화면에는 공통 부품이 준 한 줄만.
- `/sessiontalk` `status` `off` `on` `leave` — 공통 부품의 명령이다.
- 세션톡에서 온 글은 턴이 끝날 때 Stop 훅이 `decision:block` 으로 넣는다. 그 출력은 수신 확인이 아니다.
- 창을 쉬게 두면 새 글이 스스로 뜨지 않는다. 다음에 말을 입력할 때 받는다. 화면은 «쉼 — 그 세션에서 다음 입력이 있을 때 받습니다».

## 한계

- 실측된 Stop 기록은 `Stop hook feedback:\n- ` 다음에 공통 주입문 두 줄이다. 그 접두를 뗀 칸이 넣은 글과 같으면 ack `delivered` 가 나간다. 접두가 없거나 다른 접두(불릿 없는 `Stop hook feedback:\n`)이면 확인하지 않는다. 더 긴 글도 확인하지 않는다.
- 답이 32768자에서 잘린 표식(`… [+N chars]`)이 있으면 그 문자열은 올리지 않는다.
- **0.2.1 (2026-12-12)**: 0.2.0 은 답이 세션톡에 올라가지 않았다(글이 «받는 중»으로 남음). 원인 = Grok 훅이 주는 기록 경로(`updates.jsonl`)에는 넣은 글 입력 칸이 없고 같은 폴더 `chat_history.jsonl` 에만 있었다. 0.2.1 은 `chat_history.jsonl` 로 수신을 확인한다. 이 서버 Grok CLI 1.0.106 대화형 실측(가짜 본체): 글 2건 → 답 «서울»·«도쿄» 가 원래 글에 붙어 올라가고 받음 확인. 운영 본체 왕복은 재실측 예정. 이미 설치했다면 `grok plugin update` 또는 같은 설치 명령으로 다시 설치하고 Grok 을 새로 실행.

## 시험(개발 저장소 전용)

`tests/test_hook.py` 와 공통 부품 사본 맞추기(`tools/sync_common.py`)는 가짜 본체(`devserver/`)와 공통 부품 정본이 있는 **개발 저장소**에서만 돈다 — 이 공개 저장소에는 없다.
