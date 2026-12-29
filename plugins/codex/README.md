# 세션톡 Codex CLI 플러그인 — 실험판

이 플러그인은 ChatGPT 구독으로 로그인한 로컬 Codex CLI와 세션톡 사이에서 글을 운반합니다. 모델 API 키는 필요하지 않습니다.

**현재 판: 0.2.0.** 0.1.1(동일 턴 Stop 이어가기 수신 확인·답 업로드 수정)에 **세션톡 대기 모드**(쉬는 창 수신 · 사용자가 켤 때만)를 더했습니다. 공통 부품의 턴 id 길이 결함(121자 이상 턴 id 의 답이 결속되지 않던 것)도 함께 고쳤습니다. queue(`codex queue`)는 쓰지 않습니다. 대기 모드를 켜지 않으면 새 글은 사용자가 시작한 일반 턴이 끝날 때 받습니다.

## 빠른 시작 (두 줄 설치)

```sh
codex plugin marketplace add psfkpy/sessiontalk
codex plugin add sessiontalk-codex@sessiontalk
```

1. **새** Codex 세션을 엽니다(`codex`). 시작 화면 또는 `/hooks`에서 이 플러그인의 훅 6개와 실행 스크립트를 검토하고 **신뢰**합니다. 신뢰하지 않으면 훅이 실행되지 않습니다.
2. 세션톡 화면 `https://sessiontalk.app/sessiontalk/`에서 일회용 연결 코드를 받아 입력창에 `$sessiontalk <연결 코드>` 를 넣습니다(꺾쇠 없이).
3. 쉬는 동안에도 받고 싶으면 입력창에 `세션톡 대기 모드`(또는 `$sessiontalk wait`). 끄려면 `Esc` 또는 `세션톡 대기 끝`(또는 `$sessiontalk wait off`).

두 줄 설치는 공개 저장소 루트 marketplace(이름 `sessiontalk`)에 `sessiontalk-codex` 항목이 실려 있어야 동작합니다. 실려 있지 않은 판이면 아래 «수동 설치»를 쓰세요.

## 세션톡 대기 모드 (쉬는 창 수신)

Codex CLI 에는 타이머가 없고, 기본 셸 샌드박스(workspace-write)는 망을 막아 셸 명령으로 기다리는 방식(grok 식 `wait`)은 일반 사용자에게 쓸 수 없습니다. 훅은 셸 샌드박스 밖에서 돌므로, 이 플러그인은 **Stop 훅 안에서** 기다립니다.

| 입력(정확히 이 글만) | 동작 |
|---|---|
| `세션톡 대기 모드` · `$sessiontalk wait` | 켬. 이 입력은 막지 않고 모델로 보냅니다(모델은 짧게 답함). 그 턴이 끝나는 Stop 에서 기다리기 시작합니다. 화면에 «세션톡 대기 모드 켬 …» 안내. 연결 전이면 입력을 막고 «먼저 연결하세요» 안내 |
| `세션톡 대기 끝` · `$sessiontalk wait off` | 끔. 입력은 모델로 가지 않습니다(훅이 막고 «세션톡 대기 모드 끔» 표시) |
| `Esc`(중단) | 기다림을 끝내고 대기 모드를 끕니다 |

기다리는 동안:

- Stop 훅이 약 2초마다 세션톡 본체를 조회합니다(조회가 곧 «연결됨» 신호). 이때 Codex 화면은 **Stop 훅이 실행 중인 턴**으로 보입니다.
- 글이 오면 같은 턴 이어가기(`decision:block`)로 그 글을 넣고, 모델의 답은 평소처럼 그 글의 답으로 세션톡에 올라갑니다(수신 확인 규칙은 아래 절과 같음). 답을 올린 뒤 다시 기다립니다.
- 한 번의 Stop 훅은 최대 570초 기다립니다(훅 제한 600초보다 짧게). 그동안 글이 없으면 «세션톡 대기 계속 — 짧게 '대기' 라고만 답하고 끝내세요» 를 넣어 같은 턴을 한 번 더 돌리고, 그 턴의 Stop 에서 다시 기다립니다. 즉 **약 10분마다 아주 짧은 모델 호출 1회**가 생깁니다. 그 '대기' 답은 세션톡에 올리지 않습니다.
- 이어가기는 최대 144회(약 24시간)이며, 넘으면 대기 모드를 스스로 끄고 안내합니다.

