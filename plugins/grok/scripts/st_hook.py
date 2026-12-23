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
    try:
        result = S.run_command(ENGINE, key, args, cwd, capabilities=capabilities())
        line = S.scrub(result.get("line") or "") or "세션톡 연결에 실패했습니다."
    except Exception:
        line = "세션톡 연결에 실패했습니다."
    S.user_prompt(ENGINE, key, text, prefixes=PREFIXES)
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
    if result.get("notice"):
        return {"systemMessage": result["notice"]}
    return {}


def on_cancel(event, key):
    """A user interrupt is not the delivery's answer and must not inject."""
    S.user_prompt(ENGINE, key, None, prefixes=PREFIXES)
    S.turn_end(ENGINE, key, None, confirm=(), may_offer=False, fetch=False)
    return {}


def on_start(event, key):
    path = transcript_path(event) or None
    S.session_started(ENGINE, key, path)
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
