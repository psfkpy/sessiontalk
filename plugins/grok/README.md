# sessiontalk-grok

**가장 큰 위험.** 연결 코드 교환은 UserPromptSubmit 가 프롬프트 원문을 줄 때만 된다. 설치본의 공통 필드 목록에는 그 필드 이름이 없다. 이 어댑터는 `prompt`, `user_prompt`, `userPrompt` 만 본다. 셋 다 없으면 코드를 교환하지 못하고 프롬프트를 막지 못한다. 실측은 회장님 승인 뒤다.

**지금 기준.** 공통 부품 0.5.0 사본 `scripts/stplugin.py`(기준 커밋 8e4a8db). 정본 `common/stplugin.py` 는 고치지 않는다. `idle_receive` 는 false. 쉬는 창 수신은 안 된다. 수신 확인은 입력 칸 하나의 글 전체가 넣은 글과 같을 때만 한다(앞뒤 공백·줄바꿈만 무시). Grok 기록 접두어는 실측 전이라 `prefixes` 는 빈 문자열만 넘긴다. 증거 이름은 `transcript` 만 넘긴다. `stopHookActive` 와 모델 답은 증거가 아니다. 한 턴 주입은 7회(`may_offer`)에서 멈춘다. origin 은 공통 부품이 확인까지 유지한다. holding 은 훅이 돌 때만 다시 보낸다. 명령은 `decision:block` 으로 막고, 모델에 붙이는 additionalContext 는 없다.

이 폴더는 표준 라이브러리만 쓰고, worknote2 `lib/`·`server.py`·pmhub 를 import 하지 않는다.

## 설치 (2단계)

1. `grok plugin marketplace add <이 플러그인을 담은 소스>`
2. `grok plugin install sessiontalk-grok --trust`

기본 주소는 `defaults.json` 의 `https://3.38.60.10/pm/api/v1/st/plugin/v1` 이다. 접두까지 들어 있고, 클라이언트는 그 뒤에 경로를 다시 붙이지 않는다. 개발·시험은 `SESSIONTALK_BASE_URL` 로 가짜 본체 주소를 준다. 본체 주소는 배포 전까지 404 다.

## 쓰는 법

- `/sessiontalk <연결 코드>` — 공통 부품이 교환·등록한다. 화면에는 공통 부품이 준 한 줄만.
- `/sessiontalk` `status` `off` `on` `leave` — 공통 부품의 명령이다.
- 세션톡에서 온 글은 턴이 끝날 때 Stop 훅이 `decision:block` 으로 넣는다. 그 출력은 수신 확인이 아니다.
- 창을 쉬게 두면 새 글이 스스로 뜨지 않는다. 다음에 말을 입력할 때 받는다. 화면은 «쉼 — 그 세션에서 다음 입력이 있을 때 받습니다».

## 한계

- 기록 형식은 실측 전이다. 입력 칸이 넣은 글과 같지 않으면(더 긴 글, 아직 모르는 접두어) ack `delivered` 는 나가지 않고, 공통 부품이 offered 로 두었다가 다시 시도한다. 접두어가 실측되면 `prefixes` 로만 더한다.
- 답이 32768자에서 잘린 표식(`… [+N chars]`)이 있으면 그 문자열은 올리지 않는다.
- 실제 Grok 세션은 띄우지 않았다. 회장님이 손으로 시험할 단계가 아니다.

## 시험

가짜 본체는 공용 `devserver/fake_server.py` 다. 이 폴더에서:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 tests/test_hook.py
```

공통 부품을 다시 복사할 때(정본을 고친 뒤):

경로는 `sessiontalk_plugin/` 기준이다. `sessiontalk_plugin/grok/...` 를 앞에 붙이면 대상 폴더가 없어 복사하지 않고 끝난다.

```bash
python3 sessiontalk_plugin/tools/sync_common.py grok/scripts/stplugin.py
python3 sessiontalk_plugin/tools/sync_common.py grok/scripts/stplugin.py --check
```