한계·안전:

- **자동 턴 상한은 그대로**입니다: 연속 8턴(설정 `consecutive_max`, 기본 8)·하루 100턴(`daily_max`). 상한에 닿으면 기다림을 멈추고 «… 상한에 닿아 기다림을 멈췄습니다 — 이 창에 직접 입력하면 …» 를 표시합니다. 직접 입력하면 연속 계수가 풀리고 그 턴이 끝날 때 다시 기다립니다.
- **기다리는 중에 직접 입력하려면 먼저 `Esc`** 를 누르세요(대기 모드도 꺼집니다). Codex 가 실행 중 입력을 그 자리에서 훅에 알리면(UserPromptSubmit) 기다리던 Stop 훅은 2초 안에 물러나고 대기 모드는 켜진 채 남지만, 입력을 턴 끝까지 미뤄 두는 판에서는 그 기다림(최대 570초)이 끝난 뒤에 처리될 수 있습니다 — 어느 쪽인지는 실기 확인 전입니다.
- 한 세션에서 기다리는 Stop 훅은 하나뿐입니다(겹친 Stop 은 기다리지 않고 끝남). 같은 글을 두 번 넣거나 같은 답을 두 번 올리지 않습니다.
- 세션 시작·종료, `$sessiontalk off`/`leave`, 계정 결속 변경이 있으면 기다림을 끝냅니다(시작·종료는 대기 모드도 끔).
- 본체 등록 신고 `idle_receive` 는 계속 `false` 입니다 — 쉬는 창 수신은 사용자가 켠 대기 모드 동안에만 일어나기 때문입니다. `codex queue`·별도 상주 프로세스는 쓰지 않습니다.

## 확인한 환경

- Codex CLI `0.177.3`, Linux, Python 3, ChatGPT 구독 로그인(0.1.x 실기 시험).
- Codex CLI `0.177.4`: 로그인 없이 임시 `CODEX_HOME` 에 로컬 marketplace 로 0.2.0 설치·`plugin list` 표시·스킬 인식까지만 확인했습니다. **훅(대기 모드 포함) 실기 시험은 아직입니다.**
- CLI `0.166.0`에서는 설치·활성으로 표시돼도 이 꾸러미의 훅이 0개로 표시됐습니다. `0.177.3`에서는 훅 6개를 인식했습니다. 중간 버전의 지원 여부는 확인하지 않았습니다.
- 기본 서버: `https://sessiontalk.app/sessiontalk/pm/api/v1/st/plugin/v1`(0.2.4 · 정식 도메인 — 예전 `3-38-60-10.sslip.io`).
- 설치는 계정 연결과 별개입니다. 먼저 훅이 실제로 실행되는지 확인하세요.

## 수동 설치 (공개 marketplace 에 Codex 항목이 없을 때)

`daeca3a`의 루트 marketplace에는 Claude 항목만 있었습니다. 그런 판에서는 저장소를 등록하는 것만으로 Codex 플러그인이 설치되지 않습니다. 새로 받은 사본에 Codex용 로컬 catalog를 추가합니다. 아래 디렉터리가 이미 있으면 다른 새 디렉터리 이름을 쓰세요.

```sh
codex --version
codex login status
# 버전이 오래됐다면 본인의 설치 방식에 맞춰 Codex CLI를 업데이트합니다.
# npm 설치 사용자: npm install -g @openai/codex@0.177.3

git clone https://github.com/psfkpy/sessiontalk.git sessiontalk-codex-local
cd sessiontalk-codex-local
mkdir -p .agents/plugins
cat > .agents/plugins/marketplace.json <<'JSON'
{
  "name": "sessiontalk-codex-local",
  "plugins": [{
    "name": "sessiontalk-codex",
    "source": {"source": "local", "path": "./plugins/codex"},
    "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
    "category": "Productivity"
  }]
}
JSON
codex plugin marketplace add "$PWD"
codex plugin add sessiontalk-codex@sessiontalk-codex-local
codex plugin list --json
```

