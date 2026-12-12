#!/usr/bin/env python3
"""세션톡 Claude Code 플러그인 — 훅 진입점(얇은 어댑터).

    python3 st_hook.py session-start | session-end | prompt | stop | wait      (훅 입력 JSON 은 stdin)

상태 기록·잠금·재시도·결속은 전부 같은 폴더의 stplugin.py(공통 부품 사본)가 한다. 이 파일이 맡는 것은
«Claude Code 의 세션 식별 · 훅 입력/출력 · 수신 확인 수단» 뿐이다(규격 6A 머리말).

Claude Code 계약의 근거(공식 문서 https://code.claude.com/docs/en/hooks — 2026-12-11 열람, 항목별 확인/추정은 README):
  〔확인〕 공통 입력 session_id·transcript_path·cwd·hook_event_name
  〔확인〕 Stop 입력 stop_hook_active·last_assistant_message / 출력 {"decision":"block","reason":…} = 멈추지 않고 이어감
  〔확인〕 asyncRewake: 배경에서 돌다 종료 코드 2 면 쉬는 세션을 깨우고 stderr 를 시스템 알림으로 Claude 에게 보여 줌
  〔확인〕 UserPromptExpansion 입력 command_name·command_args / UserPromptSubmit 입력 prompt
  〔확인〕 UserPromptSubmit·UserPromptExpansion 출력 {"decision":"block","reason":…} = 입력을 막는다, reason 은 사용자에게만
          보이고 맥락에 넣지 않는다 · hookSpecificOutput.suppressOriginalPrompt=true 면 block 안내에 원문을 붙이지 않는다
  〔확인〕 Stop: 8번 연속 이어간 뒤의 다음 block 은 무시되고 턴이 끝난다(도구 호출마다 계수 초기화)
  〔실측〕 Stop block 의 reason 은 세션 기록에 user·isMeta 기록 "Stop hook feedback:\n" + reason 으로 남는다
          (이 컴퓨터의 다른 Stop 훅 기록 468건 — 이 플러그인으로 잰 것은 아니다)
  〔추정〕 asyncRewake 훅도 stdin 으로 같은 입력을 받는다 · 깨운 턴에서는 UserPromptSubmit 이 돌지 않는다 ·
          깨움 stderr 가 세션 기록에 어떤 모양으로 남는지 → 실제 세션 실험 필요
등록되지 않았거나 off 인 세션에서는 모든 모드가 즉시 0 으로 끝난다. 어떤 실패도 세션을 막지 않는다(항상 0, 깨울 때만 2).
"""
import hashlib
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import stplugin as S  # noqa: E402  (같은 폴더의 사본 — 플러그인 폴더 밖을 참조하지 않는다)

ENGINE = "claude"
COMMAND_NAMES = ("sessiontalk", "sessiontalk:sessiontalk")
# 사용자가 친 `/sessiontalk …` 한 줄. 인자는 훅 입력 JSON 으로만 받는다 — 셸을 거치지 않는다.
PROMPT_RE = re.compile(r"^\s*/(?:sessiontalk:)?sessiontalk(?:[ \t]+([^\r\n]*?))?\s*$")
BLOCK_CAP_DEFAULT = 8   # 〔확인〕 Stop 훅 연속 이어가기 상한(문서값). 환경변수 CLAUDE_CODE_STOP_HOOK_BLOCK_CAP 로 바뀐다
# 〔실측〕 Claude Code 가 Stop block 의 reason 을 세션 기록에 남길 때 앞에 붙이는 고정 글자. 정확 일치 전에 이것만 떼어 낸다.
STOP_FEEDBACK_PREFIX = "Stop hook feedback:\n"
# 〔실측 2026-12-12 · Claude Code 2.1.311 · 대화형〕 asyncRewake 대기 스크립트가 exit 2 로 쉬는 세션을 깨우면, 넣은 글(stderr)이
#   origin.kind=task-notification 인 user 기록에 아래 앞뒤 고정 틀로 감싸여 남는다. 둘 다 떼어 낸 나머지가 넣은 글과 같아야 확인.
WAKE_WRAP = ('<task-notification>\n<summary>Stop hook feedback</summary>\n</task-notification>\n<system-reminder>\n'
             'Stop hook blocking error from command "Stop": ', "</system-reminder>")
