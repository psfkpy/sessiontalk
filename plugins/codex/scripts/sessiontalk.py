#!/usr/bin/env python3
"""Native hook adapter; no engine launch or queue.

UserPromptSubmit records a candidate. PreModelRequest for the same turn must
follow before receipt is confirmed: another prompt hook may reject the input.
Transport belongs to common; codex.json holds native turn correlation only.
"""
import hashlib
import json
import os
import re
import stat
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stplugin as S

ENGINE = "codex"
EVENTS = {"SessionStart", "SessionEnd", "UserPromptSubmit", "PreModelRequest", "Stop", "Interrupt"}
COMMAND = re.compile(r"^(?:\$sessiontalk|/sessiontalk)(?:[ \t]+([^\r\n]*))?$")
MAX_INPUT = 1024 * 1024
MAX_RECEIPT_SCAN = 4 * 1024 * 1024
HOOK_FRAME = re.compile(r'<hook_prompt hook_run_id="stop:[0-9]+:([^"\r\n]+)">([\s\S]*)</hook_prompt>')


def key(value):
    return value if isinstance(value, str) and S.KEY_RE.fullmatch(value) else None


def _transcript_anchor(ev, sess):
    """Pin this engine's append-only transcript before returning a Stop offer."""
    path = ev.get('transcript_path')
    if not isinstance(path, str) or not os.path.isabs(path):
        return None
    try:
        if not stat.S_ISREG(os.stat(path, follow_symlinks=False).st_mode):
            return None
        with open(path, 'rb') as f:
            info = os.fstat(f.fileno())
            first = json.loads(f.readline(MAX_INPUT))
            if first.get('type') != 'session_meta' or first.get('payload', {}).get('id') != sess.key:
                return None
            offset = info.st_size
            f.seek(max(0, offset - 4096))
            boundary = f.read(offset - f.tell())
            if not boundary.endswith(b'\n'):
                return None
            return {'path': path, 'dev': info.st_dev, 'ino': info.st_ino, 'offset': offset,
                    'boundary_hash': hashlib.sha256(boundary).hexdigest()}
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _continuation_receipt(ev, pending, text):
    """Accept only a fresh, exact native Stop frame from this plugin and turn.

    The JSONL shape is an observed CLI contract, not a generic transcript search.
    Missing, replaced, truncated, oversized or unfamiliar records fail closed.
    """
    anchor = pending.get('transcript')
    if not isinstance(anchor, dict) or ev.get('transcript_path') != anchor.get('path'):
        return False
    if hashlib.sha256(text.encode('utf-8')).hexdigest() != pending.get('text_hash'):
        return False
    try:
        path, offset = anchor['path'], anchor['offset']
        if not stat.S_ISREG(os.stat(path, follow_symlinks=False).st_mode):
            return False
        with open(path, 'rb') as f:
            info = os.fstat(f.fileno())
            if (info.st_dev, info.st_ino) != (anchor['dev'], anchor['ino']):
                return False
            if not 0 < info.st_size - offset <= MAX_RECEIPT_SCAN:
                return False
            f.seek(max(0, offset - 4096))
            if hashlib.sha256(f.read(offset - f.tell())).hexdigest() != anchor['boundary_hash']:
                return False
            data = f.read(MAX_RECEIPT_SCAN + 1)
        if len(data) > MAX_RECEIPT_SCAN or not data.endswith(b'\n'):
            return False
        found = False
        expected_source = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'hooks', 'hooks.json')
        for line in data.splitlines():
            row = json.loads(line)
            payload = row.get('payload', {})
            tid = payload.get('turn_id')
            if tid is not None and tid != ev.get('turn_id'):
                return False
            if row.get('type') == 'session_meta':
                return False
            if row.get('type') == 'event_msg' and payload.get('type') in ('task_complete', 'turn_aborted'):
                return False
            if row.get('type') != 'response_item' or payload.get('role') != 'user':
                continue
            content = payload.get('content')
            found = False
            if payload.get('type') != 'message' or not isinstance(content, list) or len(content) != 1:
                continue
            item = content[0]
            if not isinstance(item, dict) or item.get('type') != 'input_text' or not isinstance(item.get('text'), str):
                continue
            frame = HOOK_FRAME.fullmatch(item['text'])
            found = bool(frame and frame.group(1) == expected_source and frame.group(2) == text)
        return found
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def _locked_event(ev, sess, path):
    event, turn = ev["hook_event_name"], key(ev.get("turn_id"))
    state = S.read_json(path, {})
    if not isinstance(state, dict):
        state = {}
    if event == "UserPromptSubmit":
        prompt = ev.get("prompt")
        if not turn or not isinstance(prompt, str):
            S.write_json(path, {})
            S.user_prompt(ENGINE, sess.key, None, turn_id=turn)
            return {}
        digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        if state.get("turn") == turn and state.get("prompt_hash") == digest:
            return {}
        candidates = [d for d in S.open_deliveries(sess) if d.get("current") and d["text"] == prompt]
        # A prompt hook can still be rejected by another hook. Confirm only at model entry.
        S.write_json(path, {})
        boundary = S.user_prompt(ENGINE, sess.key, None, turn_id=turn)
        if not boundary.get('ok'):
            return {}
        state = {"turn": turn, "prompt_hash": digest, "model_seen": False,
                 "candidate": candidates[0]["delivery_id"] if len(candidates) == 1 else None,
                 "binding": S.current_binding(), "finished": False, "interrupted": False}
        S.write_json(path, state)
        return {}
    if event in ("SessionStart", "SessionEnd"):
        S.write_json(path, {})
        if event == "SessionStart":
            S.session_started(ENGINE, sess.key)
        else:
            S.session_ended(ENGINE, sess.key)
        return {}
    if not turn or state.get("turn") != turn or state.get("binding") != S.current_binding():
        return {}
    if event == "Interrupt":
        state["interrupted"] = True
        S.write_json(path, state)
        # Cancel reply binding through a public common boundary; receipt stays confirmed.
        S.user_prompt(ENGINE, sess.key, None, turn_id=turn)
        return {}
    if state.get("interrupted") or state.get("finished"):
        return {}
    if event == "PreModelRequest":
        if state.get("receipt"):
            return {}
        pending = state.get('awaiting')
        if isinstance(pending, dict):
            for d in S.open_deliveries(sess):
                if (d.get('current') and d.get('origin') and d['delivery_id'] == pending.get('delivery_id')
                        and _continuation_receipt(ev, pending, d['text'])):
                    # Persist proof before common confirms, so a failed receipt write
                    # can recover at Stop without replaying the injection.
                    state.update(model_seen=True, candidate=d['delivery_id'], proof_seen=True)
                    S.write_json(path, state)
                    if S.confirm_delivery(sess, d['delivery_id'], 'transcript', turn_id=turn):
                        state['receipt'] = d['delivery_id']
                        S.write_json(path, state)
                    break
            return {}
        state["model_seen"] = True
        S.write_json(path, state)  # receipt recovery must know the native model event existed
        for d in S.open_deliveries(sess):
            if (d.get("current") and d["delivery_id"] == state.get("candidate")
                    and hashlib.sha256(d["text"].encode("utf-8")).hexdigest() == state.get("prompt_hash")):
                result = S.user_prompt(ENGINE, sess.key, d["text"], turn_id=turn)
                if result.get("ok") and result.get("confirmed") == [d["delivery_id"]]:
                    state["receipt"] = d["delivery_id"]
                break
        S.write_json(path, state)
        return {}
    if event != "Stop" or not state.get("model_seen"):
        return {}
    # Mirror is deliberately not supported by this adapter.
    common = sess.state() or {}
    receipt = state.get("receipt") or state.get("candidate")
    delivery = (common.get("deliveries") or {}).get(receipt) or {}
    last = (ev.get("last_assistant_message")
            if delivery.get("confirmed_at") and delivery.get("engine_turn") == turn else None)
    if receipt != common.get("turn_origin"):
        last = None
    if state.get('awaiting') and not (state.get('proof_seen') and delivery.get('confirmed_at')
                                      and delivery.get('engine_turn') == turn and receipt == common.get('turn_origin')):
        return {}  # an output-only Stop or a duplicate cannot confirm/reinject
    transcript = _transcript_anchor(ev, sess)
    result = S.turn_end(ENGINE, sess.key, last, via="stop", budget=5.0, turn_id=turn)
    state["finished"] = bool(result.get("ok"))
    if result.get('inject'):
        state.update(finished=False, model_seen=False, candidate=None, proof_seen=False,
                     awaiting={'delivery_id': result['delivery_id'], 'transcript': transcript,
                               'text_hash': hashlib.sha256(result['inject'].encode('utf-8')).hexdigest()})
        state.pop('receipt', None)
    S.write_json(path, state)
    if result.get("inject"):
        return {"decision": "block", "reason": result["inject"]}
    return {"systemMessage": result["notice"]} if result.get("notice") else {}


