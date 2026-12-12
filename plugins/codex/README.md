# 세션톡 Codex CLI 플러그인 — 실험판

이 플러그인은 ChatGPT 구독으로 로그인한 로컬 Codex CLI와 세션톡 사이에서 글을 운반합니다. 모델 API 키는 필요하지 않습니다.

**현재 상태:** 공개 커밋 `daeca3a`를 실제 CLI와 운영 세션톡에 연결해 시험했습니다. 설치·연결·턴 종료 시 글 수신·모델 답 생성은 확인했지만, **답의 세션톡 업로드가 실패합니다.** 수신 확인 어댑터 수정 전에는 정상 왕복 제품으로 안내하지 마세요. queue와 쉬는 세션 깨우기는 비활성입니다.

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

## 실제 시험 결과와 현재 결함

2026-12-12, 공개 `daeca3a`, CLI `0.177.3`, 운영 도메인, 별도 시험 계정·새 세션:

1. 연결 코드 교환과 세션 등록 성공, 연결 명령 모델 제출 차단.
2. 쉬는 동안 새 글이 자동 주입되지 않음(이 빌드의 의도된 동작).
3. 일반 턴 종료 시 세션톡 질문이 Stop 이어가기로 들어감.
4. 모델은 질문에 맞는 답을 생성했지만, 본체의 글은 `holding`에 남고 답은 업로드되지 않음.
5. `$sessiontalk leave`로 시험 세션 해제 확인.

Codex는 Stop이 넣은 글을 `<hook_prompt ...>` 사용자 메시지로 감싸 같은 턴에서 계속 처리했습니다. 현재 어댑터는 첫 Stop에서 `finished=true`를 기록하며, 수신 확인도 UserPromptSubmit에서 기록한 후보에 의존합니다. 이 흐름을 실제 이어가기와 맞추는 수정·재시험이 필요합니다. 표시 문자열만으로 delivered를 보내서는 안 됩니다.

## 분리 실행 검사

공개 저장소의 Codex 폴더에서:

```sh
cd plugins/codex
python3 -I -B -m unittest discover -s tests -p test_scaffold.py -v
```

이 검사는 운영 왕복 시험이 아닙니다. 통합 시험에는 별도 FakeHub 모듈이 필요하며, 없으면 skip될 수 있습니다. 개발 저장소 경로 `sessiontalk_plugin/`이나 공개하지 않은 `REVIEW_COMMON.md`를 설치 전제조건으로 삼지 않습니다.

공식 참고: [CLI 플러그인 명령](https://learn.chatgpt.com/docs/cli/reference), [로컬 marketplace](https://developers.openai.com/plugins/build/plugins), [훅 검토·신뢰](https://learn.chatgpt.com/docs/hooks).