INPUT_PREFIXES = ("", STOP_FEEDBACK_PREFIX, WAKE_WRAP)


def _event():
    try:
        ev = json.loads(sys.stdin.read() or "{}")
    except (ValueError, OSError):
        return {}
    return ev if isinstance(ev, dict) else {}


def _sid(ev):
    sid = ev.get("session_id")
    return sid if isinstance(sid, str) and S.KEY_RE.match(sid) else None


def _out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _capabilities(cfg):
    """등록 때 본체에 신고하는 능력. Claude 플러그인은 쉬는 창 대기 스크립트(asyncRewake)가 있어 idle_receive=true.
    〔미확인〕 그 스크립트가 실제 세션에서 깨우는지는 실측 전 — 설정 claude_idle_receive 로 끌 수 있다."""
    return {"idle_receive": bool(cfg.get("claude_idle_receive", True))}


def _spawn_companion(sid, delivery_id, transcript, cfg):
    """넣은 글의 턴을 따라다니는 짧은 보조 프로세스(세션 기록에서 수신 확인 → ack · 그 턴 동안 «연결됨» 유지)."""
    max_s = float(cfg.get("companion_max_s", 3600.0))
    if max_s <= 0:
        return
    S.spawn_detached([sys.executable, os.path.join(HERE, "stplugin.py"), "companion", delivery_id,
                      "--engine", ENGINE, "--session", sid, "--transcript", transcript or "", "--max-s", "%g" % max_s,
                      "--input-prefix", STOP_FEEDBACK_PREFIX])


# ───────────── /sessiontalk 명령 (모델을 거치지 않는다) ─────────────
def _run_command_once(sid, args, cwd):
    """UserPromptExpansion 과 UserPromptSubmit 이 같은 입력에 둘 다 올 수 있다 → 한 번만 실행한다.
    (연결 코드는 1회용이라 두 번 실행하면 둘째가 code_used 로 실패한다.) 둘째 사건에는 첫 결과 줄을 그대로 돌려준다 —
    둘째 사건도 입력을 막아야 원문(연결 코드)이 모델로 가지 않는다. 기록 파일에는 인자의 해시와 결과 줄(코드 없음)만 적는다."""
    run_dir = S.ensure_dir(os.path.join(S.home(), "run"))
    mark = os.path.join(run_dir, "cmd-%s.json" % sid)
    digest = hashlib.sha256(args.encode("utf-8")).hexdigest()
    lock = S.FileLock(os.path.join(run_dir, "cmd-%s.lock" % sid), stale_s=40.0)
    lock.acquire(timeout=20.0)
    try:
        last = S.read_json(mark, {})
        if isinstance(last, dict) and last.get("h") == digest and time.time() - float(last.get("ts") or 0) < 10.0:
            return _no_code(str(last.get("line") or ""), args)
        res = S.run_command(ENGINE, sid, args, cwd, capabilities=_capabilities(S.load_config()))
        line = _no_code(S.scrub(res.get("line") or ""), args)
        S.write_json(mark, {"h": digest, "ts": time.time(), "line": line})
        return line
    finally:
        lock.release()


def _no_code(line, args):
    """사용자에게 보일 결과 줄에서 연결 코드 모양·사용자가 친 인자 낱말을 지운다(되찍기 금지 — 이중 안전장치)."""
    line = S._CODE_PAT.sub("[가림]", line)
    for w in (args or "").split():
        if len(w) >= 8 and w in line:
            line = line.replace(w, "[가림]")
    return line or "세션톡: 처리했습니다"


