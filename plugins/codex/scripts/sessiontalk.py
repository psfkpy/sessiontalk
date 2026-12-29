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
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stplugin as S

ENGINE = "codex"
EVENTS = {"SessionStart", "SessionEnd", "UserPromptSubmit", "PreModelRequest", "Stop", "Interrupt"}
COMMAND = re.compile(r"^(?:\$sessiontalk|/sessiontalk)(?:[ \t]+([^\r\n]*))?$")
MAX_INPUT = 1024 * 1024
MAX_RECEIPT_SCAN = 4 * 1024 * 1024
HOOK_FRAME = re.compile(r'<hook_prompt hook_run_id="stop:[0-9]+:([^"\r\n]+)">([\s\S]*)</hook_prompt>')

# ── 세션톡 대기 모드(쉬는 창 수신) ──────────────────────────────────────────────
# Codex CLI 에는 타이머가 없고 기본 셸 샌드박스는 망을 막는다. 훅은 샌드박스 밖에서 돌므로 Stop 훅 **안에서**
# 본체를 짧게 되풀이 조회하며 기다린다. 글이 오면 decision:block + 넣을 글(같은 턴 이어가기), 예산이 끝나면
# 아주 짧은 이어가기 글로 같은 턴을 한 번 더 돌려 다음 Stop 에서 다시 기다린다(약 10분에 아주 작은 모델 호출 1회).
WAIT_ON_PROMPTS = ("세션톡 대기 모드", "세션톡 대기 모드 켜", "세션톡 대기 모드 켬")
WAIT_OFF_PROMPTS = ("세션톡 대기 끝", "세션톡 대기 모드 끝", "세션톡 대기 모드 꺼", "세션톡 대기 모드 끔")
WAIT_STOP_TIMEOUT_S = 600     # hooks.json 의 Stop timeout 과 같아야 한다(시험이 대조)
WAIT_BUDGET_S = float(os.environ.get("SESSIONTALK_CODEX_WAIT_BUDGET_S") or 570.0)   # 한 번의 Stop 훅에서 기다리는 최대 시간(훅 시작부터) — 제한 시간보다 짧게(환경변수는 시험 전용)
WAIT_POLL_S = 2.0             # 본체 조회 간격
WAIT_RENEW_MAX = 144          # 이어가기 한 주기(≈24시간) — (0.2.5) 넘으면 끄지 않고 계수를 0 으로 되돌려 이어간다(끌 때까지 자동 연장 · Claude 깨어 있기와 같음)
WAIT_RENEW_TEXT = "세션톡 대기 계속 — 짧게 '대기' 라고만 답하고 끝내세요"
WAIT_ON_LINE = ("세션톡 대기 모드 켬 — 이 턴이 끝나면 세션톡 글을 기다립니다(약 %d초마다 짧은 '대기' 응답 1회). "
                "끄려면 Esc 또는 «세션톡 대기 끝»" % int(WAIT_BUDGET_S))
