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
"""
import json
import os
import re
import sys
import time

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

# ── PR 구독판(회장님 지시 2026-12-14 · 기존 grokweb 와 같은 층의 별도 판) ──
# 〔실측 2026-12-13 · 회장님 계정〕 grok.com/build 세션이 subscribe_github_pr 로 PR 을 구독해 두면 그 PR 에 댓글이 달리는 순간
#   입력 없이 세션이 깨어난다(대기 토큰 0). → 연결되면 깨우기 중계에 «이 세션의 PR» 을 받아 구독 지시를 넣고, 세션톡 본체가
#   새 글을 알리면 중계가 그 PR 에 댓글을 달아 세션을 깨운다. 깨어난 턴이 끝날 때 평소처럼 글을 넣고 답을 올린다.
WAKE_TIMEOUT_S = 20.0        # 중계 호출 상한 — 중계는 GitHub API 를 4~5번 부른다(브랜치·파일·PR) · 훅이 너무 오래 막히지 않게


def _wake_url():
    """깨우기 중계 주소 — ~/.sessiontalk/config.json 에 wake_url 키가 있으면 그 값(빈 값 = 끔), 없으면 꾸러미 defaults.json 의 값.
    〔실측 2026-12-14〕 공통 부품 load_config 는 defaults.json 에서 base_url 만 옮겨 wake_url 이 버려졌다 → 설치본이 늘 no_wake(PR 요청 0건)."""
    cfg = S.load_config()
    if "wake_url" in cfg:
        return str(cfg.get("wake_url") or "").rstrip("/")
    return str(S._bundled_defaults().get("wake_url") or "").rstrip("/")


def _wake_call(op, tag):
    """깨우기 중계 호출(pr|close). 세션 토큰을 보내 «진짜 그 세션» 임을 본체로 확인받는다(중계는 토큰을 저장하지 않는다)."""
    import urllib.request
    import urllib.error
    url = _wake_url()
    a = S._auth_raw() or {}
    tok = a.get("token")
    loop = url.startswith(("http://127.0.0.1", "http://localhost"))     # 시험용 가짜 중계만 http 허용(토큰이 평문으로 밖에 나가지 않게)
    if not url or not tok or not (url.startswith("https://") or loop):
        return {"ok": False, "code": "no_wake"}
    req = urllib.request.Request(url + "/" + op, data=json.dumps({"tag": tag, "token": tok}).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=WAKE_TIMEOUT_S) as r:
            return json.loads(r.read(65536).decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read(65536).decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return {"ok": False, "code": "http_%d" % e.code}
    except (urllib.error.URLError, OSError, ValueError):
        return {"ok": False, "code": "network"}


WAKE_DECLARE_RETRY_S = 60.0  # 본체에 wake 신고가 실패하면 다시 시도하는 간격(턴 끝마다 부르지 않게)


def _declare_wake(sess, st, ev, key):
    """본체에 «이 세션은 이 PR 로 깨운다» 를 신고한다 — POST /sessions(5-2 재등록 · 같은 tag)의 capabilities.wake.
    본체 규격(pmhub store._wake_field): {"type":"github_pr","pr":"https://github.com/<owner>/<repo>/pull/<n>"} · 허용 저장소만.
    한 번 성공하면 (tag, PR) 이 바뀔 때만 다시 보낸다. 실패해도 세션은 막지 않는다(기존 방식 그대로 대화 끝에 받는다)."""
    pr, tag = st.get("gw_pr_sub"), st.get("tag")
    if not (isinstance(pr, str) and pr.startswith("https://github.com/") and tag):
        return False
    mark = "%s %s" % (tag, pr)
    if st.get("gw_wake_sent") == mark:
        return True
    now = time.time()
    if st.get("gw_wake_try") == mark and now - float(st.get("gw_wake_try_ts") or 0) < WAKE_DECLARE_RETRY_S:
        return False
    sess.update(gw_wake_try=mark, gw_wake_try_ts=now)
    roots = ev.get("workspace_roots")
    cwd = roots[0] if isinstance(roots, list) and roots and isinstance(roots[0], str) else None
    cwd_name = os.path.basename(os.path.normpath(cwd)) if cwd else ""
    import socket
    try:
        r = S.Api(S.load_config()).register(ENGINE, key, st.get("label") or S._label(cwd, key), socket.gethostname(), cwd_name,
                                            {"idle_receive": False, "wake": {"type": "github_pr", "pr": pr}})
    except Exception:
        r = {"ok": False, "code": "exception"}
    s = r.get("session") if isinstance(r.get("session"), dict) else {}
    if r.get("ok") and s.get("tag") == tag:
        sess.update(gw_wake_sent=mark)
        sess.log("gw_wake_declared")
        return True
    sess.log("gw_wake_fail", code=str(r.get("code"))[:40])
    return False


def _subscribe_text(pr):
    return ("[세션톡 즉시 받기] 이 세션은 세션톡에 연결됐습니다. 세션톡 글을 바로 받으려면 subscribe_github_pr 도구로 %s 를 구독해 주세요"
            "(events: comments 는 all, ci 는 off, conflicts 는 false). 구독되면 «세션톡 대기 중» 한 줄만 말하고 턴을 끝내세요. "
            "나중에 이 PR 에 댓글 알림이 오면 «세션톡 확인» 한 단어만 답하고 끝내세요(세션톡 글은 그다음에 따로 들어옵니다)." % pr)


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


def on_prompt(ev, key):
    prompt = ev.get("prompt") if isinstance(ev.get("prompt"), str) else ""
    m = PROMPT_RE.match(prompt)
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
        return {"continue": True, "user_message": joined} if joined else {"continue": True}
    args = (m.group(1) or "").strip()
    words = args.split()
    try:
        if words and words[0].lower() == "keepalive":
            res = keepalive_command(key, words[1:])
        else:
            cwd = None
            roots = ev.get("workspace_roots")
            if isinstance(roots, list) and roots and isinstance(roots[0], str):
                cwd = roots[0]
            if words and words[0].lower() == "leave":
                # 연결 해제 전에 깨우기 PR 을 닫는다(토큰이 아직 있을 때 · 실패해도 해제는 진행)
                sess0 = _session(key)
                st0 = (sess0.state() or {}) if sess0 is not None else {}
                if st0.get("tag") and st0.get("gw_pr_sub"):
                    _wake_call("close", st0["tag"])
            res = S.run_command(ENGINE, key, args, cwd, capabilities={"idle_receive": False})
        line = S.scrub(res.get("line") or "") or "세션톡: 처리했습니다"
    except Exception:
        res, line = {}, "세션톡 처리에 실패했습니다."
    line = S._CODE_PAT.sub("[가림]", line)
    if res.get("pass"):
        # 깨어 있기 켬/끔은 모델이 타이머 도구를 써야 하므로 입력을 막지 않는다(코드 없는 명령이라 모델로 가도 안전).
        S.user_prompt(ENGINE, key, prompt)
        return {"continue": True, "user_message": line}
    return {"continue": False, "user_message": line}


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
    return d["code"]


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
        res = S.run_command(ENGINE, key, code, cwd, capabilities={"idle_receive": False})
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
    res = S.turn_end(ENGINE, key, answer, confirm=confirm, via="stop",
                     may_offer=done and loops < INJECT_CAP, turn_id=_tid(gen))
    if res.get("inject"):
        sess.update(gw_inject_run=gen, gw_inject_did=res.get("delivery_id"))
        return {"followup_message": res["inject"]}
    st2 = sess.state() or {}
    if done and loops < INJECT_CAP and not st2.get("gw_pr_sub") and st2.get("tag") and \
            time.time() - float(st2.get("gw_pr_try_ts") or 0) > 300:
        # 연결 뒤 처음 쉬는 턴 끝 — 깨우기 PR 을 받아 구독 지시를 넣는다(실패하면 5분 뒤 다시 · 기존 방식대로 대화 끝에는 계속 받는다)
        sess.update(gw_pr_try_ts=time.time())
        w = _wake_call("pr", st2["tag"])
        if w.get("ok") and isinstance(w.get("pr"), str) and w["pr"].startswith("https://github.com/"):
            sess.update(gw_pr_sub=w["pr"], gw_inject_run=None, gw_inject_did=None)
            sess.log("gw_pr", created=bool(w.get("created")))
            _declare_wake(sess, sess.state() or {}, ev, key)     # 본체에 이 PR 로 깨우라고 신고(capabilities.wake)
            return {"followup_message": _subscribe_text(w["pr"])}
        sess.log("gw_pr_fail", code=str(w.get("code"))[:40])
    elif st2.get("gw_pr_sub"):
        _declare_wake(sess, st2, ev, key)        # 신고가 실패했거나 (tag, PR) 이 바뀌었으면 다시(60초 간격)
    ka = _keepalive_text(sess.state() or {})
    if ka and done and loops < INJECT_CAP:
        sess.update(gw_ka_pending=None, gw_inject_run=None, gw_inject_did=None)
        return {"followup_message": ka}
    sess.update(gw_inject_run=None, gw_inject_did=None)
    return {}


HANDLERS = {"beforeSubmitPrompt": on_prompt, "afterAgentResponse": on_response, "stop": on_stop}


def main(argv):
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
    except Exception as exc:
        try:
            path = os.path.join(S.ensure_dir(S.home()), "hook_errors.log")
            with open(path, "a", encoding="utf-8") as f:
                f.write("%d grokweb %s %s\n" % (int(time.time()), name, type(exc).__name__))
        except OSError:
            pass
    sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