def mode_prompt(ev):
    sid = _sid(ev)
    if not sid:
        return 0
    event = ev.get("hook_event_name")
    prompt = ev.get("prompt") if isinstance(ev.get("prompt"), str) else ""
    args = None
    if event == "UserPromptExpansion":
        if ev.get("command_name") in COMMAND_NAMES:
            args = ev.get("command_args") if isinstance(ev.get("command_args"), str) else ""
    else:
        m = PROMPT_RE.match(prompt)
        if m:
            args = m.group(1) or ""
    if args is not None:
        line = _run_command_once(sid, args.strip(), ev.get("cwd") if isinstance(ev.get("cwd"), str) else None)
        # 〔확인〕 decision:block = 그 입력을 막는다(모델에 가지 않는다) · reason 은 사용자에게만 보이고 맥락에 넣지 않는다 ·
        # suppressOriginalPrompt = block 안내 끝에 원문(연결 코드)을 붙이지 않는다. additionalContext 는 쓰지 않는다.
        # 막은 입력은 턴이 아니다 → user_prompt(턴 시작 표시)를 부르지 않는다.
        _out({"decision": "block", "reason": line,
              "hookSpecificOutput": {
                  "hookEventName": event if event in ("UserPromptExpansion", "UserPromptSubmit") else "UserPromptSubmit",
                  "suppressOriginalPrompt": True}})
        return 0
    # 사용자가 직접 시작한 턴 표시(등록된 세션에서만 · 로컬 파일만).
    # 〔실측 2026-12-12〕 asyncRewake 깨움 턴에도 UserPromptSubmit 이 돌고 prompt 가 WAKE_WRAP 틀로 감싼 넣은 글이다 —
    #   prefixes 없이 부르면 «사용자 턴»으로 오판해 그 글의 답 결속(origin)을 닫아 답이 본체로 안 올라갔다. 같은 틀을 넘긴다.
    S.user_prompt(ENGINE, sid, prompt, prefixes=INPUT_PREFIXES)
    return 0


# ───────────── Stop: 답 올리기 + 받은 글 한 건 넣기 ─────────────
def _evidence(sess, ev, cfg):
    """수신 확인 수단(Claude 어댑터). 대상은 지금 offered 인 delivery 뿐이다.
    강한 증거 = 세션 기록의 입력 쪽 기록에 «넣은 글 전문»이 그대로 있다(표지만 있는 것·모델의 답은 증거가 아니다).
    Claude Code 의 Stop 훅 입력에는 턴 번호가 없다 → 턴 식별은 «이번 턴을 연 delivery»(origin) 기록으로 한다.
    정확 일치 규칙은 공통 부품 input_matches — 이 어댑터는 Stop block 기록 접두어(STOP_FEEDBACK_PREFIX)만 알려 준다.
    간접 증거(S.WEAK_EVIDENCE — 설정 weak_confirm 이 켜져 있을 때만 · 기본 꺼짐 · 공통 부품이 다시 검사한다):
      · Stop 으로 넣은 글 + 이번 Stop 입력의 stop_hook_active=true (〔확인〕 «stop 훅 때문에 이어가는 중»)
      · 깨움으로 넣은 글 + 그 뒤 사용자 입력 훅 없이 Stop 이 왔다(그 턴을 연 것은 깨움뿐)"""
    pairs = []
    transcript = ev.get("transcript_path")
    active = bool(ev.get("stop_hook_active"))
    weak = cfg.get("weak_confirm") is True
    for d in S.open_deliveries(sess):
        did = d["delivery_id"]
        if S.transcript_confirms(transcript, d["text"], prefixes=INPUT_PREFIXES):
            pairs.append((did, "transcript"))
        elif weak and d.get("origin") and d.get("via") == "stop" and active:
            pairs.append((did, "stop_hook_active"))
        elif weak and d.get("origin") and d.get("via") == "wake" and not active:
            pairs.append((did, "turn_without_user_prompt"))
    return pairs


def _block_cap():
    try:
        v = int(os.environ.get("CLAUDE_CODE_STOP_HOOK_BLOCK_CAP") or BLOCK_CAP_DEFAULT)
    except ValueError:
        v = BLOCK_CAP_DEFAULT
    return max(1, v)