WAIT_OFF_LINE = "세션톡 대기 모드 끔"
# (0.2.5 · 12-23 PM 실측: 연결 뒤 쉬는 창에 보낸 글 240초 무응답 — 대기 모드가 사용자가 켤 때만이었다) 연결 = 곧바로 상주:
#   새로 연결되면 대기 모드를 켜고 그 연결 입력을 막지 않고 모델로 보낸다(코드는 훅이 이미 써 버린 1회용이라 다시 쓸 수 없다 · Grok 웹과 같은 방식).
#   모델은 스킬 지시대로 한 줄만 답하고 끝내며, 그 턴이 끝나는 Stop 에서 기다리기 시작한다(대기 모드 켬 입력과 같은 길).
# (0.2.7 · T1228-172626-31d3 · 회장님 «설치 뒤 키를 한 번 더 따로 넣는 흐름이 이상하다 — 한 번에 점검까지») 연결 줄 하나가 «연결 + 점검 + 상주» 를
#   끝낸다: 훅이 연결에 성공하면 Codex 웹의 ST-OK 세 줄과 대등한 체크리스트를 systemMessage 로 찍는다(훅 활성 · 연결됨 · 대기 모드 켬).
#   훅이 돌았다는 사실 자체가 ①의 증거다(훅이 없으면 이 줄은 나올 수 없고 $sessiontalk 줄이 모델에게 그냥 간다).
# (0.2.9 · T1229-035009-5b11 · 회장님 확정 «ST-OK 는 실제 왕복 점검을 통과한 뒤에만») 연결 줄 하나가 ①~⑤를 차례로 스스로 점검한다:
#   ① 훅 실행(이 줄을 훅이 처리함) ② 계정 연결(1회용 번호 교환) ③ 세션 등록(본체가 세션을 돌려줌) — 연결 훅에서 ·
#   ④ 메시지 왕복(본체에 자가점검 글을 넣어 달라 하고, 대기 루프가 그 글을 받아 스스로 답을 올려 본체가 접수) ⑤ 대기 준비(대기 루프가 실제로 시작) — Stop 훅에서.
#   연결 직후 표시는 «연결 완료 · 자동 점검 중». ⑤개 모두 통과한 Stop 에서만 «ST-OK · 이제 세션톡에서 메시지를 보내세요». 통과 전·미통과에는 ST-OK 를 쓰지 않는다.
SELFTEST_FILE = "codex-selftest.json"
SELFTEST_PREFIX = "[세션톡 자가점검]"
SELFTEST_REPLY = "통과 — 세션톡 자가점검(플러그인이 스스로 답함 · 메시지 왕복 ④)"
SELFTEST_WAIT_S = 120.0       # 대기 시작 뒤 이 시간 안에 자가점검 글이 오지 않으면 ④ 미통과 사유를 적는다(본체 임대·조회 간격에 비해 넉넉)
STEP_NAMES = ("훅 실행", "계정 연결", "세션 등록", "메시지 왕복", "대기 준비")
CONNECT_CHECKING = "연결 완료 · 자동 점검 중 — ① 훅 실행 ✓ ② 계정 연결 ✓ ③ 세션 등록 ✓ (%s) · ④ 메시지 왕복 ⏳ ⑤ 대기 준비 ⏳ — 이 턴이 끝나면 이어서 점검합니다(완료 표시는 다섯 항목이 모두 통과한 뒤에)."
ST_OK_LINE = "ST-OK · 이제 세션톡에서 메시지를 보내세요 — ① 훅 실행 ✓ ② 계정 연결 ✓ ③ 세션 등록 ✓ ④ 메시지 왕복 ✓(시험 글 1회 수신·응답·본체 접수) ⑤ 대기 준비 ✓ · 24시간 상주(끄기 $sessiontalk wait off)"
ST_OK_CONTINUE = "ST-OK — 세션톡 자가점검 다섯 항목 통과 · 대기 계속 — 짧게 '대기' 라고만 답하고 끝내세요"
ST_HOLD_LINE = "ST-OK 보류 — 미통과: %s · 지금까지 통과: %s"


def _selftest_path(sess):
    return os.path.join(sess.dir, SELFTEST_FILE)


def _selftest_mark(sess, step, ok=True, why=""):
    rec = S.read_json(_selftest_path(sess), {}) or {}
    steps = rec.setdefault("steps", {})
    steps[str(step)] = {"ok": bool(ok), "at": time.time(), "why": why}
    S.write_json(_selftest_path(sess), rec)
    return rec


def _selftest_status(sess):
    """(통과 목록, 미통과 목록[(이름, 사유)]) — 다섯 항목 기준."""
    steps = (S.read_json(_selftest_path(sess), {}) or {}).get("steps") or {}
    done, hold = [], []
    for i, name in enumerate(STEP_NAMES, 1):
        r = steps.get(str(i)) or {}
        (done if r.get("ok") else hold).append(name if r.get("ok") else (name, r.get("why") or "아직"))
    return done, hold


