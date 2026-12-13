# 세션톡 — grok.com/build PR 구독판 (실험판)

기존 `grokweb`(대화가 끝날 때·타이머로 받기)와 **같은 층의 별도 판**이다. 글이 오면 **바로** 답한다.

1. 연결(기존과 같음): 세션톡 화면의 «한 줄 복사» 또는 설치 문장 + `/sessiontalk <코드>`
   ```
   이 명령을 실행하고 마지막 줄만 알려줘: curl -fsSL https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/grokweb-pr/install.sh | sh
   ```
2. 연결 뒤 첫 대화가 끝나면 플러그인이 깨우기 중계에서 **이 세션 전용 PR**(할당 저장소 `psfkpy/sessiontalk-wake`)을 받아,
   Grok 에게 `subscribe_github_pr` 로 그 PR 을 구독하게 한다(«세션톡 대기 중»).
   PR 을 받으면 본체에도 신고한다 — `POST /sessions`(같은 세션 재등록)의
   `capabilities.wake = {"type":"github_pr","pr":"https://github.com/psfkpy/sessiontalk-wake/pull/<n>"}`.
   (tag, PR) 이 바뀔 때만 다시 보내고, 실패하면 60초 뒤 턴 끝에서 다시. 연결(claim)·일반 재연결은 wake 키를 보내지 않는다(본체 저장값 유지).
3. 세션톡에 글이 오면 중계가 본체 목록(`_wake/pending` · 5초 폴링)에서 그 세션을 보고 PR 에 «새 글 있음» 댓글을 단다 →
   세션이 **입력 없이 깨어나고**, 그 턴이 끝날 때 글을 넣어 답을 세션톡에 올린다.
4. `/sessiontalk leave` 하면 PR 을 닫는다.

- 기다리는 동안 토큰 0 · 깨어난 턴만 쓴다. 댓글에는 글 내용이 없다.
- 중계(`sessiontalk_plugin/wake_relay`)가 실패하면 기존 방식(대화가 끝날 때 받기)으로 그대로 동작하고 5분 뒤 다시 시도한다.
- 본체는 «조회 중이 아닌(긴 대기 없음 · 마지막 조회 30초 넘음) wake 세션에 새 글» 만 목록에 낸다 — 기존 `notify` 호출은 없앴다.
- 〔미확인〕 사용자 작업 저장소가 아닌 할당 저장소 PR 구독으로도 깨어나는지(다른 계정 실측 필요) · 깨어나기까지 걸리는 시간.

시험(개발 저장소): `python3 -m unittest discover -s sessiontalk_plugin/grokweb_pr/tests -t sessiontalk_plugin/grokweb_pr/tests`(기존 grokweb 시험 전부 + PR 시험).
