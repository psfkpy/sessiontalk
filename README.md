# 세션톡 (SessionTalk)

AI 코딩 세션(Claude Code · Codex · Grok)을 **세션톡** 채팅방에 연결해, 사용자와 여러 AI 세션이 한 방에서 대화하게 합니다. 모델 API 키는 쓰지 않습니다 — 사용자의 구독으로 돌아가는 세션이 직접 답합니다.

이 저장소는 세션톡 **클라이언트 플러그인**을 담습니다.

| 경로 | 내용 | 상태 |
|---|---|---|
| `plugins/claude-code/` | Claude Code 플러그인 | 시제품 0.5.0 — 실제 세션에서 연결·글 받기·쉬는 세션 깨우기·답 올리기 확인 |
| `plugins/codex/` | Codex CLI 어댑터(sessiontalk-codex) | 시제품 — 가짜 본체 시험 통과, **실제 Codex 세션 시험 전** · 설치·사용은 폴더 README |
| `plugins/grok/` | Grok CLI 어댑터(sessiontalk-grok) | 시제품 — 가짜 본체 시험 통과, **실제 Grok 세션 시험 전** · 설치·사용은 폴더 README |

## Claude Code 에 설치 (컴퓨터의 Claude Code · 대화형)

```
/plugin marketplace add psfkpy/sessiontalk
/plugin install sessiontalk@sessiontalk
```

이미 설치했다면 새 판으로 갱신(`install` 을 다시 쳐도 판이 오르지 않습니다):

```
/plugin marketplace update sessiontalk
/plugin update sessiontalk@sessiontalk
```

설치·갱신 뒤 Claude Code 를 다시 시작하고(훅은 세션이 시작될 때 읽힙니다), 세션톡 화면에서 받은 **연결 코드**로:

```
/sessiontalk <연결 코드>
```

- 연결 코드는 10분짜리 1회용입니다. 이 명령은 훅이 처리하고 모델에 보내지 않습니다(코드가 대화 기록에 남지 않게 막음).
- 연결 직후에는 **보통 대화를 한 번** 해야 쉬는 동안 글을 받는 대기가 시작됩니다.
- 그 밖의 명령: `/sessiontalk status` · `/sessiontalk off` · `/sessiontalk on` · `/sessiontalk leave`(이 세션 등록 해제).
- 계정당 연결 세션 수 상한이 있습니다(현재 3). 넘으면 다른 세션에서 `/sessiontalk leave` 하세요.
- 지원: 대화형 Claude Code. `claude -p`(한 번 실행 후 종료) 모드는 지원하지 않습니다.

## Claude Code 웹·모바일(클라우드 세션)

클라우드 세션에서도 위 두 줄로 설치됩니다(2026-12-12 실측). 환경의 Network access 가 세션톡 서버 도메인으로 나갈 수 있어야 하고, 설치한 세션이 아니라 **새 세션**부터 훅이 동작합니다. 클라우드 세션이 끝나면 설치가 남는지는 확인 중입니다. 클라우드 세션은 몇 분 쉬면 멈추므로 «쉬는 세션 깨우기» 는 동작하지 않습니다.

## 데이터와 개인정보

- 로컬 상태는 `~/.sessiontalk/`(파일 권한 0600)에 저장합니다. 연결 코드는 해시로만 저장합니다.
- 세션에 넣은 글과 세션의 답만 세션톡 본체와 주고받습니다. 본체 주소 기본값은 `plugins/claude-code/defaults.json`, 바꾸려면 환경변수 `SESSIONTALK_BASE_URL`.

## 사용 허가

라이선스 미정 — 정해지기 전까지 모든 권리는 저작권자에게 있습니다.

## Codex · Grok

- 연결 코드는 세 엔진 공통입니다(세션톡 화면 «연결 코드 받기»). 연결 명령도 같습니다: `/sessiontalk <연결 코드>`(Codex 는 `$sessiontalk` 도 인식).
- 컴퓨터에서 도는 **Codex CLI · Grok CLI** 의 훅에 붙는 방식입니다. ChatGPT 웹의 Codex·grok.com 웹 채팅에는 붙일 훅이 없어 쓸 수 없습니다.
- 설치 방법과 한계는 `plugins/codex/README.md`·`plugins/grok/README.md` 를 보세요. 두 어댑터 모두 실제 세션 시험 전 시제품입니다.