def _selftest_begin(sess, api, line):
    """연결 훅에서: ①②③ 기록 · 본체에 자가점검 글을 넣어 달라고 요청(④의 시작). 반환 = 연결 직후 systemMessage."""
    S.write_json(_selftest_path(sess), {"started": time.time(), "steps": {}})
    for i in (1, 2, 3):
        _selftest_mark(sess, i)
    tag = (sess.state() or {}).get("tag")
    r = api._call("POST", "/sessions/%s/selftest" % api._q(tag), {}, timeout=8.0) if tag else {"ok": False, "code": "no_tag"}
    rec = S.read_json(_selftest_path(sess), {}) or {}
    if r.get("ok"):
        rec["msg_id"] = r.get("id")
    else:
        # 본체가 이 주소를 모르면(옛 본체 404) ④ 는 영영 통과하지 못한다 — 사유를 남기고 ST-OK 를 보류한다(거짓 통과 금지)
        rec["request_fail"] = str(r.get("code") or "error")
        _selftest_mark(sess, 4, False, "본체가 자가점검 글 요청을 받지 않음(%s)" % rec["request_fail"])
    S.write_json(_selftest_path(sess), rec)
    return CONNECT_CHECKING % line


def _selftest_pending_msg(sess):
    """받아 둔 글 중 자가점검 글(앞머리로 판별) → (id, 파일 본문) · 없으면 None."""
    st = sess.state() or {}
    for mid, info in (st.get("stored") or {}).items():
        try:
            body = S.read_json(os.path.join(sess.inbox_dir, info.get("file") or ""), {}) or {}
        except Exception:
            continue
        if str(body.get("text") or "").startswith(SELFTEST_PREFIX):
            return mid, body
    return None


def _selftest_answer(sess, api, mid, body):
    """④ 메시지 왕복: 자가점검 글에 플러그인이 스스로 답을 올리고(본체 접수 201) 받음 확인 → 로컬에서 그 글을 끝낸다(모델에 넣지 않음)."""
    rid = "st" + hashlib.sha256(mid.encode("utf-8")).hexdigest()[:14]
    payload = {"idem": "%s:%s" % (sess.key, rid), "reply_to": mid, "text": SELFTEST_REPLY, "turn_id": rid,
               "part": 1, "parts": 1, "truncated": False, "ts": time.time()}
    r = api.outbox((sess.state() or {}).get("tag"), payload, timeout=8.0)
    if not r.get("ok"):
        _selftest_mark(sess, 4, False, "답을 본체가 접수하지 않음(%s)" % (r.get("code") or "error"))
        return False
    api.ack((sess.state() or {}).get("tag"), [mid], "delivered", offers={mid: body.get("offer_id")} if body.get("offer_id") else None, timeout=8.0)
    with sess.locked(timeout=5.0) as held:
        if held:
            st = sess.state() or {}
            info = (st.get("stored") or {}).pop(mid, None)
            (st.get("hold") or {}).pop(mid, None)
            st.setdefault("settled", {})[mid] = {"r": "delivered", "at": time.time()}
            S.write_json(sess.state_path, st)
            if info and info.get("file"):
                try:
                    os.replace(os.path.join(sess.inbox_dir, info["file"]), os.path.join(sess.done_dir, info["file"]))
                except OSError:
                    pass
    _selftest_mark(sess, 4)
    sess.log("selftest_roundtrip", msg=mid)
    return True


def _selftest_drain(sess):
    """Stop 훅 첫머리(평소 글 넣기보다 먼저): 자가점검이 진행 중이면 본체에서 받아 와 자가점검 글은 플러그인이 스스로 답한다 —
    그래야 평소 Stop 길(turn_end 가 받은 글을 모델에 넣음)이 자가점검 글을 모델에 넣지 않는다."""
    rec = S.read_json(_selftest_path(sess), {}) or {}
    if not rec or rec.get("announced") or (rec.get("steps") or {}).get("4"):
        return
    cfg = S.load_config()
    api = S.Api(cfg)
    try:
        S.sync(sess, cfg, api, deadline=time.time() + 5.0, fetch=True)
    except Exception:
        return
    hit = _selftest_pending_msg(sess)
    if hit:
        _selftest_answer(sess, api, *hit)


