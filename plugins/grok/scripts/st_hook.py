#!/usr/bin/env python3
"""Grok 세션톡 플러그인 — 훅 진입점(얇은 어댑터).

상태 기록·잠금·재시도·결속은 같은 폴더의 stplugin.py(공통 부품 0.5.0 사본)가 한다.
이 파일이 맡는 것은 Grok 세션 식별, 훅 입출력, 수신 확인 수단뿐이다.

수신 확인은 입력 칸 하나의 글 전체가 넣은 글과 같을 때만 한다.
Grok 1.0.106 headless 실측 접두어는 "Stop hook feedback:\n- " 이다. 빈 문자열도 남긴다.
Stop 의 block 출력, stopHookActive, 모델 답 안의 표지는 증거가 아니다.
쉬는 창 대기는 없다. idle_receive 는 false. 한 턴 주입은 7회에서 멈춘다.
origin 은 공통 부품이 확인까지 유지한다.
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stplugin as S  # noqa: E402

ENGINE = "grok"
INJECT_CAP = 7
SENTINEL = "SESSIONTALK_HOOK_ONLY"
SKILL_MARK = "세션톡 연결 명령"
PROMPT_KEYS = ("prompt", "user_prompt", "userPrompt")
SKIP_REASONS = {"channel_closed", "shutdown"}
CLIP_MARK = "… [+"
# 〔실측 2026-12-12 · Grok 1.0.106 · headless〕 Stop block 의 reason 은 입력 칸에
# "Stop hook feedback:\n- " + 넣은 글 로 남는다. Claude 의 "Stop hook feedback:\n"(불릿 없음)과 다르다.
STOP_FEEDBACK_PREFIX = "Stop hook feedback:\n- "
PREFIXES = ("", STOP_FEEDBACK_PREFIX)


def event_name(event):
    raw = str(event.get("hookEventName") or event.get("hook_event_name") or "")
    compact = raw.replace("-", "").replace("_", "").lower()
    return {
        "userpromptsubmit": "prompt",
        "sessionstart": "start",
        "sessionend": "end",
        "stop": "stop",
        "stopcancelled": "cancel",
    }.get(compact, "")


def session_key(event):
    for key in ("sessionId", "session_id"):
        value = event.get(key)
        if isinstance(value, str) and S.KEY_RE.match(value):
            return value
    env = os.environ.get("GROK_SESSION_ID") or ""
    if S.KEY_RE.match(env):
        return env
    return None


def prompt_text(event):
    for key in PROMPT_KEYS:
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def command_args(text):
    """Return the argument string for /sessiontalk, or None when this is not our command."""
    if text is None:
        return None
    stripped = text.strip()
    direct = re.fullmatch(r"/sessiontalk(?:[ \t]+([^\r\n]*))?", stripped)
    if direct:
        return (direct.group(1) or "").strip()
    if stripped.startswith("/sessiontalk"):
        return stripped[len("/sessiontalk"):].strip()
    if SENTINEL in stripped and SKILL_MARK in stripped:
        found = re.search(r"\*\*ARGUMENTS:\*\*\s*(.+)", stripped)
        return (found.group(1).strip() if found else "")
    return None


def transcript_path(event):
    for key in ("transcript_path", "transcriptPath"):
        value = event.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def stop_reason(event):
    value = event.get("reason")
    if not isinstance(value, str):
        value = event.get("stopReason")
    return value if isinstance(value, str) else ""


def stop_active(event):
    return bool(event.get("stopHookActive") or event.get("stop_hook_active"))


def last_text(event):
    for key in ("lastAssistantMessage", "last_assistant_message"):
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            if CLIP_MARK in value:
                return None
            return value
    return None


# 〔실측 2026-12-12 · Grok 1.0.106 · 대화형〕 훅 입력의 transcript_path 는 세션 폴더의 updates.jsonl(화면 갱신 기록)이고,
# Stop block 으로 넣은 글의 «입력 칸» 기록({"type":"user","content":[{"type":"text","text":"Stop hook feedback:\n- …"}],
# "synthetic_reason":"stop_hook_feedback"})은 같은 폴더의 chat_history.jsonl 에만 있다. updates.jsonl 만 보던 종전 판은
# 수신 확인이 영원히 실패해 답이 본체로 안 올라갔다(holding). → chat_history.jsonl 을 먼저 보고, 없으면 받은 경로를 본다.
HISTORY_NAME = "chat_history.jsonl"


def history_paths(event):
    path = transcript_path(event)
    if not path:
        return []
    out = []
    sib = os.path.join(os.path.dirname(path), HISTORY_NAME)
    if os.path.basename(path) != HISTORY_NAME and os.path.isfile(sib):
        out.append(sib)
    out.append(path)
    return out


def evidence(session, event):
    """One input cell equal to the injected text. Continuation flags are not receipt."""
    paths = history_paths(event)
    if not paths:
        return []
    pairs = []
    for delivery in S.open_deliveries(session):
        text = delivery.get("text") or ""
        if text and any(S.transcript_confirms(p, text, prefixes=PREFIXES) for p in paths):
            pairs.append((delivery["delivery_id"], "transcript"))
    return pairs


def capabilities():
    return {"idle_receive": False, "env": "cli"}      # (0.2.4) 실행 환경 신고 — Grok CLI(터미널)


def on_prompt(event, key):
    text = prompt_text(event)
    args = command_args(text)
    if args is None:
        if text is not None:
            S.user_prompt(ENGINE, key, text, prefixes=PREFIXES)
        return {}
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) else None
    was_active = S.Session(ENGINE, key).active()
    result = {}
    try:
        result = S.run_command(ENGINE, key, args, cwd, capabilities=capabilities())
        line = S.scrub(result.get("line") or "") or "세션톡 연결에 실패했습니다."
    except Exception:
        line = "세션톡 연결에 실패했습니다."
    S.user_prompt(ENGINE, key, text, prefixes=PREFIXES)
    words = args.split()
    if (result.get("ok") and not was_active and S.Session(ENGINE, key).active() and words and words[0].startswith("stc_")):
        # (0.2.7) 연결 = 곧바로 상주 — 막지 않고 모델로 보낸다(명령 파일이 «도구 없이 ‹확인› 한 단어» 를 시킨다 · 코드는 이미 쓰인 1회용).
        #   그 턴이 끝나는 Stop 훅이 «감시 스크립트에 모니터를 붙여라» 를 넣는다(watch_order).
        S.Session(ENGINE, key).update(gw_watch_tries=0, gw_connect_line=line)
        return {}
    if result.get("ok") and [w.lower() for w in words] == ["on"] and S.Session(ENGINE, key).active():
        # (0.2.8 · PM 실측 12-24) «/sessiontalk on» 도 연결처럼 모델로 보낸다. 막으면 턴이 생기지 않아 Stop 이 돌지 않고 → 감시(모니터)를
        #   다시 붙이라는 지시가 없어 → 끈 동안 온 글도, 그 뒤 글도 사용자가 다른 글을 칠 때까지 받지 못했다(off 는 감시를 끝낸다).
        S.Session(ENGINE, key).update(gw_watch_tries=0, gw_connect_line=line)
        return {}
    return {"decision": "block", "reason": line}


def on_stop(event, key):
    reason = stop_reason(event)
    if reason in SKIP_REASONS:
        S.turn_end(ENGINE, key, None, confirm=(), may_offer=False, fetch=False)
        return {}
    session = S.Session(ENGINE, key)
    if not session.active():
        return {}
    path = transcript_path(event)
    if path and (session.state() or {}).get("transcript_path") != path:
        session.update(transcript_path=path)
    genuine = reason in ("", "end_turn")
    active = stop_active(event)
    streak = int((session.state() or {}).get("block_streak") or 0) if active else 0
    result = S.turn_end(
        ENGINE, key, last_text(event) if genuine else None,
        confirm=evidence(session, event), via="stop",
        may_offer=genuine and streak < INJECT_CAP,
    )
    if result.get("inject"):
        session.update(block_streak=streak + 1)
        return {"decision": "block", "reason": result["inject"]}
    if not active:
        session.update(block_streak=0)
    order = watch_order(session, key)
    if order:
        return {"decision": "block", "reason": order}
    if result.get("notice"):
        return {"systemMessage": result["notice"]}
    return {}


# ── 쉬는 창 수신(0.2.7 · PM 실측 12-23: Grok 1.0.116 은 모니터의 출력 한 줄이 쉬는 창에 사용자 입력 없이 새 턴을 연다) ──
# Stop 계속하기는 한 턴에 8회까지라(«Stop hooks kept the agent working 8 times this turn: limit reached») Stop 안에서 기다리는 방식으론
# 약 80분이 한계다. 대신: 연결 뒤 Stop 훅이 에이전트에게 감시 스크립트(watch)에 모니터를 붙이게 한다 → 감시 스크립트는 끝나지 않고
# 본체를 긴 대기로 조회하다가 새 글이 오면 한 줄만 출력한다 → 그 알림이 쉬는 창에 턴을 열고 → 그 턴의 Stop 훅이 평소처럼 글을 넣는다.
# 감시 스크립트는 글을 직접 넣지 않는다(넣는 것은 늘 Stop 훅 — 수신 확인·답 결속 규칙 그대로). 한 세션에 하나만 돈다.
WATCH_FILE = "grok_watch.json"
WATCH_STALE_S = 90.0                 # 감시 스크립트가 이보다 오래 «살아 있음» 을 적지 않으면 없는 것으로 본다(한 바퀴 = 긴 대기 ≤ 25초 + 여유)
WATCH_TRIES_MAX = 3                  # 감시가 없을 때 «모니터를 붙여라» 를 연달아 넣는 상한(모델이 따르지 않을 때 무한 반복 방지 · Claude 재무장과 같음)
WATCH_GRACE_S = 30.0                 # 지시 뒤 이 시간 안의 Stop 은 감시가 막 뜨는 중일 수 있다 —
WATCH_WAIT_S = 4.0                   #   그때는 «살아 있음» 이 적힐 때까지 이만큼 기다린 뒤 판정(PM 실측: «붙임» 이 두 번 찍힘 · Stop 제한 8초 안)
WATCH_LINE = "세션톡 글이 왔습니다 — «확인» 한 단어만 답하고 턴을 끝내세요(글은 플러그인이 턴 끝에 넣습니다)"
# (0.2.8 · PM 실측 12-24: 모델이 모니터를 붙이지 않고 «붙임» 만 답함 → 두 번째 지시 뒤 파일·프로세스를 뒤지다 2분 51초) 감시는 뜨자마자
#   이 줄을 한 번 찍는다 — 모델은 이 줄을 모니터 출력에서 본 뒤에만 «붙임» 이라 답한다. Stop 은 감시의 «살아 있음» 기록으로 판정하고,
#   없으면 «아직 안 붙음 — 기록이 없다» 고 정확히 알려 준다(찾아볼 것 없음).
WATCH_START = "세션톡 감시 시작됨 — 모니터가 붙었습니다. 이제 «붙임» 한 단어만 답하고 턴을 끝내세요"


def watch_cmd(key):
    import shlex
    return "%s %s watch %s" % (shlex.quote(sys.executable or "python3"), shlex.quote(os.path.join(HERE, "st_hook.py")), shlex.quote(key))


def watch_alive(session, now=None):
    now = time.time() if now is None else now
    rec = S.read_json(os.path.join(session.dir, WATCH_FILE), {}) or {}
    try:
        fresh = 0 <= now - float(rec.get("ts") or 0) <= WATCH_STALE_S
        pid = int(rec.get("pid") or 0)
    except (TypeError, ValueError):
        return False
    if not fresh or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def watch_order(session, key, sleep=time.sleep):
    """Stop 에서: 연결돼 있는데 감시 스크립트가 없으면 «모니터를 붙여라» 지시 글(연달아 WATCH_TRIES_MAX 번까지), 있으면 None."""
    st = session.state() or {}
    if not st.get("tag") or not st.get("enabled") or st.get("ended") or st.get("needs_relink"):
        return None
    if 0 <= time.time() - float(st.get("gw_watch_order_at") or 0) < WATCH_GRACE_S:
        until = time.time() + WATCH_WAIT_S        # 방금 지시했다 — 모델이 붙인 감시가 첫 «살아 있음» 을 적을 때까지 잠깐 기다린다
        while time.time() < until and not watch_alive(session):
            sleep(0.2)
    if watch_alive(session):
        if st.get("gw_watch_tries"):
            session.update(gw_watch_tries=0)
        return None
    tries = int(st.get("gw_watch_tries") or 0)
    if tries >= WATCH_TRIES_MAX:
        return None
    session.update(gw_watch_tries=tries + 1, gw_watch_order_at=time.time())
    head = st.get("gw_connect_line") or "세션톡에 연결돼 있습니다"
    session.update(gw_connect_line=None)
    start, wake = WATCH_START.split(" — ")[0], WATCH_LINE.split(" — ")[0]
    if tries:
        # 두 번째부터: 무엇이 없는지 정확히 — 모델이 «붙었는지» 를 찾아보지 않게
        return ("[세션톡 상주] 아직 안 붙음 — 플러그인이 방금 확인했습니다: 감시 명령의 «살아 있음» 기록이 없습니다(모니터 도구가 실제로 호출되지 않았거나 "
                "명령이 끝났습니다). 파일·프로세스를 찾아보지 마세요. 지금 모니터 도구를 호출해 아래 명령을 그대로 실행하세요:\n%s\n"
                "모니터 출력에 «%s» 줄이 보이면 «붙임» 한 단어만 답하고 턴을 끝내세요(%d/%d번째 알림)."
                % (watch_cmd(key), start, tries + 1, WATCH_TRIES_MAX))
    return ("[세션톡 상주] %s — 사용자가 연결한 것이 곧 상주 요청이니 다시 묻지 마세요. 지금 할 일 하나: 모니터 도구를 호출해 아래 명령을 실행하세요"
            "(이 명령은 끝나지 않고, 세션톡 글이 올 때마다 한 줄을 출력합니다 — 출력 한 줄이 이 창을 깨웁니다):\n%s\n"
            "모니터 출력에 «%s» 줄이 보인 뒤에만 «붙임» 한 단어만 답하고 턴을 끝내세요 — 도구를 호출하지 않고 «붙임» 이라 답하면 플러그인이 기록이 없음을 보고 다시 알립니다. "
            "나중에 «%s» 알림이 오면 «확인» 한 단어만 답하세요 — 글은 플러그인이 턴 끝에 넣습니다."
            % (head, watch_cmd(key), start, wake))


def cmd_watch(key, sleep=time.sleep, out=None, max_loops=None):
    """감시 스크립트(모니터가 붙는다) — 끝나지 않고, 본체에서 받은 새 글이 있으면 한 줄만 출력한다. 한 세션에 하나."""
    out = out or sys.stdout
    session = S.Session(ENGINE, key)
    if not session.active():
        out.write("세션톡: 이 세션은 연결돼 있지 않습니다 — 감시를 끝냅니다\n")
        out.flush()
        return 0
    cfg = S.load_config()
    lock = S.FileLock(os.path.join(session.dir, "grok-watch.lock"), stale_s=WATCH_STALE_S + 30)
    if not lock.acquire(0):
        return 0                                     # 다른 감시가 이미 돈다 — 조용히 끝(그 감시가 깨운다)
    S.write_json(os.path.join(session.dir, WATCH_FILE), {"pid": os.getpid(), "ts": time.time()})   # «살아 있음» 을 시작 줄보다 먼저
    out.write(WATCH_START + "\n")                    # (0.2.8) 시작 줄 — 모델이 «붙임» 이라 답하는 근거(감시 하나만 찍는다 · 자물쇠 뒤)
    out.flush()
    api = S.Api(cfg)
    gen0 = (session.state() or {}).get("waiter_gen")
    told = set()
    loops = 0
    try:
        while max_loops is None or loops < max_loops:
            loops += 1
            lock.heartbeat()
            S.write_json(os.path.join(session.dir, WATCH_FILE), {"pid": os.getpid(), "ts": time.time()})
            st = session.state() or {}
            if not st.get("tag") or not st.get("enabled") or st.get("ended") or st.get("waiter_gen") != gen0:
                return 0                             # 연결 해제·세션 끝·새 창 — 새 창의 Stop 이 새 감시를 붙이게 한다
            cfg = S.load_config()
            busy = S.turn_busy(st, cfg)
            pending = S._pending_ids(st)
            fresh = [m for m in pending if m not in told]
            if fresh and not busy:
                out.write(WATCH_LINE + "\n")
                out.flush()
                told.update(fresh)
            told.intersection_update(set(pending) | set((st.get("stored") or {}).keys()))
            if not S.ensure_bound(session):
                sleep(5.0)
                continue
            if S.outbox_pending(session):
                S.outbox_flush(session, api, cfg, time.time() + float(cfg.get("stop_budget_s", 8.0)))
            S.ack_flush(session, api)                # holding 갱신 · delivered 재시도
            if busy or not S.has_capacity(session):
                sleep(max(0.01, float(cfg.get("idle_poll_s", 2.0))))
                continue
            r = S.inbox_fetch(session, api, S.wait_of(cfg))
            if not r.get("ok"):
                sleep(min(30.0, max(1.0, float(cfg.get("retry_base_s", 1.0)) * 5)))
    finally:
        lock.release()
    return 0


def on_cancel(event, key):
    """A user interrupt is not the delivery's answer and must not inject."""
    S.user_prompt(ENGINE, key, None, prefixes=PREFIXES)
    S.turn_end(ENGINE, key, None, confirm=(), may_offer=False, fetch=False)
    return {}


