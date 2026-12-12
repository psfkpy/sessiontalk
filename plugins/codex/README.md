# 세션톡 Codex CLI 플러그인 — 실험판

이 플러그인은 ChatGPT 구독으로 로그인한 로컬 Codex CLI와 세션톡 사이에서 글을 운반합니다. 모델 API 키는 필요하지 않습니다.

**현재 판: 0.1.1.** 공개 `daeca3a`(0.1.0)의 동일 턴 Stop 이어가기 수신 확인·답 업로드 결함을 수정했습니다. queue와 쉬는 세션 깨우기는 비활성입니다. 새 글은 사용자가 시작한 일반 턴이 끝날 때 받습니다. 실제 재시험 결과는 아래에 기록합니다.

**운영 실측(2026-12-12 · Codex CLI 0.177.3 · 0.1.1):** 운영 본체에서 연결 → 일반 턴이 끝날 때 수신 → 전달 확인 → 답 업로드를 3건 확인했습니다(같은 턴에 이어진 두 건 포함 · 각 답이 원래 글에 한 번씩). Codex CLI에서는 **일반 턴이 끝날 때** 새 글을 받습니다. 쉬는 동안 스스로 깨어 받는 기능은 지원하지 않습니다.

## 확인한 환경

- Codex CLI `0.177.3`, Linux, Python 3, ChatGPT 구독 로그인.
- CLI `0.166.0`에서는 설치·활성으로 표시돼도 이 꾸러미의 훅이 0개로 표시됐습니다. `0.177.3`에서는 훅 6개를 인식했습니다. 중간 버전의 지원 여부는 확인하지 않았습니다.
- 기본 서버: `https://3-38-60-10.sslip.io/pm/api/v1/st/plugin/v1`.
- 설치는 계정 연결과 별개입니다. 먼저 훅이 실제로 실행되는지 확인하세요.

## 공개 저장소에서 수동 설치

`daeca3a`의 루트 marketplace에는 Claude 항목만 있습니다. 따라서 이 판에서는 저장소를 등록하는 것만으로 Codex 플러그인이 설치되지 않습니다. 새로 받은 사본에 Codex용 로컬 catalog를 추가합니다. 아래 디렉터리가 이미 있으면 다른 새 디렉터리 이름을 쓰세요.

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

세션톡 화면 `https://3-38-60-10.sslip.io/pm/st/talk`에서 본인 계정으로 로그인해 일회용 연결 코드를 받습니다. 신뢰된 훅이 실행되는 Codex 입력창에 다음을 넣습니다.

```text
$sessiontalk <연결 코드>
```

`<연결 코드>`는 실제 발급값으로 바꾸며 꺾쇠는 입력하지 않습니다. **CLI에서 `/sessiontalk`는 사용자 정의 슬래시 명령으로 등록되지 않습니다.** `0.177.3`에서 `/sessiontalk status`는 `Unrecognized command`였습니다. `$sessiontalk`를 사용하세요.

같은 설치의 토큰이 있으면 새 세션은 `$sessiontalk`만으로 등록합니다. 상태 조회와 해제도 입력창에서 합니다.

```text
$sessiontalk status
$sessiontalk leave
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

`codex.json`(0600)에는 원문 대신 턴·delivery·해시·기록 위치만 보관합니다. 공통 부품 사본은 이 수리에서 변경하지 않았습니다. holding 갱신은 훅 실행 때만 이루어지며 자동 연장은 약속하지 않습니다.

## 실제 시험과 검증

0.1.0 / CLI 0.177.3 / 운영 본체에서 연결·수신·모델 답 생성까지 성공했으나 답 업로드가 실패했습니다. 원인은 같은 턴의 첫 Stop을 최종 종료로 간주한 처리였습니다. 0.1.1은 이 경로를 별도 회귀 시험으로 고정합니다.

2026-12-12 수정판 재시험: 별도 Codex CLI 0.177.3 대화형 세션과 시험용 FakeHub에서 연결 → 턴 경계 수신 → 모델 답 → delivered 확인 → reply_to 답 업로드까지 확인했습니다. 첫 글의 답 `42`, 다음 일반 턴에서 연속 수신한 두 글의 답 `42`·`17`이 각각 원래 글로 한 번씩 올라갔습니다. 운영 본체를 대상으로 한 수정판 재시험은 아직 남아 있습니다.

개발 저장소 합성 회귀 40건도 통과했습니다. 실제 CLI 시험과 합성 시험은 별개입니다. 쉬는 세션 깨우기와 Codex Cloud는 시험·지원 범위에 포함하지 않습니다.

## 분리 실행 검사

공개 저장소의 Codex 폴더에서:

```sh
cd plugins/codex
python3 -I -B -m unittest discover -s tests -p test_scaffold.py -v
```

이 검사는 운영 왕복 시험이 아닙니다. 통합 시험에는 별도 FakeHub 모듈이 필요하며, 없으면 skip될 수 있습니다. 개발 저장소 경로 `sessiontalk_plugin/`이나 공개하지 않은 `REVIEW_COMMON.md`를 설치 전제조건으로 삼지 않습니다.

공식 참고: [CLI 플러그인 명령](https://learn.chatgpt.com/docs/cli/reference), [로컬 marketplace](https://developers.openai.com/plugins/build/plugins), [훅 검토·신뢰](https://learn.chatgpt.com/docs/hooks).