def _selftest_result(sess, path, turn):
    """다섯 항목이 모두 통과했고 아직 알리지 않았으면 ST-OK 출력(알림 1회) — 대기 갱신(_wait_renew)과 같은 턴 기록을 남겨
    다음 Stop 이 이어가기 턴으로 알고 다시 기다린다. 아니면 None."""
    rec = S.read_json(_selftest_path(sess), {}) or {}
    done, hold = _selftest_status(sess)
    if hold or rec.get("announced"):
        return None

    def fn(state):
        state.update(wait_renew=True, finished=False, model_seen=False, candidate=None, proof_seen=False)
        state.pop("awaiting", None)
        state.pop("receipt", None)
        S.write_json(path, state)
        rec["announced"] = time.time()
        S.write_json(_selftest_path(sess), rec)
        _wait_touch(sess, last_renew_ts=time.time())
        return {"decision": "block", "reason": ST_OK_CONTINUE, "systemMessage": ST_OK_LINE}
    out = _wait_locked(sess, path, turn, fn)
    return out or None


def _selftest_hold_line(sess):
    """대기 갱신 때: 미통과 항목이 있으면 그 사유(ST-OK 없이)."""
    rec = S.read_json(_selftest_path(sess), {}) or {}
    if not rec or rec.get("announced"):
        return ""
    done, hold = _selftest_status(sess)
    if not hold:
        return ""
    return ST_HOLD_LINE % (" · ".join("%s(%s)" % h for h in hold), " · ".join(done) or "없음")
WAIT_ON_CONNECT = ("세션톡 대기 모드 켬(연결과 함께) — 이 창이 쉬는 동안에도 세션톡 글을 받습니다(약 %d초마다 짧은 '대기' 응답 1회 · 끌 때까지 자동 연장). "
                   "끄려면 Esc 또는 «세션톡 대기 끝»" % int(WAIT_BUDGET_S))
# (0.2.6 · PM 재실측 12-23 19:00) 0.2.5 는 연결 입력을 넘기기만 해서 ⓐ 모델이 스킬 파일을 읽으려다 권한 확인 창을 띄우고, 훅 결과(systemMessage —
#   사용자 화면용)를 못 봐 «훅이 없다» 고 잘못 안내했고 ⓑ 그 입력이 명령 갈래에서 바로 돌아가 턴 기록을 남기지 않아 그 턴의 Stop 이 기다리지 않았다.
#   → 모델이 읽는 문맥(hookSpecificOutput.additionalContext — Codex 훅 문서 UserPromptSubmit)에 «이미 처리됨 · 도구 금지 · ‹대기› 한 단어» 를 싣고,
#   턴 기록은 평소 입력처럼 남긴다(그 턴의 Stop 에서 기다림). 훅이 모델 호출 없이 대기에 들어가는 길은 없다 — 문서: 백그라운드 훅이 끝나도 새 턴은 열리지 않는다.
CONNECT_CONTEXT = ("[세션톡] 이 입력(연결 줄)은 세션톡 플러그인 훅이 이미 처리했습니다 — 연결 완료 · 대기 모드 켬. "
                   "도구를 쓰지 마세요(파일 읽기·셸 실행 금지 · 스킬 파일도 열지 마세요). 연결 코드는 이미 쓰여 다시 쓸 수 없습니다. "
                   "«대기» 한 단어만 답하고 턴을 끝내세요 — 그 뒤 플러그인이 세션톡 글을 기다립니다.")
WAIT_NOT_CONNECTED = "세션톡 대기 모드: 아직 세션톡에 연결돼 있지 않습니다 — $sessiontalk <연결 코드> 로 먼저 연결하세요"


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
    if event == "Stop" and state.get("wait_renew"):
        # 대기 이어가기 글('대기')로 돈 턴의 끝 — 그 답은 올리지 않고 다시 기다린다.
        state["wait_renew"] = False
        state["finished"] = True
        S.write_json(path, state)
        return {"_wait": True} if not state.get("interrupted") and _wait_on(sess) else {}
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
            if delivery.get("confirmed_at") and S.turn_matches(turn, delivery.get("engine_turn")) else None)
    if receipt != common.get("turn_origin"):
        last = None
    if state.get('awaiting') and not (state.get('proof_seen') and delivery.get('confirmed_at')
                                      and S.turn_matches(turn, delivery.get('engine_turn'))
                                      and receipt == common.get('turn_origin')):
        return {}  # an output-only Stop or a duplicate cannot confirm/reinject
    transcript = _transcript_anchor(ev, sess)
    result = S.turn_end(ENGINE, sess.key, last, via="stop", budget=5.0, turn_id=turn)
    state["finished"] = bool(result.get("ok"))
    if result.get('inject'):
        _mark_injected(state, result, transcript)
    S.write_json(path, state)
    if result.get("inject"):
        return {"decision": "block", "reason": result["inject"]}
    if result.get("notice"):
        return {"systemMessage": result["notice"]}
    if result.get("ok") and _wait_on(sess):
        return {"_wait": True}      # 어댑터 잠금을 놓은 뒤 _wait_loop 가 기다린다
    return {}