# ── Claude Code 세션톡 플러그인과 함께 깔린 컴퓨터(0.2.6 · PM 실측 12-23) ──
# Grok 은 ~/.claude 의 Claude Code 플러그인도 읽는다(공식 문서 «fully compatible with Claude Code») → Claude 쪽 sessiontalk 스킬과 이 플러그인의
# 명령이 겹쳐 «/sessiontalk names more than one skill» 로 실행 전에 거절되고, Claude 훅 4개가 불러올 때 오류가 났다. Grok 설정
# ~/.grok/config.toml 의 [plugins] disabled(문서 «Discover but do not activate»)에 "sessiontalk" 를 넣으면 둘 다 사라진다(PM 실측 —
# ★기존 [plugins] 표 안에 넣어야 한다. 표를 하나 더 덧붙이면 오히려 이 플러그인이 꺼졌다). 그래서 세션 시작 때 한 번, Claude 세션톡이 깔린
# 경우에만, TOML 을 읽어 기존 [plugins] 표의 disabled 줄을 고치거나 더한다. 쓰기 전후를 파싱해 disabled 말고는 하나도 안 바뀌었는지 대조하고,
# 확신할 수 없는 모양(여러 줄 배열·표가 둘 등)이면 건드리지 않는다. 설정은 다음 Grok 시작부터 적용된다(이번 세션은 그대로).
CLAUDE_PLUGIN = "sessiontalk"
# 사용자 Grok 설정을 고치는 이 동작은 회장님 결정 대기(12-23) — 공통 설정 grok_fix_claude_conflict 로 끌 수 있다(기본 켬 · 결정이 «안 됨» 이면 기본값만 False 로).
FIX_CONFLICT_DEFAULT = True
_TABLE_RE = re.compile(r"^\s*\[")
_PLUGINS_RE = re.compile(r"^\s*\[plugins\]\s*(#.*)?$")
_DISABLED_RE = re.compile(r"^\s*disabled\s*=")


