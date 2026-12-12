# 세션톡 Codex 어댑터 시제품

공통 부품 연결과 가짜 본체 왕복을 구현했습니다. **운영 배포 승인은 아닙니다.**
공통 부품 교차 검수 이력과 이번 이식 범위는 `REVIEW_COMMON.md`, 실제 엔진 실측은 아래 절을 봅니다.
모델 API를 호출하지 않습니다. 사용자가 로그인한 네이티브 Codex의 답을 운반합니다.

## 기준과 분리

- common 사본: `8e4a8db:sessiontalk_plugin/common/stplugin.py`와 바이트 동일.
- 작업 베이스 `8e4a8db`, 공통 부품 0.5.0·규격 v0.5입니다.
- Codex 원형 `6708cdc`와 명령 차단 수정 `7679bca`를 이 베이스로 옮겼습니다.
- 엔진 폴더만 복사해 실행 가능하며 Python 표준 라이브러리만 씁니다.
- 8889·pmhub import, 엔진 자식 기동, queue, waiter, companion 경로는 없습니다.
- `capabilities.idle_receive:false`: 쉬는 창에서는 새 글을 받지 않습니다.
- holding은 훅에서 common을 호출할 때만 갱신합니다. 자동 연장은 약속하지 않습니다.

## 설치와 사용 범위

아직 marketplace 출고·사용자 설치·네이티브 훅 신뢰·운영 연결은 실행하지 않았습니다.
꾸러미의 plugin.json·hooks·skills·scripts·defaults.json을 함께 배포합니다.
CLI `/plugins`의 사설 marketplace 설치와 `/hooks` 검토·신뢰 후 사용한다는 경로이며,
이 저장소 폴더가 곧 marketplace 이름은 아닙니다. 기존 사용자 설정을 덮어쓰지 않습니다.

등록은 CLI `$sessiontalk <연결 코드>` 입력을 UserPromptSubmit 훅이 처리합니다.
이미 설치 토큰이 있으면 `$sessiontalk`으로 이 세션을 등록합니다.
본체의 일회용 연결 코드만 입력하며 장기 토큰을 프롬프트에 넣지 않습니다.
인식한 명령은 성공·실패·잠금 충돌·처리 예외 모두 `decision:block`으로 원문 제출을 막습니다.
결과는 common의 `line`을 검사한 뒤 사용자 표시용 `systemMessage`에만 싣습니다.
`additionalContext`는 보내지 않습니다. 스킬이 별도 셸 코드 교환을 수행하지 않습니다.
직접 인자로 코드를 넘기는 스크립트 명령은 제공하지 않습니다.
데스크톱 `/sessiontalk` 선택 결과와 CLI 스킬 확장 후 원문은 아직 실측하지 않았습니다.
훅에서 명령을 관측하지 못하면 스킬은 설치 안내만 하며 등록 성공을 주장하지 않습니다.
이 차단은 신뢰된 동기 훅이 정상 실행되어 JSON을 반환했을 때의 계약입니다. 훅 미설치·미신뢰·
기동 실패·시간 초과 때까지 차단한다고 보장하지 않습니다. 원문이 UI나 로컬 기록에 먼저
저장되는지는 실측 전이므로 기록 삭제도 보장하지 않습니다. 계속 1회용 코드만 사용합니다.

등록 뒤 사용자가 일반 턴을 시작하면 Stop에서 받을 글 한 건을 이어가기 요청으로 냅니다.
직접 사용자 입력의 답은 업로드하지 않으며 mirror는 이 어댑터에서 지원하지 않습니다.
운영 본체·common 검수·네이티브 실험이 끝나기 전 실제 사용자 점검용으로 배포하지 않습니다.

## 수신·턴 결속

1. UserPromptSubmit의 `session_id`·`turn_id`와 현재 offered의 **전문 전체 일치**를 확인합니다.
2. 이 시점에는 common `user_prompt(..., None, turn_id=turn)`을 호출해 직접 입력 턴으로 표시합니다.
   다른 훅이 입력을 거부할 수 있으므로 아직 confirmed·delivered를 만들지 않습니다.
3. 같은 turn_id의 PreModelRequest가 오면 offered id·전문 해시·설치 결속을 다시 확인하고,
   그때 common `user_prompt(..., exact_text, turn_id=turn)`로 수신을 확정합니다.
   `ok:false`이면 어댑터 receipt를 확정하지 않습니다. Codex의 비교는 공백까지 같은 전문으로
   유지합니다(common이 허용하는 앞뒤 공백 정규화보다 보수적인 선택).
4. 같은 턴의 Stop에서만 `turn_end(..., turn_id=turn)`으로 답을 전달합니다. 중단·다른 턴·null 답·중복 Stop·하위 에이전트는
   원격 답으로 추정하지 않습니다. delivered HTTP 전송은 common의 다음 flush가 담당합니다.