이 명령들은 Codex의 사용자 플러그인 설정·캐시에 설치합니다. 기존 `~/.codex/config.toml` 전체를 덮어쓰지 마세요. 위 catalog 생성은 새 clone 기준입니다. 기존 `.agents/plugins/marketplace.json`이 있는 작업 폴더에서는 덮어쓰지 말고 항목을 합쳐야 합니다.

설치 뒤 새 Codex 세션을 시작합니다. 시작 화면 또는 `/hooks`에서 플러그인의 훅 6개와 실행 스크립트를 검토하고 신뢰합니다. 이 절차를 생략하면 훅은 실행되지 않습니다.

```sh
codex
```

Codex 입력창에서 먼저 아래를 입력합니다(셸 명령이 아닙니다).

```text
$sessiontalk status
```

`Blocked by hook`과 세션톡 상태 줄이 보여야 합니다. 훅 목록이 비어 있거나 모델이 설치 안내를 답하면 연결 코드를 입력하지 마세요.

## 연결과 해제

세션톡 화면 `https://sessiontalk.app/sessiontalk/`에서 본인 계정으로 로그인해 일회용 연결 코드를 받습니다. 신뢰된 훅이 실행되는 Codex 입력창에 다음을 넣습니다.

```text
$sessiontalk <연결 코드> <세션톡 주소>
```

일반 Codex CLI 설치 흐름에서는 설치 후 사용자의 훅 신뢰 단계가 필요합니다(플러그인 훅은 실행 전 사용자 신뢰가 필요 — 공식 문서는 `/hooks` 에서 검토·신뢰하도록 안내). 신뢰 후 연결 줄을 한 번 입력하면 등록·연결·왕복 점검을 자동 수행하고, 모두 통과하면 사용 가능을 안내합니다(0.2.9: ① 훅 실행 ② 계정 연결 ③ 세션 등록 ④ 메시지 왕복 — 시험 글 1회 실제 수신·응답·서버 접수 ⑤ 대기 준비 → «ST-OK · 이제 세션톡에서 메시지를 보내세요». 통과 전에는 «연결 완료 · 자동 점검 중», 미통과 항목이 있으면 ST-OK 없이 사유).
세션톡 화면(더보기 › 연결 › 터미널(CLI) › Codex CLI)이 주는 연결 줄을 그대로 복사해 넣습니다 — 코드(`stc_…`)와 이 서버 주소 두 낱말입니다(주소는 선택 · 0.5.1 부터). 꺾쇠는 입력하지 않습니다.
코드 없이 주소만 남은 줄(`$sessiontalk https://…`)은 옮기는 사이 코드가 지워진 것으로, 훅이 «연결 코드가 빠졌습니다» 로 알립니다(공통 부품 0.5.4). **CLI에서 `/sessiontalk`는 사용자 정의 슬래시 명령으로 등록되지 않습니다.** `0.177.3`에서 `/sessiontalk status`는 `Unrecognized command`였습니다. `$sessiontalk`를 사용하세요.

같은 설치의 토큰이 있으면 새 세션은 `$sessiontalk`만으로 등록합니다. 상태 조회와 해제도 입력창에서 합니다.

```text
$sessiontalk status
$sessiontalk leave
세션톡 대기 모드
세션톡 대기 끝
```

연결 명령은 동기 훅이 모델 제출 전에 차단하고 결과만 표시합니다. 훅 미설치·미신뢰·기동 실패까지 차단을 보장하지 않습니다. 일회용 코드만 사용하고 장기 토큰을 입력하지 마세요. UI·입력 이력 등 모든 로컬 저장에서 코드가 사라진다고 보장하지 않습니다.

## 수신 확인과 답 결속

Stop 출력 자체는 수신 확인이 아닙니다. 어댑터는 출력 전에 엔진이 제공한 세션 기록의 파일 식별자·바이트 위치·경계 해시를 보관합니다. 이어지는 같은 턴의 PreModelRequest에서 다음 조건을 모두 확인합니다.