def _claude_has_sessiontalk(env, cwd=None):
    """Claude Code 쪽 세션톡 플러그인이 보이는가 — ~/.claude(또는 CLAUDE_CONFIG_DIR) 와, (0.2.10 · T1229-063253-875c 회장님 실사례)
    Grok 을 켠 폴더의 .claude(프로젝트 설정 — worknote2 폴더에서 Grok 을 켜자 그쪽 캐시의 0.6.16 훅이 읽혔다)도 본다."""
    bases = [env.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")]
    if cwd:
        bases.append(os.path.join(cwd, ".claude"))
    for base in bases:
        plugins = os.path.join(base, "plugins")
        try:
            with open(os.path.join(plugins, "installed_plugins.json"), encoding="utf-8") as f:
                if ('"%s@' % CLAUDE_PLUGIN) in f.read():
                    return True
        except (OSError, UnicodeError):
            pass
        if os.path.isdir(os.path.join(plugins, "cache", CLAUDE_PLUGIN)):
            return True
    return False


# (0.2.10) 설정에 Claude 쪽 끄기를 «방금 적었을 때» 사용자에게 — 첫 시작의 «Hooks loaded with N errors» 가 왜 보이고 어떻게 사라지는지 그 자리에서
CONFLICT_NOTICE = ("세션톡: Claude Code 세션톡 플러그인이 함께 읽혀 이번 시작에 «Hooks loaded with N errors» 가 보일 수 있습니다 — "
                   "Grok 설정([plugins] disabled)에 Claude 쪽 플러그인을 끄도록 적어 두었으니 Grok 을 한 번 더 다시 켜면 사라집니다(세션톡 기능에는 영향 없음).")


def conflict_notice(result):
    return CONFLICT_NOTICE if result == "added" else None


def grok_config_path(env):
    return os.path.join(env.get("GROK_HOME") or os.path.join(os.path.expanduser("~"), ".grok"), "config.toml")


def disable_claude_sessiontalk(env=None, cwd=None):
    """→ 'skip'(Claude 세션톡 없음·tomllib 없음) | 'already' | 'added' | 'unsafe'(모양을 확신할 수 없어 그대로 둠) | 'error'."""
    env = os.environ if env is None else env
    try:
        import tomllib
    except ImportError:
        return "skip"
    if not _claude_has_sessiontalk(env, cwd):
        return "skip"
    path = grok_config_path(env)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        text = ""
    except (OSError, UnicodeError):
        return "error"
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return "unsafe"
    plugins = doc.get("plugins", {})
    dis = plugins.get("disabled", []) if isinstance(plugins, dict) else None
    if not isinstance(dis, list):
        return "unsafe"
    if CLAUDE_PLUGIN in dis:
        return "already"
    new_list = dis + [CLAUDE_PLUGIN]
    line = "disabled = [" + ", ".join(json.dumps(x, ensure_ascii=False) for x in new_list) + "]\n"
    lines = text.splitlines(keepends=True)
    heads = [i for i, x in enumerate(lines) if _PLUGINS_RE.match(x)]
    if len(heads) > 1:
        return "unsafe"
    if heads:
        h = heads[0]
        end = next((j for j in range(h + 1, len(lines)) if _TABLE_RE.match(lines[j])), len(lines))
        found = [j for j in range(h + 1, end) if _DISABLED_RE.match(lines[j])]
        if found:
            try:
                one_line = tomllib.loads(lines[found[0]]).get("disabled") == dis
            except tomllib.TOMLDecodeError:
                one_line = False
            if not one_line:
                return "unsafe"                      # 여러 줄 배열 등 — 고치지 않는다
            lines[found[0]] = line
        else:
            lines.insert(h + 1, line)
        new = "".join(lines)
    else:
        new = text + ("" if not text or text.endswith("\n") else "\n") + ("\n" if text else "") + "[plugins]\n" + line
    try:
        got = tomllib.loads(new)
    except tomllib.TOMLDecodeError:
        return "unsafe"
    want = dict(doc)
    want["plugins"] = dict(plugins, disabled=new_list)
    if got != want:
        return "unsafe"                              # disabled 말고 다른 값이 바뀌면 쓰지 않는다
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if text:
            S.write_json(os.path.join(S.ensure_dir(S.home()), "grok_config_backup.json"), {"path": path, "text": text})
        tmp = path + ".sessiontalk.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(new)
        os.replace(tmp, path)
    except OSError:
        return "error"
    return "added"


def on_start(event, key):
    path = transcript_path(event) or None
    S.session_started(ENGINE, key, path)
    try:
        cwd = event.get("cwd") if isinstance(event.get("cwd"), str) else None
        r = (disable_claude_sessiontalk(cwd=cwd) if S.load_config().get("grok_fix_claude_conflict", FIX_CONFLICT_DEFAULT) is not False
             else "off")
        if r != "skip":
            S.write_json(os.path.join(S.ensure_dir(S.home()), "grok_config_fix.json"), {"result": r, "ts": time.time()})
        notice = conflict_notice(r)
        if notice:
            return {"systemMessage": notice}            # (0.2.10) 방금 껐을 때만 — 다음 시작부터는 조용히
    except Exception:
        pass
    return {}


def on_end(event, key):
    S.session_ended(ENGINE, key)
    return {}


HANDLERS = {
    "prompt": on_prompt,
    "stop": on_stop,
    "cancel": on_cancel,
    "start": on_start,
    "end": on_end,
}


def handle(event, env=None):
    if env is not None:
        os.environ.update(env)
    try:
        if not isinstance(event, dict):
            return {}
        key = session_key(event)
        name = event_name(event)
        if not key or name not in HANDLERS:
            return {}
        if name == "prompt" and command_args(prompt_text(event)) is not None:
            try:
                return on_prompt(event, key)
            except Exception:
                return {"decision": "block", "reason": "세션톡 연결에 실패했습니다."}
        return HANDLERS[name](event, key) or {}
    except Exception:
        return {}


def main(argv=None):
    argv = sys.argv if argv is None else argv
    if len(argv) >= 3 and argv[1] == "watch":
        try:
            return cmd_watch(argv[2]) if S.KEY_RE.match(argv[2]) else 2
        except KeyboardInterrupt:
            return 0
    try:
        raw = sys.stdin.read()
        event = json.loads(raw or "{}")
    except (ValueError, OSError):
        event = {}
    out = handle(event if isinstance(event, dict) else {})
    if out:
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