def command_match(ev):
    if not isinstance(ev, dict) or ev.get("hook_event_name") != "UserPromptSubmit":
        return None
    prompt = ev.get("prompt")
    return COMMAND.fullmatch(prompt.strip()) if isinstance(prompt, str) else None


def command_line(line, prompt=""):
    if (not isinstance(line, str) or not line or "stc_" in line or "stp_" in line
            or (prompt.strip() and prompt.strip() in line)):
        return "세션톡 처리 결과를 확인하지 못했습니다. 상태를 확인한 뒤 다시 시도하세요."
    return line


def block_command(line):
    # UserPromptSubmit blocks the original input; the result is UI-only.
    # Stop's same decision means continuation, so keep this command-only.
    return {"decision": "block", "reason": "세션톡 명령 입력을 훅에서 중단했습니다.",
            "systemMessage": command_line(line)}


def handle(ev):
    command = command_match(ev)
    try:
        result = _handle(ev)
    except Exception:
        if not command:
            raise
        return block_command("세션톡 명령 처리에 실패했습니다. 상태를 확인한 뒤 다시 시도하세요.")
    if command and result.get("decision") != "block":
        return block_command("세션 정보를 확인하지 못해 세션톡 명령을 실행하지 않았습니다.")
    return result


def _handle(ev):
    if not isinstance(ev, dict) or ev.get("hook_event_name") not in EVENTS or ev.get("agent_id"):
        return {}
    sid = key(ev.get("session_id"))
    if not sid:
        return {}
    sess = S.Session(ENGINE, sid)
    prompt = ev.get("prompt")
    command = command_match(ev)
    if command:
        lock = S.FileLock(os.path.join(S.home(), "codex-command-" + sid + ".lock"), stale_s=120)
        if not lock.acquire(0):
            return block_command("세션톡 명령이 이미 처리 중입니다.")
        try:
            mark = os.path.join(S.home(), "codex-command-" + sid + ".json")
            turn = key(ev.get("turn_id"))
            digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
            previous = S.read_json(mark, {})
            if turn and previous.get("turn") == turn and previous.get("hash") == digest:
                result = {"line": previous["line"]}
            else:
                result = S.run_command(ENGINE, sid, command.group(1) or "", ev.get("cwd"),
                                       capabilities={"idle_receive": False})
                result["line"] = command_line(result.get("line"), prompt)
                S.write_json(mark, {"turn": turn, "hash": digest, "line": result["line"]})
        finally:
            lock.release()
        if sess.active():
            S.user_prompt(ENGINE, sid, None, turn_id=turn)
        return block_command(command_line(result["line"], prompt))
    if not sess.active():
        return {}
    lock = S.FileLock(os.path.join(sess.dir, "codex-adapter.lock"), stale_s=120)
    if not lock.acquire(0):
        return {}
    try:
        return _locked_event(ev, sess, os.path.join(sess.dir, "codex.json"))
    finally:
        lock.release()


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args == ["status"]:
        print(json.dumps({"ok": True, "phase": "prototype", "transport_ready": True,
                          "release_ready": False, "queue_enabled": False, "idle_receive": False}))
        return 0
    if len(args) != 2 or args[0] != "hook" or args[1] not in EVENTS:
        print(json.dumps({"ok": False, "line": "세션톡 명령은 설치된 스킬의 입력창에서 사용하세요."}, ensure_ascii=False))
        return 2
    result = {}
    try:
        raw = sys.stdin.read(MAX_INPUT + 1)
        if len(raw) <= MAX_INPUT:
            ev = json.loads(raw)
            if isinstance(ev, dict) and ev.get("hook_event_name") == args[1]:
                result = handle(ev)
    except Exception:
        pass  # fail open; never print input, exception text, or credentials
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