5. Interrupt는 어댑터에 중단을 먼저 기록한 뒤 공개 함수 `user_prompt(..., None, turn_id=turn)`로
   답 결속을 닫습니다. 수신 확인은 취소하지 않습니다. common의 origin 필드를 직접 고치지 않습니다.
   이 방식은 사용자 턴 경계처럼 연속 계수도 초기화합니다. 중단 뒤에는 새 사용자 턴이 있어야 받기를 재개합니다.
6. transcript 범용 검색·weak_confirm·stop_hook_active만을 증거로 쓰지 않습니다.
   직접 입력 훅이나 turn_id가 빠지면 확인하지 않아 로컬 offered가 남습니다.
7. common이 턴 처리를 미루고 새 주입도 없으면 어댑터의 finished를 세우지 않습니다.
   답의 내구 복구는 common의 answer_retry/turnend가 담당합니다. offer_id 보관·ack 전달도 common이 담당합니다.

이는 공식 훅 계약에 따른 어댑터 설계와 합성 시험 결과입니다. PreModelRequest 관측은
모델 요청 진입 근거이며 모델이 성공적으로 답했다는 뜻은 아닙니다. Stop continuation에서
UserPromptSubmit이 다시 오는지·turn_id 연결·다른 훅과의 순서는 실제 엔진 검증이 필요합니다.

`codex.json`(0600)에 턴 번호·입력 해시·delivery id·결속·종료 표지를 보관합니다.
원문 입력·코드·토큰은 보관하지 않습니다. `codex-adapter.lock`으로 훅을 직렬화합니다.
공통 부품의 자체 잠금/내구성 문제를 이 잠금이 고친다고 주장하지 않습니다.

## 시험

```sh
# 저장소의 가짜 본체까지 사용하는 합성 시험
python3 -B -m unittest discover -s sessiontalk_plugin/codex/tests -v
# codex 폴더만 분리한 뒤: 독립 실행·비활성·manifest 시험
python3 -I -B -m unittest discover -s tests -p test_scaffold.py -v
# 공통 정본과 사본 확인(플러그인 모듈 부모에서)
python3 sessiontalk_plugin/tools/sync_common.py codex/scripts/stplugin.py --check
```

통합 시험은 임시 HOME/SESSIONTALK_HOME과 loopback FakeHub만 사용합니다.
분리된 통합 시험에는 SESSIONTALK_TEST_FAKE_SERVER로 devserver 폴더를 지정할 수 있습니다.
가짜 본체가 없으면 통합 시험은 skip되므로 독립 실행 통과를 왕복 통과로 세지 않습니다.

## 실측과 남은 일

실제 Codex 기동 실험은 **0회**입니다. 별도 승인 뒤 임시 홈·새 테스트 세션에서:
1. `${PLUGIN_ROOT}` 확장, `PreModelRequest`·`Interrupt` 이벤트 이름/필드,
   명령 차단 뒤 모델 요청 없음·사용자 표시·로컬 기록 여부를 **실측 필요** 항목으로 확인합니다.
2. 아래 왕복·중단·재개 순서를 확인합니다.
스킬 원문/훅 필드 → 명령 1회 등록 → 직접 턴 후 Stop 제공 → 이어진 입력·PreModelRequest·Stop
동일성 → 다른 훅의 입력 거부 → Interrupt·중복·재개 → 다른 클라이언트 표면 순서로 확인합니다.
구독 로그인으로만 실행하며 모델 API 키를 요구하지 않습니다. queue는 이 빌드에서 비활성입니다.
실험별 이벤트 종류·세션/턴 일치 여부만 기록하고 코드·토큰·대화 원문은 진단 로그에 남기지 않습니다.
공식 Stop 계약에서 숫자로 된 연속 continuation 상한은 확인하지 못했습니다. 현재는 common의
`consecutive_max` 제한을 사용합니다. 엔진 상한이 확인되면 그보다 한 번 적게 `may_offer`를 제한하는
시험을 추가합니다. 다른 엔진의 8회 상한을 Codex에도 있다고 가정하지 않습니다.
공통 부품 0.5.0 사본을 재동기화했습니다. 합성 시험 통과와 실제 엔진에서의 동작은 별도이며,
리드의 교차 검수·운영 본체 적합성 확인·승인된 네이티브 실험이 남습니다.

근거: [공식 Codex 훅 계약](https://learn.chatgpt.com/docs/hooks) — 2026-12-11 확인.
특히 UserPromptSubmit.prompt/turn_id, PreModelRequest.turn_id, Stop.last_assistant_message/turn_id,
Stop continuation 및 다른 훅의 중단 우선 규칙을 사용합니다.
