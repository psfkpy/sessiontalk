#!/usr/bin/env python3
"""세션톡 · grok.com/build(클라우드) 어댑터 — Cursor식 `.cursor/hooks.json` 훅 진입점.

    python3 .cursor/sessiontalk/st_cursor.py beforeSubmitPrompt | afterAgentResponse | stop      (훅 입력 JSON 은 stdin)

〔실측 2026-12-13 · grok.com/build 클라우드 · 회장님 계정 탐침〕
  · 저장소의 .cursor/hooks.json 훅이 같은 창에서 바로 돈다(새 작업 불필요).
  · beforeSubmitPrompt: prompt(입력 전문) · conversation_id(= session_id) · model · transcript_path=None
  · afterAgentResponse: text(답 전문) · conversation_id
  · stop: status("completed") · loop_count · generation_id · transcript_path=None
  · stop 출력 {"followup_message": 글} → 같은 대화에서 한 실행 더 돈다. 그 실행의 stop 은 loop_count=1,
    generation_id = "stop-hook-followup:<대화>:<글을 넣은 실행의 generation_id>:<…>:1:run".
    그 후속 실행에서는 beforeSubmitPrompt 가 돌지 않았다.
  → 수신 확인 = 다음 stop 의 generation_id 가 «우리가 글을 넣은 실행 id» 로 정확히 이어질 때(공통 강한 증거 engine_followup).
    답 = 그 실행의 afterAgentResponse text.
상태·잠금·재시도·결속은 같은 폴더 stplugin.py(공통 부품 사본)가 한다. 어떤 실패도 세션을 막지 않는다.

명령 체계(다른 엔진과 같은 한 벌 — 사용자가 이 창에 입력):
    /sessiontalk <연결 코드>     연결 + 대기 모드 자동 진입(입력은 모델로 가고, 턴 끝 훅이 대기 지시를 후속 글로 넣는다)
    /sessiontalk wait [on|off]   대기 모드 켬(다시 켬) / 끔      (옛 말 «세션톡 대기 모드» / «세션톡 대기 끝» 도 같은 뜻)
    /sessiontalk status | leave  상태 / 떠나기(공통 부품)

세션톡 대기 모드(모델이 직접 부르는 명령 · 저장소 맨 위에서):
    python3 .cursor/sessiontalk/st_cursor.py wait [--max-min N]        받은 글이 올 때까지 막고 있다가 글·답 번호를 찍고 끝난다
    python3 .cursor/sessiontalk/st_cursor.py reply <답 번호>  <<'ST_REPLY_END'   답 글은 표준 입력으로(따옴표·줄바꿈 걱정 없음)
〔그록 세션 자기 진술 2026-12-14〕 셸 명령은 최대 119분 막고 있을 수 있고 그동안 모델은 돌지 않는다(≈토큰 0).
보편 깨우기는 subscribe_timer 뿐(60초~ · 반복 · «이 에이전트가 쉴 때» 발화) — 대기 고리가 끊기면 타이머가 다시 연다.

스스로 업데이트(사용자가 신경 쓰지 않게):
    python3 .cursor/sessiontalk/st_cursor.py update [--force]      지금 새 판 확인(--force 면 확인 간격 무시)
  · 입력 훅이 «/sessiontalk <코드> 연결 성공» 때 바로, 그 밖에는 UPDATE_EVERY_S 에 한 번, 공개 저장소의 이 파일 머리에서 TOOL_VERSION 을 읽어
    더 새 판이면 st_cursor.py·stplugin.py·defaults.json·repo-hooks.json 을 받아 검사(비지 않음·compile()·JSON)한 뒤에만 바꿔 놓는다.
    이전 파일은 세션톡 홈(grokweb_backup/)에 둔다. 상한 UPDATE_BUDGET_S · 어떤 실패도 조용히 넘어간다(돌고 있는 설치를 깨지 않는다).
  · 받는 곳: SESSIONTALK_SRC(시험·거울) → 없으면 공개 저장소. 끄기: SESSIONTALK_AUTO_UPDATE=0.
  · .cursor/sessiontalk/ 에 설치된 경우에만 돈다(개발 저장소·마켓플레이스 판은 건드리지 않는다).
"""
import json
import os
import random
import re
import sys
import time
from urllib.parse import urlsplit

# 도구 판 — 공개 저장소의 같은 파일 머리(첫 8KB 안)에서 이 줄을 읽어 비교한다. 판을 올릴 때 이 값만 올린다.
TOOL_VERSION = "0.6.3"

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stplugin as S  # noqa: E402

ENGINE = "grok"          # 본체·공통 부품이 받는 엔진 이름은 claude·codex·grok 셋뿐 — 세션 키(bc-…)가 CLI 세션 키(uuid)와 달라 겹치지 않는다
FOLLOWUP_PREFIX = "stop-hook-followup:"
# 〔미확인〕 후속 글 연속 상한 — Cursor식 훅의 문서값을 아직 못 봤다. 넘으면 엔진이 무시할 수 있어 안전하게 작게 둔다.
INJECT_CAP = 4
PROMPT_RE = re.compile(r"^\s*/sessiontalk(?:[ \t]+([^\r\n]*?))?\s*$")
KEEPALIVE_EVERY_S = 180      # 깨어 있기 타이머 간격(3분) — Claude 웹 실측 끊김(약 4~5분)보다 짧게. grok.com/build 의 멈춤 시점은 〔미실측〕
KEEPALIVE_DEFAULT_H = 4.0
KEEPALIVE_MAX_H = 24.0
# 대기 모드 마법 입력 — 첫 줄이 이 말로 시작하면(타이머 프롬프트는 뒤에 안내를 붙인다). /sessiontalk wait [off] 도 같다.
WAIT_ON_WORDS = "세션톡 대기 모드"
WAIT_OFF_WORDS = "세션톡 대기 끝"
WAIT_ON_CMD = "/sessiontalk wait"
WAIT_OFF_CMD = "/sessiontalk wait off"
WAIT_TIMER = "sessiontalk-wait"
# 코드가 아닌 /sessiontalk 첫 낱말 — 이것들이 아니면 연결 코드로 보고, 연결이 되면 대기 모드로 들어간다
NON_CODE_WORDS = ("status", "on", "off", "leave", "mirror", "keepalive", "wait")
WAIT_DEFAULT_MIN = 55.0      # 한 번 막고 있는 시간 — 셸 상한(119분)보다 한참 짧게
WAIT_MAX_MIN = 115.0
REPLY_ID_RE = re.compile(r"^d[0-9a-f]{12}$")
TIMEOUT_LINE = "대기 시간 끝 — 같은 명령을 다시 실행해 계속 기다리세요"


def _key(ev):
    for k in ("conversation_id", "session_id"):
        v = ev.get(k)
        if isinstance(v, str) and S.KEY_RE.match(v):
            return v
    return None


def _session(key):
    try:
        return S.Session(ENGINE, key)
    except ValueError:
        return None