- 현재 설치·계정 결속과 열린 delivery가 그대로임.
- 기록이 같은 파일이며 기존 경계가 바뀌지 않음.
- 주입 이후 추가된 기록 안에 이 플러그인의 Stop 출처를 가진 `<hook_prompt ...>` 사용자 입력이 있음.
- 감싼 틀을 벗긴 입력 전문이 이번 delivery의 글과 공백까지 정확히 같음.
- 다른 턴·종료·중단·이후 직접 입력으로 결속이 바뀌지 않음.

조건을 만족한 뒤 common의 공개 확인 함수를 호출합니다. 같은 턴의 다음 Stop에서 그 delivery에 답을 연결하며, 다음 글이 있으면 같은 턴에서 새 delivery로 이어갈 수 있습니다. 중복 Stop과 중단 뒤 답은 재전송하지 않습니다. 직접 입력 답의 mirror는 지원하지 않습니다.

기록 형식은 CLI 0.177.3에서 관측한 형태입니다. 공식 문서는 transcript 형식의 안정성을 보장하지 않습니다. 기록 부재·교체·손상·4MiB 초과 증분·알 수 없는 입력 형태에서는 확인하지 않습니다. 이 경우 모델이 답해도 본체 업로드는 보류될 수 있습니다. 임의 인용문·표지 문자열·stop_hook_active만으로 확인하지 않습니다.

`codex.json`(0600)에는 원문 대신 턴·delivery·해시·기록 위치만 보관합니다. 대기 모드 상태는 `codex-wait.json`(켬/끔·이어가기 횟수·시각만)에 둡니다. 턴 id 는 공통 부품의 `turn_key`/`turn_matches` 로 저장·비교합니다(120자 이하는 그대로, 더 길면 고정 길이 지문 · 예전 판이 120자로 잘라 적은 기록도 같은 턴으로 인정). holding 갱신은 훅 실행 때만 이루어지며 자동 연장은 약속하지 않습니다.

## 실제 시험과 검증

0.1.0 / CLI 0.177.3 / 운영 본체에서 연결·수신·모델 답 생성까지 성공했으나 답 업로드가 실패했습니다. 원인은 같은 턴의 첫 Stop을 최종 종료로 간주한 처리였습니다. 0.1.1은 이 경로를 별도 회귀 시험으로 고정합니다.

2026-12-12 수정판 재시험: 별도 Codex CLI 0.177.3 대화형 세션과 시험용 FakeHub에서 연결 → 턴 경계 수신 → 모델 답 → delivered 확인 → reply_to 답 업로드까지 확인했습니다. 첫 글의 답 `42`, 다음 일반 턴에서 연속 수신한 두 글의 답 `42`·`17`이 각각 원래 글로 한 번씩 올라갔습니다. 운영 본체를 대상으로 한 수정판 재시험은 아직 남아 있습니다.

0.2.0 개발 저장소 합성 회귀(`codex/tests` — 기존 40건 + 대기 모드 11건)는 FakeHub 기준으로 통과했습니다: 켬/끔·연결 전 안내, 기다리는 중 도착한 글의 같은 턴 주입과 답 1회 업로드, 예산 만료 이어가기·이어가기 상한, 연속 상한, Esc(Interrupt)·직접 입력·연결 끔에 의한 해제, 겹친 Stop. 실제 CLI 시험과 합성 시험은 별개이며, **대기 모드의 실기 시험은 남아 있습니다.** 본체 쪽 깨우기(queue)와 Codex Cloud는 시험·지원 범위에 포함하지 않습니다.

## 분리 실행 검사

공개 저장소의 Codex 폴더에서:

```sh
cd plugins/codex
python3 -I -B -m unittest discover -s tests -p test_scaffold.py -v
```

이 검사는 운영 왕복 시험이 아닙니다. 통합 시험에는 별도 FakeHub 모듈이 필요하며, 없으면 skip될 수 있습니다. 개발 저장소 경로 `sessiontalk_plugin/`이나 공개하지 않은 `REVIEW_COMMON.md`를 설치 전제조건으로 삼지 않습니다.

공식 참고: [CLI 플러그인 명령](https://learn.chatgpt.com/docs/cli/reference), [로컬 marketplace](https://developers.openai.com/plugins/build/plugins), [훅 검토·신뢰](https://learn.chatgpt.com/docs/hooks).