def _mark_injected(state, result, transcript):
    """같은 턴 이어가기로 글을 넣었다 — 다음 PreModelRequest 가 기록에서 그 글을 확인할 때까지 기다린다."""
    state.update(finished=False, model_seen=False, candidate=None, proof_seen=False, wait_renew=False,
                 awaiting={'delivery_id': result['delivery_id'], 'transcript': transcript,
                           'text_hash': hashlib.sha256(result['inject'].encode('utf-8')).hexdigest()})
    state.pop('receipt', None)


# ── 대기 모드 상태(세션 폴더의 codex-wait.json) — codex.json 은 입력마다 새로 쓰므로 따로 둔다 ──
def _wait_path(sess):
    return os.path.join(sess.dir, "codex-wait.json")


def _wait_state(sess):
    w = S.read_json(_wait_path(sess), {})
    return w if isinstance(w, dict) else {}


def _wait_on(sess):
    return bool(_wait_state(sess).get("on"))


def _wait_set(sess, on, why, **extra):
    w = _wait_state(sess)
    if on:
        w = {"on": True, "since": time.time(), "renews": 0}
    else:
        if not w.get("on"):
            return False
        w.update(on=False, off_ts=time.time(), off_reason=why)
    w.update(extra)
    S.write_json(_wait_path(sess), w)
    sess.log("codex_wait", on=bool(on), why=why)
    return True


def _wait_touch(sess, **fields):
    w = _wait_state(sess)
    if w.get("on"):
        w.update(fields)
        S.write_json(_wait_path(sess), w)


def wait_match(ev):
    """대기 모드 켬/끔 입력이면 'on'|'off', 아니면 None. 낱말 사이 공백만 무시하고 전체가 정확히 같아야 한다."""
    if not isinstance(ev, dict) or ev.get("hook_event_name") != "UserPromptSubmit":
        return None
    prompt = ev.get("prompt")
    if not isinstance(prompt, str):
        return None
    p = " ".join(prompt.split())
    if p in WAIT_ON_PROMPTS:
        return "on"
    if p in WAIT_OFF_PROMPTS:
        return "off"
    m = COMMAND.fullmatch(prompt.strip())
    words = (m.group(1) or "").split() if m else []
    if words and words[0].lower() == "wait" and len(words) <= 2:
        rest = [w.lower() for w in words[1:]]
        if rest in ([], ["on"]):
            return "on"
        if rest == ["off"]:
            return "off"
    return None


def _wait_block(sess, cfg):
    """지금 기다리면 안 되는 사유(None = 기다려도 됨): off · inactive · ended · binding · consecutive|daily(자동 턴 상한)."""
    if not _wait_on(sess):
        return "off"
    if not sess.active():
        return "inactive"
    st = sess.state() or {}
    if st.get("ended"):
        return "ended"
    if not S.binding_ok(sess, st):
        return "binding"
    return S.caps_check(st, cfg)


def wait_cap_line(kind, cfg):
    head = ("하루 자동 턴 상한(%d)" % int(cfg.get("daily_max", 100)) if kind == "daily"
            else "연속 자동 턴 상한(%d)" % int(cfg.get("consecutive_max", 8)))
    return "세션톡 대기 모드: %s에 닿아 기다림을 멈췄습니다 — 이 창에 직접 입력하면 상한이 풀리고 대기가 이어집니다" % head