def mode_stop(ev):
    sid = _sid(ev)
    if not sid:
        return 0
    sess = S.Session(ENGINE, sid)
    if not sess.active():
        return 0
    cfg = S.load_config()
    transcript = ev.get("transcript_path") if isinstance(ev.get("transcript_path"), str) else ""
    if transcript and (sess.state() or {}).get("transcript_path") != transcript:
        sess.update(transcript_path=transcript)
    # 〔확인〕 «stop 훅들이 턴을 N번(기본 8) 연속 이어가게 한 뒤에는 다음 block 을 무시하고 턴을 끝낸다.
    # 계수는 Claude 가 도구를 부를 때마다 초기화된다.» → 지금까지의 연속 이어가기가 N 미만일 때만 싣는다
    # (이어가기 0~N-1번 뒤의 Stop 에서 싣는다 = N번째 이어가기까지). 무시될 block 에 실은 글은 확인되지 않는다.
    # 계수: stop_hook_active=true 인 Stop 이 한 번 올 때마다 이어가기가 한 번 있었다 — **누가 이어가게 했든**(다른
    # 플러그인의 Stop 훅 포함) 센다. 도구 호출로 초기화되는 것은 훅 입력에 없어 세지 못한다 → 실제보다 크게 세는 쪽
    # (안전 쪽: 덜 싣고 쉬는 창 대기 스크립트에 맡긴다).
    chain = int((sess.state() or {}).get("block_streak") or 0) + 1 if ev.get("stop_hook_active") else 0
    sess.update(block_streak=chain)
    res = S.turn_end(ENGINE, sid, ev.get("last_assistant_message"), confirm=_evidence(sess, ev, cfg),
                     via="stop", may_offer=chain < _block_cap())
    quiet = time.time() < float((sess.state() or {}).get("net_fail_until") or 0)    # 본체 장애 중이면 망을 쉰다
    if res.get("inject"):
        _out({"decision": "block", "reason": res["inject"]})        # 〔확인〕 reason 이 Claude 에게 가고 턴이 이어진다
        _spawn_companion(sid, res["delivery_id"], transcript, cfg)
        if not quiet:
            S.notify_status(sess, S.Api(cfg), "working")
        return 0
    if res.get("notice"):
        _out({"systemMessage": res["notice"]})
    if not quiet:
        S.notify_status(sess, S.Api(cfg), "idle")
    return 0


# ───────────── 쉬는 창 대기 (asyncRewake) ─────────────
def _parent_watch():
    """Claude Code 창이 닫혔는지 알아보는 함수를 만든다(OS 중립 · 못 알아내면 항상 False).
    ① 부모 pid 가 바뀜(POSIX — 부모가 죽으면 다른 프로세스에 입양된다) ② 훅의 stdout/stderr 파이프 반대쪽이 닫힘."""
    ppid0 = os.getppid() if hasattr(os, "getppid") else None

    def gone():
        try:
            if ppid0 is not None and os.name == "posix" and os.getppid() != ppid0:
                return True
        except OSError:
            pass
        try:
            import select
            if hasattr(select, "poll"):
                p = select.poll()
                for stream in (sys.stdout, sys.stderr):
                    p.register(stream.fileno(), 0)
                for _, flags in p.poll(0):
                    if flags & (select.POLLERR | select.POLLHUP | select.POLLNVAL):
                        return True
        except (OSError, ValueError, AttributeError):
            pass
        return False
    return gone


def mode_wait(ev):
    sid = _sid(ev)
    if not sid:
        return 0
    r = S.waiter_run(ENGINE, sid, should_stop=_parent_watch())
    if r.get("reason") != "offer":
        return 0
    # 〔확인〕 asyncRewake + 종료 코드 2 → 쉬는 세션이 깨어나고 stderr 가 Claude 에게 보인다.
    sys.stderr.write(r["text"] + "\n")
    sys.stderr.flush()
    sess = S.Session(ENGINE, sid)
    sess.update(block_streak=0)         # 깨움은 새 턴 — 연속 이어가기 계수도 새로(실패해도 크게 세는 쪽이라 안전)
    st = sess.state() or {}
    _spawn_companion(sid, r["delivery_id"], st.get("transcript_path"), S.load_config())
    return 2


def mode_session_start(ev):
    sid = _sid(ev)
    if sid:
        S.session_started(ENGINE, sid, ev.get("transcript_path") if isinstance(ev.get("transcript_path"), str) else None)
    return 0


def mode_session_end(ev):
    sid = _sid(ev)
    if sid:
        S.session_ended(ENGINE, sid)
    return 0


MODES = {"prompt": mode_prompt, "stop": mode_stop, "wait": mode_wait,
         "session-start": mode_session_start, "session-end": mode_session_end}


def main(argv):
    mode = argv[1] if len(argv) > 1 else ""
    fn = MODES.get(mode)
    if fn is None:
        return 0
    try:
        return fn(_event())
    except Exception as exc:
        # 훅의 실패가 세션을 막으면 안 된다. 종류 이름만 조용히 적는다(본문·토큰 없음).
        try:
            path = os.path.join(S.ensure_dir(S.home()), "hook_errors.log")
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write("%d %s %s\n" % (int(time.time()), mode, type(exc).__name__))
        except OSError:
            pass
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