def _hm(ts):
    return time.strftime("%H:%M UTC", time.gmtime(ts))


# ───────────── 명령 ─────────────
def keepalive_command(key, rest):
    sess = _session(key)
    if sess is None or not sess.active():
        return {"ok": False, "line": "세션톡 깨어 있기: 먼저 /sessiontalk <연결 코드> 로 연결하세요"}
    sub = rest[0].lower() if rest else ""
    now = time.time()
    if sub == "off" and len(rest) == 1:
        sess.update(gw_ka_until=0, gw_ka_pending="off")
        return {"ok": True, "pass": True,
                "line": "세션톡 깨어 있기 끔 — 이 대화가 끝날 때 걸어 둔 타이머를 풀라고 알립니다"}
    if sub == "on" and len(rest) <= 2:
        try:
            hours = float(rest[1]) if len(rest) == 2 else KEEPALIVE_DEFAULT_H
        except ValueError:
            hours = -1.0
        if not 0 < hours <= KEEPALIVE_MAX_H:
            return {"ok": False, "line": "세션톡 깨어 있기: 시간은 0보다 크고 %g 이하(예: /sessiontalk keepalive on 2)" % KEEPALIVE_MAX_H}
        until = now + hours * 3600
        sess.update(gw_ka_until=until, gw_ka_pending="on")
        return {"ok": True, "pass": True,
                "line": "세션톡 깨어 있기 켬(%s까지) — 이 대화가 끝날 때 %d분마다 «세션톡 확인» 타이머를 걸라고 알립니다(타이머마다 구독 사용량이 듭니다)"
                        % (_hm(until), KEEPALIVE_EVERY_S // 60)}
    if not rest:
        until = float((sess.state() or {}).get("gw_ka_until") or 0)
        return {"ok": True, "line": "세션톡 깨어 있기: " + ("켜짐(%s까지)" % _hm(until) if until > now else "꺼짐")}
    return {"ok": False, "line": "사용법: /sessiontalk keepalive on [시간] | off"}


def _keepalive_text(state):
    """깨어 있기 요청이 걸려 있으면 그 지시문(후속 글로 넣는다)."""
    pend = state.get("gw_ka_pending")
    if pend == "on":
        until = float(state.get("gw_ka_until") or 0)
        return ("[세션톡 깨어 있기] 사용자가 /sessiontalk keepalive on 으로 켰습니다(%s까지). subscribe_timer 도구로 %d초마다 "
                "«세션톡 확인» 이라는 후속을 걸어 주세요(종료 시각까지). 타이머로 깨어나면 «확인» 한 단어만 답하고 끝내세요. "
                "그 밖의 일은 하지 마세요." % (_hm(until), KEEPALIVE_EVERY_S))
    if pend == "off":
        return "[세션톡 깨어 있기] 사용자가 껐습니다. 걸어 둔 «세션톡 확인» 타이머를 해제하고 «해제» 한 단어만 답하세요."
    return None


def _wait_word(prompt):
    """대기 모드 마법 입력이면 'on'|'off', 아니면 None. 첫 줄이 그 말로 시작해야 한다(타이머 프롬프트는 뒤에 안내가 붙는다)."""
    first = (prompt or "").strip().split("\n", 1)[0].strip()
    if first.startswith(WAIT_OFF_WORDS):
        return "off"
    if first.startswith(WAIT_ON_WORDS):
        return "on"
    return None


WAIT_ON_LINE = "세션톡 대기 모드 켬 — 이 창은 세션톡 글을 기다리는 전용 창이 됩니다(끄려면 %s)" % WAIT_OFF_CMD


def _wait_switch(key, word, prompt, joined=None):
    """대기 모드 켬/끔 — 입력은 모델로 보낸다(모델이 타이머·대기 명령을 써야 한다). 턴 끝 훅이 정확한 지시를 후속 글로 넣는다.
    beforeSubmitPrompt 는 입력을 통과/차단만 할 수 있고 글을 바꿔 쓸 수 없다(출력 칸 continue·user_message 뿐 — 이 파일 실측 주석)."""
    sess = _session(key)
    if sess is None or not sess.active():
        line = ("세션톡 대기 모드: 아직 세션톡에 연결돼 있지 않습니다 — 세션톡 화면에서 연결 코드를 받아 /sessiontalk <코드> 로 연결하세요"
                "(연결되면 대기 모드가 저절로 켜집니다)")
        return {"continue": True, "user_message": (joined + "\n" + line) if joined else line}
    S.user_prompt(ENGINE, key, prompt)
    sess.update(gw_wait=word, gw_wait_pending=word, gw_connect_note=None)
    sess.log("gw_wait_switch", word=word)
    line = (WAIT_ON_LINE if word == "on"
            else "세션톡 대기 모드 끔 — 대기 타이머를 풀라고 알립니다(다시 켜려면 %s)" % WAIT_ON_CMD)
    return {"continue": True, "user_message": (joined + "\n" + line) if joined else line}


def on_prompt(ev, key):
    prompt = ev.get("prompt") if isinstance(ev.get("prompt"), str) else ""
    m = PROMPT_RE.match(prompt)
    word = None if m else _wait_word(prompt)
    if word:
        return _wait_switch(key, word, prompt, _pending_connect(ev, key))
    if not m:
        joined = _pending_connect(ev, key)
        sess = _session(key)
        if sess is not None and sess.active() and "st:" in prompt and \
                any(("st:" + d["delivery_id"]) in prompt for d in S.open_deliveries(sess)) and \
                not any(S.input_matches(prompt, d["text"], ("",)) for d in S.open_deliveries(sess)):
            # 우리가 넣은 글이 (다른 틀에 감싸여) 입력으로 다시 들어온 것 — 사용자 턴이 아니다. 사용자 턴으로 치면
            # 결속 대상(turn_origin)이 «사용자» 로 바뀌어 그 글의 답이 버려진다(2026-12-13 실측 의심 경로). 확인은 턴 끝 표지로 한다.
            sess.log("gw_prompt_injected", n=len(prompt))
            return {"continue": True}
        S.user_prompt(ENGINE, key, prompt)
        if sess is not None and sess.active():
            # 사용자가 다른 글을 썼다 — 돌고 있는 대기 명령은 이것을 보고 멈춘다. 켜기 대기 중이던 후속 지시도 거둔다.
            sess.update(lambda s: s.update(gw_user_seq=int(s.get("gw_user_seq") or 0) + 1), gw_wait_pending=None,
                        gw_connect_note=None)
        return {"continue": True, "user_message": joined} if joined else {"continue": True}
    args = (m.group(1) or "").strip()
    words = args.split()
    if words and words[0].lower() == "wait" and len(words) <= 2 and words[1:] in ([], ["on"], ["off"]):
        return _wait_switch(key, "off" if words[1:] == ["off"] else "on", prompt)
    # (0.6.2) «/sessiontalk <코드> <주소>»(공통 부품 0.5.1 연결 줄)도 연결 — 전에는 한 낱말만 코드로 봐 주소가 붙으면 연결은 되고
    #   대기 모드(타이머)에 들어가지 않았다(저장소 방식 A5 의 매번 줄이 이 꼴).
    is_code = (len(words) == 1 or (len(words) == 2 and re.match(r"https?://", words[1]) is not None)) \
        and words[0].lower() not in NON_CODE_WORDS
    try:
        if words and words[0].lower() == "keepalive":
            res = keepalive_command(key, words[1:])
        else:
            cwd = None
            roots = ev.get("workspace_roots")
            if isinstance(roots, list) and roots and isinstance(roots[0], str):
                cwd = roots[0]
            res = S.run_command(ENGINE, key, args, cwd, capabilities={"idle_receive": False, "env": "web"})
        line = S.scrub(res.get("line") or "") or "세션톡: 처리했습니다"
    except Exception:
        res, line = {}, "세션톡 처리에 실패했습니다."
    line = S._CODE_PAT.sub("[가림]", line)
    if is_code and res.get("ok"):
        sess = _session(key)
        if sess is not None and sess.active():
            return _connected_enter_wait(sess, key, prompt, line)
    if res.get("pass"):
        # 깨어 있기 켬/끔은 모델이 타이머 도구를 써야 하므로 입력을 막지 않는다(코드 없는 명령이라 모델로 가도 안전).
        S.user_prompt(ENGINE, key, prompt)
        return {"continue": True, "user_message": line}
    return {"continue": False, "user_message": line}


def _connected_enter_wait(sess, key, prompt, line):
    """/sessiontalk <코드> 로 연결됐다 → 대기 모드로 바로 들어간다.
    입력 훅은 글을 통과/차단만 할 수 있다(바꿔 쓰기·모델용 덧글 칸 없음). 막으면(continue:false) 모델 턴이 안 돌아 턴 끝 훅도
    없고 대기 지시를 넣을 길이 없다 → 입력을 모델로 통과시키고, 그 턴 끝 훅이 «연결 상태 + 대기 지시» 를 후속 글로 넣는다
    («세션톡 대기 모드» 켜기와 같은 길). 코드는 이 훅이 이미 써 버린 1회용이라 모델이 봐도 다시 쓸 수 없다 — 후속 글이 되풀이 말라고 알린다."""
    S.user_prompt(ENGINE, key, prompt)
    sess.update(gw_wait="on", gw_wait_pending="on", gw_connect_note=line)
    sess.log("gw_connect_wait")
    _UPDATE_NOW["force"] = True          # 연결 성공 = 새 판 확인(간격 무시 · 훅 출력을 내보낸 뒤 상한 안에서)
    return {"continue": True, "user_message": line + "\n" + WAIT_ON_LINE}


CONNECT_NOTE = ("[세션톡 연결 상태] %s\n앞 입력의 /sessiontalk 뒤 문자열은 세션톡 1회용 연결 코드이고, 훅이 이미 써서 연결을 마쳤습니다 — "
                "그 코드를 다시 쓰거나 실행하거나 답에 되풀이하지 마세요.\n\n")


# ───────────── 한 줄 연결(install.sh <코드>) ─────────────
# 설치 셸은 대화 번호를 모른다 → 코드를 보관 파일에 두고, 대화 번호를 아는 다음 훅(입력·턴 끝)이 꺼내 연결한다.
# 〔실측 2026-12-13〕 같은 턴 안에서 새로 만든 훅은 그 턴의 stop 에는 돌지 않고 다음 입력부터 돈다.
PENDING_MAX_AGE_S = 600      # 연결 코드 유효 10분(본체 CODE_TTL_S)과 같게 — 더 오래된 보관 코드는 버린다


def _take_pending():
    path = os.path.join(S.home(), "pending_connect.json")
    try:
        d = S.read_json(path, None)
        os.unlink(path)
    except OSError:
        return None
    if not isinstance(d, dict) or not isinstance(d.get("code"), str):
        return None
    if time.time() - float(d.get("ts") or 0) > PENDING_MAX_AGE_S:
        return None
    url = d.get("base_url") if isinstance(d.get("base_url"), str) else ""   # (0.6.1) 한 줄 연결에 함께 온 세션톡 주소
    return (d["code"] + " " + url).strip()


def _pending_connect(ev, key):
    """보관 코드가 있고 이 대화가 아직 연결 전이면 연결한다. 반환: 결과 줄(코드 가림) 또는 None."""
    sess = _session(key)
    if sess is not None and sess.active():
        return None
    if not os.path.exists(os.path.join(S.home(), "pending_connect.json")):
        return None
    code = _take_pending()
    if not code:
        return None
    roots = ev.get("workspace_roots")
    cwd = roots[0] if isinstance(roots, list) and roots and isinstance(roots[0], str) else None
    try:
        res = S.run_command(ENGINE, key, code, cwd, capabilities={"idle_receive": False, "env": "web"})
        line = S.scrub(res.get("line") or "") or "세션톡: 처리했습니다"
    except Exception:
        line = "세션톡 연결에 실패했습니다."
    return S._CODE_PAT.sub("[가림]", line)


# 〔실측 2026-12-13 · 회장님 grok.com/build〕 받은 글 확인(engine_followup)까지 됐는데 답이 0건 — 답 직후 훅(afterAgentResponse)과
# 턴 끝 훅(stop)이 거의 동시에 돌아, 턴 끝 훅이 답 글을 받기 전에 끝났다(상태에 답 직후 훅의 시각은 남아 있었다).
# → 턴 끝에서 «확인됐는데 답 글이 아직 없으면» 잠깐 기다리고, 그래도 없으면 확인을 미뤄 두었다가 답 직후 훅이 오면 그때 결속·업로드한다.
ANSWER_WAIT_S = 3.0          # 턴 끝 훅이 답 글을 기다리는 상한 — 훅 하나가 표준 라이브러리만 읽고 쓰는 데 걸리는 시간(1초 안팎)의 몇 배
AWAIT_KEEP_S = 300.0         # 미뤄 둔 확인을 답 직후 훅이 이어받을 수 있는 시간(5분) — 넘으면 버린다(공통 부품이 다시 넣는다)


def on_response(ev, key):
    sess = _session(key)
    if sess is None or not sess.active():
        return {}
    text = ev.get("text")
    if not (isinstance(text, str) and text.strip()):
        return {}
    st = sess.state() or {}
    aw = st.get("gw_await")
    if isinstance(aw, dict) and time.time() - float(aw.get("ts") or 0) <= AWAIT_KEEP_S and aw.get("did"):
        # 턴 끝 훅이 먼저 끝난 경우 — 미뤄 둔 확인과 이 답을 함께 반영한다(그 delivery 의 답으로 결속·업로드)
        sess.update(gw_await=None, gw_last_text=None, gw_last_ts=time.time(), turn_origin=aw["did"], turn_active=True)
        sess.log("gw_late_answer")
        S.turn_end(ENGINE, key, text, confirm=[(aw["did"], "engine_followup", _tid(aw.get("gen")))], via="stop",
                   may_offer=False, turn_id=_tid(aw.get("gen")))
        return {}
    sess.update(gw_last_text=text, gw_last_ts=time.time())
    return {}


def _tid(gen):
    """엔진 턴 식별자 → 공통 부품에 넘길 짧은 지문. 〔실측 2026-12-13〕 후속 실행 generation_id 는 122자 —
    공통 부품이 delivery 의 engine_turn 을 120자로 잘라 적어, 전체 길이로 비교하는 «같은 턴» 판정이 늘 실패했다(확인은 되는데 답 0건)."""
    if not isinstance(gen, str) or not gen:
        return None
    import hashlib
    return "gw-" + hashlib.sha256(gen.encode("utf-8")).hexdigest()[:32]


def _confirm(sess, st, key, gen):
    run, did = st.get("gw_inject_run"), st.get("gw_inject_did")
    if not run or not did or not isinstance(gen, str):
        return []
    if not gen.startswith("%s%s:%s:" % (FOLLOWUP_PREFIX, key, run)):
        return []
    if any(d["delivery_id"] == did for d in S.open_deliveries(sess)):
        return [(did, "engine_followup", _tid(gen))]
    return []


def on_stop(ev, key):
    sess = _session(key)
    if sess is None or not sess.active():
        joined = _pending_connect(ev, key)
        try:
            loops = int(ev.get("loop_count") or 0)
        except (TypeError, ValueError):
            loops = 0
        if joined and loops < INJECT_CAP:
            sess = _session(key)
            if _take_wait_intent() and sess is not None and sess.active():
                # 대기 명령이 «연결 전» 이라 미뤄 둔 대기 모드 — 연결되자마자 대기 지시를 함께 넣는다
                sess.update(gw_wait="on", gw_wait_pending=None)
                return {"followup_message": "[세션톡 연결 상태] %s\n\n%s" % (joined, wait_mode_text())}
            return {"followup_message": "[세션톡 연결 상태] %s\n사용자에게 이 세션톡 연결 상태를 한 줄로 알려 주세요. "
                                        "다른 작업은 하지 마세요." % joined}
        return {}
    st = sess.state() or {}
    status = ev.get("status")
    gen = ev.get("generation_id") if isinstance(ev.get("generation_id"), str) else ""
    try:
        loops = int(ev.get("loop_count") or 0)
    except (TypeError, ValueError):
        loops = 0
    done = status in (None, "", "completed")
    answer = st.get("gw_last_text") if done else None
    confirm = _confirm(sess, st, key, gen)
    if confirm and done and not answer:
        end = time.time() + ANSWER_WAIT_S
        while time.time() < end and not answer:
            time.sleep(0.2)
            answer = (sess.state() or {}).get("gw_last_text")
        if not answer:
            # 답 글이 아직 안 왔다 — 확인을 미뤄 둔다(지금 확인하면 답 없이 결속이 닫혀 답을 잃는다).
            sess.update(gw_await={"did": confirm[0][0], "gen": gen, "ts": time.time()},
                        gw_inject_run=None, gw_inject_did=None)
            S.turn_end(ENGINE, key, None, confirm=(), via="stop", may_offer=False, turn_id=_tid(gen))
            return {}
    sess.log("gw_stop", loops=loops, answer=bool(answer), confirm=bool(confirm),
             origin=str((sess.state() or {}).get("turn_origin"))[:16])
    if confirm:
        # 후속 실행 표지는 «이 실행이 그 글의 턴» 이라는 엔진의 직접 진술이다 — 사이에 다른 입력 훅이 결속 대상을 바꿨어도
        # 이 턴의 답은 그 글의 답이다(〔실측 2026-12-13〕 확인은 됐는데 답 0건 · 끝난 뒤 turn_origin=user).
        sess.update(turn_origin=confirm[0][0], turn_active=True)
    sess.update(gw_last_text=None, gw_await=None)
    wpend = st.get("gw_wait_pending") if st.get("gw_wait_pending") in ("on", "off") else None
    # 대기 모드 지시가 걸려 있으면 받은 글은 후속 글로 넣지 않는다 — 대기 명령이 받아 답한다(같은 글을 두 길로 넣지 않게)
    res = S.turn_end(ENGINE, key, answer, confirm=confirm, via="stop",
                     may_offer=done and loops < INJECT_CAP and not wpend, turn_id=_tid(gen))
    if res.get("inject"):
        sess.update(gw_inject_run=gen, gw_inject_did=res.get("delivery_id"))
        return {"followup_message": res["inject"]}
    if wpend and done and loops < INJECT_CAP:
        note = st.get("gw_connect_note") if wpend == "on" else None
        sess.update(gw_wait_pending=None, gw_inject_run=None, gw_inject_did=None, gw_connect_note=None)
        body = wait_mode_text() if wpend == "on" else wait_off_text()
        if isinstance(note, str) and note:
            body = CONNECT_NOTE % S._CODE_PAT.sub("[가림]", note) + body
        return {"followup_message": body}
    ka = _keepalive_text(sess.state() or {})
    if ka and done and loops < INJECT_CAP:
        sess.update(gw_ka_pending=None, gw_inject_run=None, gw_inject_did=None)
        return {"followup_message": ka}
    sess.update(gw_inject_run=None, gw_inject_did=None)
    return {}


HANDLERS = {"beforeSubmitPrompt": on_prompt, "afterAgentResponse": on_response, "stop": on_stop}


# ───────────── 스스로 업데이트 ─────────────
UPDATE_SRC_DEFAULT = "https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/grokweb"
UPDATE_FILES = ("scripts/stplugin.py", "defaults.json", "repo-hooks.json", "scripts/st_cursor.py")   # 판 표시(st_cursor.py)는 맨 끝에 바꾼다
UPDATE_EVERY_S = 6 * 3600    # 입력 훅에서의 확인 간격(6시간) — 연결 성공 때는 간격 없이 확인한다
UPDATE_BUDGET_S = 3.0        # 확인+받기 전체 상한 — 훅 시간 제한이 짧다(문서값 〔미확인〕)
UPDATE_MAX_BYTES = 4 * 1024 * 1024
VERSION_RE = re.compile(r'^TOOL_VERSION = "([0-9]+(?:\.[0-9]+)*)"', re.M)
_UPDATE_NOW = {"force": False}


def _vtuple(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return ()


def _installed_dir():
    return HERE.replace(os.sep, "/").endswith("/.cursor/sessiontalk")


def _fetch(src, rel, deadline, head=False):
    """src 의 rel 파일 바이트 — 남은 시간 안에서만. 실패는 None."""
    left = deadline - time.time()
    if left <= 0.05:
        return None
    try:
        if src.startswith("http://") or src.startswith("https://"):
            import urllib.request
            hdr = {"User-Agent": "sessiontalk-grokweb/" + TOOL_VERSION}
            if head:
                hdr["Range"] = "bytes=0-8191"
            req = urllib.request.Request(src.rstrip("/") + "/" + rel, headers=hdr)
            with urllib.request.urlopen(req, timeout=left) as r:
                chunks, n = [], 0
                while True:
                    if time.time() > deadline:
                        return None
                    b = r.read(65536)
                    if not b:
                        break
                    chunks.append(b)
                    n += len(b)
                    if n > UPDATE_MAX_BYTES or (head and n >= 8192):
                        break
                return b"".join(chunks)
        with open(os.path.join(src, *rel.split("/")), "rb") as f:
            return f.read(8192 if head else UPDATE_MAX_BYTES)
    except Exception:
        return None


def _valid(rel, data):
    if not data or not data.strip():
        return False
    try:
        if rel.endswith(".py"):
            compile(data, rel, "exec")
        elif rel.endswith(".json"):
            d = json.loads(data.decode("utf-8"))
            if not isinstance(d, dict) or (rel == "repo-hooks.json" and not isinstance(d.get("hooks"), dict)):
                return False
        return True
    except Exception:
        return False


def _merge_hooks(target_dir):
    """새 repo-hooks.json 에 새 훅이 있으면 저장소 .cursor/hooks.json 에 더한다(설치와 같은 규칙 — 있는 줄은 그대로)."""
    path = os.path.join(os.path.dirname(target_dir), "hooks.json")
    try:
        with open(os.path.join(target_dir, "repo-hooks.json"), encoding="utf-8") as f:
            mine = json.load(f)
        with open(path, encoding="utf-8") as f:
            cur = json.load(f)
    except (OSError, ValueError):
        return
    changed = False
    hooks = cur.setdefault("hooks", {})
    for ev, items in (mine.get("hooks") or {}).items():
        lst = hooks.setdefault(ev, [])
        for it in items:
            if not any(isinstance(x, dict) and x.get("command") == it.get("command") for x in lst):
                lst.append(it)
                changed = True
    if changed:
        tmp = path + ".st-new"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cur, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)


def _hide_tracked(target):
    """저장소에 커밋해 둔 설치(SESSIONTALK_KEEP=1)면 업데이트로 바뀐 파일을 «바뀜» 에서 숨긴다(skip-worktree) —
    사용자 작업 커밋·PR 에 섞이지 않게. 커밋된 옛 판은 다음 세션의 출발점일 뿐이고, 그 세션에서 다시 스스로 업데이트한다."""
    repo = os.path.dirname(os.path.dirname(target))
    rels = [".cursor/sessiontalk/" + rel.rsplit("/", 1)[-1] for rel in UPDATE_FILES] + [".cursor/hooks.json"]
    try:
        import subprocess
        r = subprocess.run(["git", "ls-files", "--"] + rels, cwd=repo, capture_output=True, text=True, timeout=2)
        tracked = [x for x in r.stdout.splitlines() if x.strip()] if r.returncode == 0 else []
        if tracked:
            subprocess.run(["git", "update-index", "--skip-worktree", "--"] + tracked, cwd=repo,
                           capture_output=True, timeout=2)
    except Exception:
        pass


def self_update(force=False, budget=UPDATE_BUDGET_S, target_dir=None):
    """새 판이면 받아서 바꿔 놓는다. 반환 {"r": skip|throttled|same|unknown|bad|updated|failed, "version": …}.
    검사를 통과한 파일만 같은 폴더 임시 이름 → os.replace(파일마다 원자적) · 판 표시 파일(st_cursor.py)을 맨 끝에 —
    중간에 끊겨도 판 표시가 옛 판이라 다음 확인이 다시 한다."""
    now = time.time()
    if os.environ.get("SESSIONTALK_AUTO_UPDATE", "1") == "0":
        return {"r": "skip"}
    target = target_dir or HERE
    if target_dir is None and not _installed_dir():
        return {"r": "skip"}
    stamp = os.path.join(S.home(), "grokweb_update.json")
    last = S.read_json(stamp, {}) or {}
    if not force and 0 <= now - float(last.get("ts") or 0) < UPDATE_EVERY_S:
        return {"r": "throttled"}
    try:
        S.write_json(os.path.join(S.ensure_dir(S.home()), "grokweb_update.json"), {"ts": now, "from": TOOL_VERSION})
    except OSError:
        pass
    deadline = now + budget
    src = os.environ.get("SESSIONTALK_SRC") or UPDATE_SRC_DEFAULT
    head = _fetch(src, "scripts/st_cursor.py", deadline, head=True)
    m = VERSION_RE.search(head.decode("utf-8", "replace")) if head else None
    if not m:
        return {"r": "unknown"}
    rv = m.group(1)
    if _vtuple(rv) <= _vtuple(TOOL_VERSION):
        return {"r": "same", "version": rv}
    got = {}
    for rel in UPDATE_FILES:
        data = _fetch(src, rel, deadline)
        if data is None:
            return {"r": "unknown", "version": rv}
        if not _valid(rel, data):
            return {"r": "bad", "version": rv, "file": rel}
        got[rel] = data
    mv = VERSION_RE.search(got["scripts/st_cursor.py"].decode("utf-8", "replace"))
    if not mv or mv.group(1) != rv:      # 머리와 본문의 판이 다르다(받는 사이에 바뀜) — 다음에
        return {"r": "bad", "version": rv, "file": "scripts/st_cursor.py"}
    backup = os.path.join(S.home(), "grokweb_backup")
    staged = []
    try:
        S.ensure_dir(backup)
        for rel in UPDATE_FILES:
            name = rel.rsplit("/", 1)[-1]
            dst = os.path.join(target, name)
            if os.path.exists(dst):
                with open(dst, "rb") as f, open(os.path.join(backup, name), "wb") as g:
                    g.write(f.read())
            tmp = dst + ".st-new"
            with open(tmp, "wb") as f:
                f.write(got[rel])
            staged.append((tmp, dst))
        for tmp, dst in staged:
            os.replace(tmp, dst)
    except OSError:
        for tmp, _dst in staged:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return {"r": "failed", "version": rv}
    try:
        _merge_hooks(target)
    except Exception:
        pass
    _hide_tracked(target)
    try:
        S.write_json(stamp, {"ts": now, "from": TOOL_VERSION, "to": rv})
    except OSError:
        pass
    return {"r": "updated", "version": rv}


def cmd_update(args):
    try:
        budget = min(30.0, max(0.1, float(_opt(args, "--budget", UPDATE_BUDGET_S))))
    except ValueError:
        budget = UPDATE_BUDGET_S
    res = self_update(force="--force" in args, budget=budget)
    r = res.get("r")
    print({"updated": "세션톡 도구를 새 판 %s 로 바꿨습니다(다음 훅부터 적용)" % res.get("version"),
           "same": "세션톡 도구 판 %s — 최신입니다" % TOOL_VERSION,
           "throttled": "세션톡 도구 판 %s — 최근에 확인했습니다(--force 로 다시)" % TOOL_VERSION,
           "skip": "세션톡 도구 판 %s — 스스로 업데이트가 꺼져 있거나 설치 위치가 아닙니다" % TOOL_VERSION,
           "bad": "세션톡 새 판 %s 을 받았지만 검사에 실패해 바꾸지 않았습니다(지금 판 %s 그대로)" % (res.get("version"), TOOL_VERSION),
           }.get(r, "세션톡 도구 판 %s — 새 판을 확인하지 못했습니다(망) · 지금 판 그대로" % TOOL_VERSION))
    return 0


# ───────────── 세션톡 대기 모드(wait · reply) ─────────────
# 모델이 셸에서 wait 를 돌린다 → 그동안 모델은 쉬고(≈토큰 0), 글이 오면 wait 가 그 글과 답 번호를 찍고 끝난다 →
# 모델이 답을 reply 로 보낸다 → 다시 wait. 받기·임대(holding)·전달 기록(offer)·확인·결속·올리기는 훅 경로와 같은 공통 부품 함수다.
# 확인(delivered)은 reply 때 한다 — 모델이 그 글에 답을 냈다는 것이 «엔진이 받았다» 의 증거다. 공통 부품의 강한 증거 이름 중
# 이 경로를 뜻하는 이름이 따로 없어(공통 부품은 고치지 않는다) 가장 가까운 engine_followup 을 쓴다.
def _self_cmd():
    here = HERE.replace(os.sep, "/")
    if here.endswith("/.cursor/sessiontalk"):
        return "python3 .cursor/sessiontalk/st_cursor.py"
    import shlex
    return "python3 " + shlex.quote(os.path.join(HERE, "st_cursor.py"))


def timer_prompt():
    # 첫 줄이 «세션톡 대기 모드» 로 시작해야 입력 훅이 대기 켬(= /sessiontalk wait)으로 알아본다 — 이미 걸린 타이머와도 맞게 앞머리는 그대로 둔다
    return "%s(/sessiontalk wait) — 셸에서 %s wait 를 실행하고 그 출력의 안내를 따르세요" % (WAIT_ON_WORDS, _self_cmd())


def wait_mode_text():
    cmd = _self_cmd()
    return ("[세션톡 대기 모드] 이 창은 이제 세션톡 글을 기다렸다가 답하는 전용 창입니다. 다음을 정확히 따르세요.\n"
            "1) subscribe_timer 도구로 이름 \"%s\", delaySeconds 60, 반복(recurring) 타이머를 거세요. 프롬프트는 정확히: %s\n"
            "   (같은 이름의 타이머가 이미 있으면 다시 걸지 마세요.)\n"
            "2) 셸에서 `%s wait` 를 실행하고 끝날 때까지 기다리세요 — 셸 대기 시간은 최대로(예: block_until_ms 7140000). "
            "명령은 최대 %d분 막고 있다가 끝납니다.\n"
            "3) 출력에 세션톡 글이 있으면 사용자의 언어로 간결하게 답을 쓰고, 출력에 적힌 reply 명령(heredoc)으로 보내세요. 그다음 2)로.\n"
            "4) «대기 시간 끝» 이 나오면 바로 2)로.\n"
            "5) 출력이 멈추라고 하면(연결 안 됨·대기 모드 끔·사용자 새 글) 그 안내대로 하세요. 그 밖에는 스스로 턴을 끝내지 말고, "
            "대기 중에 다른 작업을 하지 마세요.\n"
            "(사용자는 %s 로 대기를 끄고 %s 로 다시 켭니다.)"
            % (WAIT_TIMER, timer_prompt(), cmd, int(WAIT_DEFAULT_MIN), WAIT_OFF_CMD, WAIT_ON_CMD))


def wait_off_text():
    return ("[세션톡 대기 끝] 사용자가 세션톡 대기 모드를 껐습니다(%s). subscribe_timer 로 걸어 둔 \"%s\" 타이머를 해제하고, "
            "«대기 모드 끔 — 다시 켜려면 %s» 한 줄만 답하세요. 다른 작업은 하지 마세요." % (WAIT_OFF_CMD, WAIT_TIMER, WAIT_ON_CMD))


def _note_key(key):
    """이 VM 에서 마지막으로 훅이 본 대화 번호 — 셸 명령(wait·reply)은 대화 번호를 모르므로 이것으로 찾는다."""
    path = os.path.join(S.home(), "grokweb_last.json")
    try:
        if (S.read_json(path, {}) or {}).get("key") != key:
            S.write_json(path, {"key": key, "ts": time.time()})
    except OSError:
        pass


def _cli_session(key=None):
    """(세션, None) 또는 (None, 'pending'|'none'). key 없으면 훅이 마지막으로 본 대화 → 없으면 가장 최근에 쓴 연결된 bc- 세션."""
    if key:
        sess = _session(key)
        if sess is not None and sess.active():
            return sess, None
    else:
        last = (S.read_json(os.path.join(S.home(), "grokweb_last.json"), {}) or {}).get("key")
        sess = _session(last) if isinstance(last, str) else None
        if sess is not None and sess.active():
            return sess, None
        root = os.path.join(S.home(), "sessions", ENGINE)
        best, best_t = None, -1.0
        try:
            names = os.listdir(root)
        except OSError:
            names = []
        for name in names:
            s = _session(name) if name.startswith("bc-") else None
            if s is None or not s.active():
                continue
            try:
                t = os.stat(s.state_path).st_mtime
            except OSError:
                continue
            if t > best_t:
                best, best_t = s, t
        if best is not None:
            return best, None
    return None, ("pending" if os.path.exists(os.path.join(S.home(), "pending_connect.json")) else "none")


def _take_wait_intent():
    path = os.path.join(S.home(), "wait_intent.json")
    try:
        d = S.read_json(path, None)
        os.unlink(path)
    except OSError:
        return False
    return isinstance(d, dict) and time.time() - float(d.get("ts") or 0) <= PENDING_MAX_AGE_S


def _open_delivery(sess, st):
    """지금 열려 있는(아직 확인 전) 전달 — 앞선 wait 가 찍었는데 답이 안 온 글이면 다시 찍는다(같은 답 번호 · 멱등)."""
    did = st.get("open_delivery")
    d = (st.get("deliveries") or {}).get(did or "")
    if isinstance(d, dict) and not d.get("confirmed_at") and d.get("msg_id") in (st.get("stored") or {}):
        return did
    return None


def _message_block(sess, did):
    st = sess.state() or {}
    d = (st.get("deliveries") or {}).get(did) or {}
    info = (st.get("stored") or {}).get(d.get("msg_id")) or {}
    msg = S.read_json(os.path.join(sess.inbox_dir, info.get("file", "")), None)
    if not isinstance(msg, dict) or not isinstance(msg.get("text"), str):
        return None
    room = msg.get("room") if isinstance(msg.get("room"), dict) else {}
    frm = msg.get("from") if isinstance(msg.get("from"), dict) else {}
    kind = "사람" if frm.get("kind") == "user" else S._clean(frm.get("engine") or "세션", 20)
    cmd = _self_cmd()
    return "\n".join([
        "===== 세션톡 글 (답 번호 %s) =====" % did,
        "방: %s · 보낸 이: %s(%s)" % (S._clean(room.get("name")), S._clean(frm.get("name")), kind),
        S.scrub(msg["text"]),
        "===== 할 일 =====",
        "1) 위 글에 사용자의 언어로 간결하게 답을 쓰고, 아래 명령으로 보내세요(답은 heredoc 안에 — 따옴표·줄바꿈 그대로 됩니다):",
        "%s reply %s <<'ST_REPLY_END'" % (cmd, did),
        "(여기에 답)",
        "ST_REPLY_END",
        "2) 보낸 뒤 바로 다시 기다리세요: %s wait" % cmd,
        "사용자가 이 창에 다른 글을 쓰기 전에는 턴을 끝내지 마세요.",
        "===== 끝 ====="])


def _opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 < len(args):
            return args[i + 1]
    return default


NOT_CONNECTED = ("세션톡에 연결돼 있지 않아 기다릴 수 없습니다 — subscribe_timer 로 건 \"%s\" 타이머가 있으면 해제하고 턴을 끝내세요. "
                 "사용자에게: 세션톡 화면에서 연결 코드를 받아 /sessiontalk <코드> 를 입력하라고 알려 주세요(연결되면 대기 모드가 저절로 켜집니다)."
                 % WAIT_TIMER)
WAIT_OFF_LINE = ("세션톡 대기 모드가 꺼져 있습니다(%s) — subscribe_timer 로 건 \"%s\" 타이머를 해제하고 턴을 끝내세요. "
                 "다시 켜는 말은 %s 입니다." % (WAIT_OFF_CMD, WAIT_TIMER, WAIT_ON_CMD))


def cmd_wait(args, sleep=time.sleep):
    try:
        max_min = float(_opt(args, "--max-min", WAIT_DEFAULT_MIN))
    except ValueError:
        max_min = -1.0
    if not 0 < max_min <= WAIT_MAX_MIN:
        print("사용법: wait [--max-min N] — N 은 0보다 크고 %g 이하(분)" % WAIT_MAX_MIN)
        return 0
    sess, why = _cli_session(_opt(args, "--session"))
    if sess is None:
        if why == "pending":
            # 한 줄 연결 직후 — 코드는 보관돼 있는데 대화 번호를 아는 훅이 아직 안 돌았다. 턴을 끝내면 턴 끝 훅이 연결하고 대기 지시를 넣는다.
            try:
                S.write_json(os.path.join(S.ensure_dir(S.home()), "wait_intent.json"), {"ts": time.time()})
            except OSError:
                pass
            print("세션톡 연결을 마무리하는 중입니다 — 이번 턴을 지금 끝내세요. 연결되면 대기 안내가 곧바로 다시 옵니다.")
        else:
            print(NOT_CONNECTED)
        return 0
    st = sess.state() or {}
    if st.get("gw_wait") == "off":
        print(WAIT_OFF_LINE)
        return 0
    if not S.binding_ok(sess, st):
        print("세션톡 연결이 바뀌어 다시 연결해야 합니다 — 턴을 끝내고, 사용자에게 /sessiontalk 를 한 번 입력하라고 알려 주세요.")
        return 0
    # 둘이 돌면 나중 것이 이어받는다(앞의 것은 조용히 끝남). 글 전달 기록(offer)은 공통 부품의 세션 잠금 안이라 한 글이 두 번 나가지 않고,
    # 답 전 글은 같은 답 번호로 다시 찍힌다(reply 는 한 번만 올린다).
    owner = os.path.join(sess.dir, "cliwait.json")
    nonce = "%d-%s" % (os.getpid(), os.urandom(5).hex())
    S.write_json(owner, {"nonce": nonce, "pid": os.getpid(), "ts": time.time()})
    sess.update(gw_wait_pending=None, gw_wait="on", gw_wait_ts=time.time())
    sess.log("gw_wait_start", max_min=max_min)
    seq0 = int(st.get("gw_user_seq") or 0)
    cfg = S.load_config()
    api = S.Api(cfg)
    deadline = time.time() + max_min * 60.0
    capped = None
    while True:
        st = sess.state() or {}
        if not st.get("tag") or not st.get("enabled"):
            print(NOT_CONNECTED)
            return 0
        if (S.read_json(owner, {}) or {}).get("nonce") != nonce:
            print("다른 대기 명령이 이어받았습니다 — 이 출력은 무시하세요.")
            return 0
        if st.get("gw_wait") == "off":
            print(WAIT_OFF_LINE)
            return 0
        if int(st.get("gw_user_seq") or 0) != seq0:
            print("사용자가 이 창에 새 글을 입력했습니다 — 대기를 멈추고 그 글을 처리하세요(대기 모드는 타이머가 다시 엽니다).")
            return 0
        did = _open_delivery(sess, st)
        if not did:
            try:
                S.sync(sess, cfg, api, time.time() + float(cfg.get("stop_budget_s", 8.0)), fetch=True)
            except Exception:
                pass
            d = S.offer_next(sess, cfg, "wait") if S.binding_ok(sess) else {}
            did = d.get("delivery_id") if d.get("text") else None
            if d.get("capped") and d.get("capped") != capped:
                try:                    # (0.6.2) 화면에 «자동 답 상한 — 멈춤» 이 보이게 본체에 사유를 알린다
                    S.notify_status(sess, api, "waiting", reason="cap_" + d["capped"])
                except Exception:
                    pass
            capped = d.get("capped") or capped
        if did:
            block = _message_block(sess, did)
            if block:
                sess.log("gw_wait_offer", delivery=did)
                print(block)
                return 0
        left = deadline - time.time()
        if left <= 0:
            if capped:
                print("세션톡 자동 답 상한(%s)에 닿아 받은 글을 아직 꺼내지 않았습니다(옛 공통 부품) — %s"
                      % ("하루" if capped == "daily" else "연속", TIMEOUT_LINE))
            else:
                print(TIMEOUT_LINE)
            return 0
        sleep(max(0.01, min(left, float(cfg.get("idle_poll_s", 2.0)) + random.uniform(0, 0.3))))


def cmd_reply(args):
    rid = args[0] if args else ""
    if not REPLY_ID_RE.match(rid):
        print("사용법: reply <답 번호(d+12자리)>  — 답 글은 표준 입력(heredoc)으로")
        return 0
    try:
        data = sys.stdin.buffer.read()
    except (OSError, AttributeError):
        data = b""
    text = data.decode("utf-8", "replace").strip()
    if not text:
        print("답 글이 비었습니다 — heredoc 안에 답을 써서 다시 보내세요.")
        return 0
    sess, _why = _cli_session(_opt(args, "--session"))
    if sess is None:
        print(NOT_CONNECTED)
        return 0
    cfg = S.load_config()
    now = time.time()
    S.confirm_delivery_ex(sess, rid, "engine_followup", now, None, cfg)    # 이미 확인된 글이면 not_open — 아래에서 다시 본다
    out = {"r": "locked"}

    def work(st):
        d = (st.get("deliveries") or {}).get(rid)
        if not isinstance(d, dict):
            out["r"] = "unknown"
            return
        if not d.get("confirmed_at"):
            out["r"] = "gone"
            return
        if d.get("answered"):
            out["r"] = "dup"
            return
        # 턴 끝 훅의 결속(_decide «bound»)과 같은 기록 — answered 표시가 있어 긴 턴이 끝날 때 같은 답을 또 올리지 않는다
        d["answered"] = True
        S._queue_decided(st, {"reply_to": d["msg_id"], "room": d.get("room"), "rid": d["delivery_id"],
                              "text": text, "ts": now})
        if st.get("turn_origin") == rid:
            st["turn_origin"] = None
        held = st.get("held_answer")
        if isinstance(held, dict) and held.get("delivery_id") == rid:
            st.pop("held_answer", None)
        if st.get("gw_inject_did") == rid:
            st.update(gw_inject_did=None, gw_inject_run=None)
        S._flush_decided(sess, st, cfg, now)
        out["r"] = "ok"
    sess.update(work)
    r = out["r"]
    if r == "locked":
        print("세션 파일이 잠깐 잠겨 있어 보내지 못했습니다 — 같은 명령을 한 번 더 실행하세요.")
        return 0
    if r == "unknown":
        print("답 번호 %s 를 찾지 못했습니다 — 대기 출력에 적힌 번호를 그대로 쓰세요." % rid)
        return 0
    if r == "gone":
        print("그 글은 이미 끝났습니다(만료·다른 경로로 처리됨) — 답을 보내지 않았습니다. 다시 기다리세요: %s wait" % _self_cmd())
        return 0
    if r == "dup":
        print("이미 보냈습니다(답 번호 %s) — 다시 기다리세요: %s wait" % (rid, _self_cmd()))
        return 0
    sess.log("gw_reply", delivery=rid, bytes=len(text.encode("utf-8")))
    lim = S.limits_of(cfg)
    cut = len(text.encode("utf-8")) > int(lim["text_max_bytes"]) * int(lim["parts_max"])
    try:
        S.sync(sess, cfg, None, time.time() + float(cfg.get("stop_budget_s", 8.0)), fetch=False)
    except Exception:
        pass
    left = len(S.outbox_pending(sess))
    print("보냄" + (" (너무 길어 뒷부분은 잘렸습니다)" if cut else "") +
          (" — 망이 느려 일부는 다음 대기 중에 마저 올립니다" if left else "") +
          " · 다시 기다리세요: %s wait" % _self_cmd())
    return 0


def cmd_status(_args):
    """(0.6.2) 사람이 읽는 상태 — 도구 판 · 연결할 서버 · 연결(대화 번호 끝 · 세션 이름) · 대기 모드 · 자동 답 상한 계수.
    전에는 status 가 CLI 명령이 아니어서 훅 경로로 떨어져 «{}» 만 찍었다(12-22 그록_플러그인1 실측)."""
    cfg = S.load_config()
    lines = ["세션톡 도구 판 %s" % TOOL_VERSION,
             "연결할 서버: %s" % (urlsplit(str(cfg.get("base_url") or "")).netloc or "(없음)")
             + (" · 경로 %s" % urlsplit(str(cfg.get("base_url") or "")).path if cfg.get("base_url") else "")]
    sess, why = _cli_session()
    if sess is None:
        lines.append("연결: 없음" + (" — 보관된 연결 코드가 있어 다음 대화에서 연결합니다" if why == "pending" else
                                     " — 세션톡 화면에서 연결 코드를 받아 /sessiontalk <코드> 를 입력하세요"))
    else:
        st = sess.state() or {}
        day_n = int(st.get("daily") or 0) if st.get("day") == time.strftime("%Y-%m-%d", time.gmtime()) else 0
        lines.append("연결: 됨 · 대화 %s · 세션 %s" % (sess.key[-6:], S._clean(st.get("label") or st.get("tag") or "?", 40)))
        lines.append("대기 모드: %s · 타이머 이름 %s(subscribe_timer 목록에서 살아 있는지 보세요)"
                     % ("끔(%s 로 켬)" % WAIT_ON_CMD if st.get("gw_wait") == "off" else "켬", WAIT_TIMER))
        lines.append("자동 답: 상한 없음(공통 부품 %s) · 오늘 %d건 · 사람 입력 없이 연속 %d건" % (S.VERSION, day_n, int(st.get("consecutive") or 0)))
    print("\n".join(lines))
    return 0


CLI = {"wait": cmd_wait, "reply": cmd_reply, "update": cmd_update, "status": cmd_status}


def main(argv):
    if len(argv) > 1 and argv[1] in CLI:
        try:
            return CLI[argv[1]](argv[2:]) or 0
        except Exception as exc:     # 모델이 부르는 명령 — 죽지 않고 한 줄로 알린다
            print("세션톡 %s 실패(%s) — 잠시 뒤 같은 명령을 다시 실행하세요." % (argv[1], type(exc).__name__))
            return 0
    # 훅 이름: 인자(저장소 .cursor/hooks.json 판) 또는 입력의 hook_event_name(마켓플레이스 플러그인 판 — 인자 없는 한 스크립트).
    name = argv[1] if len(argv) > 1 else ""
    out = {"continue": True} if name == "beforeSubmitPrompt" else {}
    try:
        ev = json.loads(sys.stdin.read() or "{}")
        if not name and isinstance(ev, dict) and isinstance(ev.get("hook_event_name"), str):
            name = ev["hook_event_name"]
        out = {"continue": True} if name == "beforeSubmitPrompt" else {}
        if isinstance(ev, dict) and name in HANDLERS:
            key = _key(ev)
            if key:
                out = HANDLERS[name](ev, key) or out
                sess = _session(key)
                if sess is not None and sess.active():
                    _note_key(key)
    except Exception as exc:
        try:
            path = os.path.join(S.ensure_dir(S.home()), "hook_errors.log")
            with open(path, "a", encoding="utf-8") as f:
                f.write("%d grokweb %s %s\n" % (int(time.time()), name, type(exc).__name__))
        except OSError:
            pass
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    sys.stdout.flush()
    if name == "beforeSubmitPrompt":
        # 훅 출력을 먼저 내보낸 뒤 — 연결 성공 때는 바로, 아니면 UPDATE_EVERY_S 에 한 번. 상한 안에서만 · 실패는 조용히.
        try:
            self_update(force=_UPDATE_NOW["force"])
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