def _wait_loop(ev, sess, path, t0, sleep=None, clock=None):
    """Stop 훅 안에서 기다린다(어댑터 잠금 밖 — 그동안 Interrupt·입력 훅이 막히지 않게). 반환은 Stop 훅 출력.
    · 글이 오면: 잠금을 잡고 같은 턴이 그대로인지 본 뒤 common turn_end 로 한 건 offer → decision:block(넣을 글).
    · 예산(훅 시작부터 WAIT_BUDGET_S)이 끝나면: decision:block + 짧은 이어가기 글 — 다음 Stop 이 다시 기다린다.
    · 대기 끝·중단(Interrupt)·새 입력·연결 해제·세션 종료·자동 턴 상한이면: {} (턴을 그대로 끝낸다)."""
    sleep = sleep or time.sleep
    clock = clock or time.time
    turn = key(ev.get("turn_id"))
    started = clock()
    deadline = t0 + WAIT_BUDGET_S
    wlock = S.FileLock(os.path.join(sess.dir, "codex-wait.lock"), stale_s=30)
    if not turn or not wlock.acquire(0):
        return {}                   # 이미 다른 Stop 훅이 기다리는 중 — 두 길로 받지 않는다
    try:
        cfg = S.load_config()
        api = S.Api(cfg)
        S.notify_status(sess, api, "waiting")
        if os.path.exists(_selftest_path(sess)):
            _selftest_mark(sess, 5)                          # (0.2.9) ⑤ 대기 준비 — 수신 대기가 실제로 시작됨
            done = _selftest_result(sess, path, turn)        # ④ 가 Stop 첫머리(_selftest_drain)에서 이미 끝났으면 여기서 ST-OK
            if done:
                return done
        while True:
            wlock.heartbeat()
            cfg = S.load_config()
            w = _wait_state(sess)
            why = _wait_block(sess, cfg)
            if why in ("consecutive", "daily"):
                return {"systemMessage": wait_cap_line(why, cfg)}
            if why or float(w.get("prompt_ts") or 0) >= started or float(w.get("interrupt_ts") or 0) >= started:
                return {}
            if S.inbox_count(sess) > 0:
                hit = _selftest_pending_msg(sess)             # (0.2.9) ④ 자가점검 글은 모델에 넣지 않고 플러그인이 스스로 답한다
                if hit and _selftest_answer(sess, api, *hit):
                    done = _selftest_result(sess, path, turn)
                    if done:
                        return done
                    continue
                out = _wait_offer(ev, sess, path, turn)
                if out is not None:
                    return out
            rec = S.read_json(_selftest_path(sess), {}) or {}
            if rec and not rec.get("announced") and rec.get("msg_id") and clock() - float(rec.get("started") or started) > SELFTEST_WAIT_S \
                    and not (rec.get("steps") or {}).get("4"):
                _selftest_mark(sess, 4, False, "자가점검 글이 %d초 안에 오지 않음" % int(SELFTEST_WAIT_S))
            if clock() >= deadline:
                return _wait_renew(ev, sess, path, turn)
            sleep(max(0.01, min(WAIT_POLL_S, deadline - clock())))
            S.sync(sess, cfg, api, deadline=time.time() + 5.0, fetch=True)
    finally:
        wlock.release()


def _wait_locked(sess, path, turn, fn):
    """어댑터 잠금 안에서 fn(state). 잠금 실패면 None(다음 바퀴에 다시), 그 사이 턴이 바뀌었으면 {}."""
    lock = S.FileLock(os.path.join(sess.dir, "codex-adapter.lock"), stale_s=120)
    if not lock.acquire(5.0):
        return None
    try:
        state = S.read_json(path, {})
        if (not isinstance(state, dict) or state.get("turn") != turn or state.get("interrupted")
                or state.get("binding") != S.current_binding()):
            return {}               # 그 사이 새 턴·중단·계정 변경 — 이 Stop 은 그냥 끝낸다
        return fn(state)
    finally:
        lock.release()


def _wait_offer(ev, sess, path, turn):
    def fn(state):
        result = S.turn_end(ENGINE, sess.key, None, via="wait", budget=5.0, fetch=False, turn_id=turn)
        if result.get("inject"):
            _mark_injected(state, result, _transcript_anchor(ev, sess))
            S.write_json(path, state)
            _wait_touch(sess, last_offer_ts=time.time())
            return {"decision": "block", "reason": result["inject"]}
        if result.get("notice"):
            return {"systemMessage": result["notice"]}      # 자동 턴 상한 — 기다림을 멈추고 안내만
        return None                 # 아직 넣을 수 없는 글(임대 미확인 등) — 계속 기다린다
    return _wait_locked(sess, path, turn, fn)


def _wait_renew(ev, sess, path, turn):
    renews = int(_wait_state(sess).get("renews") or 0) + 1
    if renews > WAIT_RENEW_MAX:
        # (0.2.5) 한 주기(≈24시간)가 끝나도 끄지 않고 다음 주기로 — 사용자가 Esc·«세션톡 대기 끝» 으로 끌 때까지(회장님 «창 띄워 두면 24시간 답»)
        cycles = int(_wait_state(sess).get("cycles") or 0) + 1
        _wait_touch(sess, cycles=cycles)
        sess.log("codex_wait_cycle", n=cycles)
        renews = 1

    def fn(state):
        state.update(wait_renew=True, finished=False, model_seen=False, candidate=None, proof_seen=False)
        state.pop("awaiting", None)
        state.pop("receipt", None)
        S.write_json(path, state)
        _wait_touch(sess, renews=renews, last_renew_ts=time.time())
        out = {"decision": "block", "reason": WAIT_RENEW_TEXT}
        hold = _selftest_hold_line(sess)                      # (0.2.9) 자가점검 미통과가 남아 있으면 ST-OK 없이 사유만
        if hold:
            out["systemMessage"] = hold
        return out
    out = _wait_locked(sess, path, turn, fn)
    return out if out is not None else {}


def _record_turn(ev, sess):
    """연결 입력을 평소 UserPromptSubmit 처럼 턴 기록에 남긴다(어댑터 잠금 안 · 잠금을 못 잡으면 남기지 않음)."""
    path = os.path.join(sess.dir, "codex.json")
    lock = S.FileLock(os.path.join(sess.dir, "codex-adapter.lock"), stale_s=120)
    if not lock.acquire(2.0):
        return
    try:
        _locked_event(ev, sess, path)
    finally:
        lock.release()


def command_match(ev):
    if not isinstance(ev, dict) or ev.get("hook_event_name") != "UserPromptSubmit":
        return None
    prompt = ev.get("prompt")
    return COMMAND.fullmatch(prompt.strip()) if isinstance(prompt, str) else None


SECRET_SHAPE = re.compile(r"st[cp]_[A-Za-z0-9_-]{8,}")     # 실제 연결 코드·토큰 모양만(«stc_…» 같은 자리표시는 비밀이 아니다)


def command_line(line, prompt=""):
    # (0.2.8 · T1229-023136-db44 실측) 종전의 «"stc_" in line» 은 공통 부품 0.5.4 의 «연결 코드(stc_…)가 빠졌습니다» 안내까지 지워 버려
    #   사용자에게 «처리 결과를 확인하지 못했습니다» 만 보였다 — 비밀 모양(코드·토큰 본문)만 가린다.
    if (not isinstance(line, str) or not line or SECRET_SHAPE.search(line)
            or (prompt.strip() and prompt.strip() in line)):
        return "세션톡 처리 결과를 확인하지 못했습니다. 상태를 확인한 뒤 다시 시도하세요."
    return line


def block_command(line):
    # UserPromptSubmit blocks the original input; the result is UI-only.
    # Stop's same decision means continuation, so keep this command-only.
    return {"decision": "block", "reason": "세션톡 명령 입력을 훅에서 중단했습니다.",
            "systemMessage": command_line(line)}


def handle(ev):
    # 대기 모드 켬은 모델로 보내는 입력이라(그 턴의 Stop 에서 기다린다) 명령 차단 규칙에서 뺀다. 끔은 _handle 이 막는다.
    command = command_match(ev) if wait_match(ev) is None else None
    try:
        result = _handle(ev)
    except Exception:
        if not command:
            raise
        return block_command("세션톡 명령 처리에 실패했습니다. 상태를 확인한 뒤 다시 시도하세요.")
    if command and result.pop("_pass", False):
        return result                                  # (0.2.5) 새 연결 — 대기 모드를 켜고 입력을 모델로 보낸다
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
    t0 = time.time()
    wait_word = wait_match(ev)
    if wait_word == "off":
        if sess.active():
            _wait_set(sess, False, "user")
        return block_command(WAIT_OFF_LINE)
    if wait_word == "on" and not sess.active():
        return block_command(WAIT_NOT_CONNECTED)
    command = command_match(ev) if wait_word is None else None
    if command:
        lock = S.FileLock(os.path.join(S.home(), "codex-command-" + sid + ".lock"), stale_s=120)
        if not lock.acquire(0):
            return block_command("세션톡 명령이 이미 처리 중입니다.")
        was_active = sess.active()
        try:
            mark = os.path.join(S.home(), "codex-command-" + sid + ".json")
            turn = key(ev.get("turn_id"))
            digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
            previous = S.read_json(mark, {})
            if turn and previous.get("turn") == turn and previous.get("hash") == digest:
                result = {"line": previous["line"]}
            else:
                result = S.run_command(ENGINE, sid, command.group(1) or "", ev.get("cwd"),
                                       capabilities={"idle_receive": False, "env": "cli"})   # (0.2.3) 실행 환경 신고 — Codex CLI
                result["line"] = command_line(result.get("line"), prompt)
                S.write_json(mark, {"turn": turn, "hash": digest, "line": result["line"]})
        finally:
            lock.release()
        if sess.active():
            S.user_prompt(ENGINE, sid, None, turn_id=turn)
        args = (command.group(1) or "").split()
        if (not was_active and sess.active() and result.get("ok") and args and args[0].startswith("stc_")):
            _wait_set(sess, True, "connect")             # (0.2.5) 연결 = 곧바로 상주 — 이 입력은 모델로 보내 그 턴의 Stop 에서 기다린다
            _record_turn(ev, sess)                       # (0.2.6) 평소 입력처럼 턴 기록을 남긴다 — 없으면 그 턴의 Stop 이 «모르는 턴» 으로 보고 기다리지 않았다
            msg = _selftest_begin(sess, S.Api(S.load_config()), command_line(result["line"], prompt))   # (0.2.9) ①②③ + ④ 요청
            return {"_pass": True, "systemMessage": msg + " · " + WAIT_ON_CONNECT,
                    "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": CONNECT_CONTEXT}}
        return block_command(command_line(result["line"], prompt))
    if not sess.active():
        return {}
    event = ev["hook_event_name"]
    if wait_word == "on":
        _wait_set(sess, True, "user")
    elif event == "UserPromptSubmit":
        _wait_touch(sess, prompt_ts=time.time())      # 기다리던 Stop 훅은 새 입력을 보면 물러난다
    elif event == "Interrupt":
        _wait_set(sess, False, "interrupt", interrupt_ts=time.time())
    elif event in ("SessionStart", "SessionEnd"):
        _wait_set(sess, False, event.lower())
    path = os.path.join(sess.dir, "codex.json")
    if event == "Stop" and os.path.exists(_selftest_path(sess)):
        _selftest_drain(sess)                                 # (0.2.9) 자가점검 글은 모델보다 플러그인이 먼저 받아 답한다
    lock = S.FileLock(os.path.join(sess.dir, "codex-adapter.lock"), stale_s=120)
    if not lock.acquire(0):
        return {}
    try:
        result = _locked_event(ev, sess, path)
    finally:
        lock.release()
    if result.get("_wait"):
        result = _wait_loop(ev, sess, path, t0)
    if wait_word == "on":
        # 켜는 입력은 막지 않고 모델로 보낸다 — 이 턴이 끝나는 Stop 에서 기다리기 시작한다.
        result = dict(result, systemMessage=WAIT_ON_LINE)
    return result


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args == ["status"]:
        # idle_receive 는 본체 등록 신고와 같게 false: 쉬는 창 수신은 사용자가 켠 «대기 모드»의 Stop 훅 안에서만 일어난다.
        print(json.dumps({"ok": True, "phase": "prototype", "transport_ready": True,
                          "release_ready": False, "queue_enabled": False, "idle_receive": False,
                          "wait_mode": "on_connect_stop_hook", "wait_budget_s": WAIT_BUDGET_S,
                          "wait_poll_s": WAIT_POLL_S}))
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
