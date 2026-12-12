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
# ── 연결 직후 «상태 확인 턴»(회장님 지시 2026-12-12) ──
# 대기 스크립트는 턴이 끝날 때(Stop) 시작된다. `/sessiontalk <코드>` 는 막는 입력이라 턴이 아니어서, 연결만 하고 말을 걸지 않은
#   세션은 글을 받지 못했다(실사례 user·1ee1cdc0 — 연결 16:56 UTC 뒤 본체 조회 0건). → 연결 입력에 asyncRewake 훅(kick)을 하나 더 달아,
#   연결이 끝나면 종료 코드 2 로 «연결 상태를 알려라» 턴을 한 번 일으킨다. 그 턴의 Stop 에서 평소처럼 대기 스크립트가 시작된다.
#   〔실측 2026-12-12 · Claude Code 2.1.332 · 대화형〕 UserPromptSubmit 의 asyncRewake 훅이 exit 2 로 끝나면 막힌 입력과 별개로 새 턴이 열린다
#   (그 턴 입력은 'Stop hook blocking error from command "UserPromptSubmit": ' 틀로 감싸이고 UserPromptSubmit 훅을 다시 거친다).
KICK_WAIT_S = 25.0      # 같은 입력의 동기 훅(prompt · 제한 30초)이 결과를 적을 때까지 기다리는 상한 — 그 제한보다 짧게. 재계량: grep -n '"timeout": 30' sessiontalk_plugin/claude/hooks/hooks.json
KICK_KEEP_S = 86400.0   # 중복 방지 표지 보관(하루) — UserPromptExpansion·UserPromptSubmit 이 같은 입력에 둘 다 와도 한 번만 깨운다
NON_CONNECT = ("status", "on", "off", "leave", "mirror", "keepalive")
# ── 깨어 있기(keepalive · 사용자가 켜고 끈다) ──
# 〔실측 2026-12-12 · 클라우드(웹) Claude Code〕 마지막 턴 뒤 약 4~5분이면 VM 이 멈춰 대기 조회가 끊긴다(1회 4분58초 · 2회 3분54초~4분20초,
#   nginx 접근 기록). 본체 조회(망 활동)만으로는 깨어 있지 않았다. 회장님 시험: 3분마다 턴(시각 출력)을 일으키면 유지됐다.
#   → 켜 두면 대기 스크립트가 마지막 턴 뒤 KEEPALIVE_EVERY_S 가 지나면 짧은 «유지 신호» 턴을 일으킨다. 턴마다 모델 사용량이 든다 → 기본 꺼짐·시간 상한.
KEEPALIVE_EVERY_S = 180.0   # 3분 — 위 실측 끊김(3분54초 이상)보다 짧게. 재계량: sudo grep '<세션 tag>' /var/log/nginx/access.log 의 마지막 조회 시각 − 마지막 답 시각
KEEPALIVE_DEFAULT_H = 4.0   # 켤 때 시간을 안 주면 4시간 — 잊고 켜 둔 채 사용량이 계속 나가는 것을 막는 상한(사용자가 1~24 로 바꾼다)
KEEPALIVE_MAX_H = 24.0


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
        words = args.split()
        tag0 = _active_tag(sid)
        if words and words[0].lower() == "keepalive":
            res = keepalive_command(sid, words[1:])
        else:
            res = S.run_command(ENGINE, sid, args, cwd, capabilities=_capabilities(S.load_config()))
        line = _no_code(S.scrub(res.get("line") or ""), args)
        tag1 = _active_tag(sid)
        # new = 이 입력이 «연결 안 됨 → 연결됨» 으로 바꿨다(kick 이 상태 확인 턴을 일으킬지의 유일한 근거 — 실행한 쪽이 적는다.
        #   kick 이 스스로 «전/후» 를 재면 본체가 빠를 때 이미 연결된 뒤를 «전» 으로 읽어 놓친다 · 2026-12-12 실측 경합)
        S.write_json(mark, {"h": digest, "ts": time.time(), "line": line, "new": bool(tag1) and tag1 != tag0})
        return line
    finally:
        lock.release()


def _no_code(line, args):
    """사용자에게 보일 결과 줄에서 연결 코드 모양·사용자가 친 인자 낱말을 지운다(되찍기 금지 — 이중 안전장치)."""
    line = S._CODE_PAT.sub("[가림]", line)
    for w in (args or "").split():
        if w.lower() in NON_CONNECT:            # 하위 명령 낱말(예: keepalive)은 코드가 아니다 — 안내문이 «[가림]» 이 되던 것 수리
            continue
        if len(w) >= 8 and w in line:
            line = line.replace(w, "[가림]")
    return line or "세션톡: 처리했습니다"


def _hm(ts):
    return time.strftime("%H:%M UTC", time.gmtime(ts))


def keepalive_command(sid, rest):
    """`/sessiontalk keepalive [on [시간] | off]` — 이 세션(로컬 상태)만 바꾼다. 본체·모델을 거치지 않는다."""
    try:
        sess = S.Session(ENGINE, sid)
        active = sess.active()
    except ValueError:
        active = False
    if not active:
        return {"ok": False, "code": "not_connected", "line": "세션톡 깨어 있기: 먼저 /sessiontalk <연결 코드> 로 연결하세요"}
    now = time.time()
    sub = rest[0].lower() if rest else ""
    if sub == "off" and len(rest) == 1:
        if sess.update(keepalive_until=0) is None:
            return {"ok": False, "code": "locked", "line": "세션톡 깨어 있기: 세션 파일이 잠겨 끄지 못했습니다 — 잠시 뒤 다시"}
        return {"ok": True, "line": "세션톡 깨어 있기 끔 — 클라우드 세션은 마지막 대화 뒤 몇 분이면 멈추고, 다시 열 때 보관된 글을 받습니다"}
    if sub == "on" and len(rest) <= 2:
        try:
            hours = float(rest[1]) if len(rest) == 2 else KEEPALIVE_DEFAULT_H
        except ValueError:
            hours = -1.0
        if not 0 < hours <= KEEPALIVE_MAX_H:
            return {"ok": False, "code": "usage", "line": "세션톡 깨어 있기: 시간은 0보다 크고 %g 이하(예: /sessiontalk keepalive on 2)" % KEEPALIVE_MAX_H}
        until = now + hours * 3600.0
        if sess.update(keepalive_until=until, keepalive_every_s=KEEPALIVE_EVERY_S) is None:
            return {"ok": False, "code": "locked", "line": "세션톡 깨어 있기: 세션 파일이 잠겨 켜지 못했습니다 — 잠시 뒤 다시"}
        return {"ok": True, "line": ("세션톡 깨어 있기 켬(%s까지) — 쉬는 동안 %d분마다 이 세션에 짧은 유지 턴을 일으켜 클라우드 세션이 멈추지 않게 합니다. "
                                     "유지 턴마다 모델 사용량이 듭니다 · 끄기: /sessiontalk keepalive off") % (_hm(until), int(KEEPALIVE_EVERY_S // 60))}
    if not rest:
        until = float((sess.state() or {}).get("keepalive_until") or 0)
        if until > now:
            return {"ok": True, "line": "세션톡 깨어 있기: 켜짐(%s까지 · %d분마다 유지 턴) · 끄기: /sessiontalk keepalive off" % (_hm(until), int(KEEPALIVE_EVERY_S // 60))}
        return {"ok": True, "line": "세션톡 깨어 있기: 꺼짐 · 켜기: /sessiontalk keepalive on [시간(기본 %g)]" % KEEPALIVE_DEFAULT_H}
    return {"ok": False, "code": "usage", "line": "사용법: /sessiontalk keepalive on [시간] | off"}


def _command_args(ev):
    """이 입력이 `/sessiontalk …` 이면 인자 문자열, 아니면 None."""
    if ev.get("hook_event_name") == "UserPromptExpansion":
        if ev.get("command_name") in COMMAND_NAMES:
            return ev.get("command_args") if isinstance(ev.get("command_args"), str) else ""
        return None
    prompt = ev.get("prompt") if isinstance(ev.get("prompt"), str) else ""
    m = PROMPT_RE.match(prompt)
    return (m.group(1) or "") if m else None


def mode_prompt(ev):
    sid = _sid(ev)
    if not sid:
        return 0
    event = ev.get("hook_event_name")
    prompt = ev.get("prompt") if isinstance(ev.get("prompt"), str) else ""
    args = _command_args(ev)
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


def _active_tag(sid):
    try:
        sess = S.Session(ENGINE, sid)
        return (sess.state() or {}).get("tag") if sess.active() else None
    except ValueError:
        return None


def mode_kick(ev, sleep=time.sleep, wait_s=None):
    """(asyncRewake) `/sessiontalk` 입력과 함께 배경에서 돈다. 그 입력으로 **새로 연결됐으면** 종료 코드 2 로 «연결 상태 확인» 턴을
    한 번 일으킨다 — 그 턴의 Stop 에서 대기 스크립트가 시작되어, 사용자가 말을 걸지 않아도 세션톡 글을 받는다.
    연결이 아닌 하위 명령(status·on·off·leave·mirror·keepalive)·이미 연결돼 있던 세션·실패한 연결에서는 아무것도 하지 않는다(0)."""
    sid = _sid(ev)
    if not sid:
        return 0
    args = _command_args(ev)
    if args is None:
        return 0
    words = args.split()
    if words and words[0].lower() in NON_CONNECT:
        return 0
    run_dir = S.ensure_dir(os.path.join(S.home(), "run"))
    digest = hashlib.sha256(args.strip().encode("utf-8")).hexdigest()
    now = time.time()
    for name in os.listdir(run_dir):            # 오래된 표지 정리
        if name.startswith("kick-"):
            p = os.path.join(run_dir, name)
            try:
                if now - os.path.getmtime(p) > KICK_KEEP_S:
                    os.unlink(p)
            except OSError:
                pass
    try:                                        # 같은 입력에 두 사건(Expansion·Submit)이 와도 한 번만
        os.close(os.open(os.path.join(run_dir, "kick-%s-%s" % (sid, digest[:16])), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        p = os.path.join(run_dir, "kick-%s-%s" % (sid, digest[:16]))
        try:                                    # 같은 인자(예: 빈 `/sessiontalk`)를 나중에 다시 친 것이면 새 입력으로 본다
            if now - os.path.getmtime(p) <= KICK_WAIT_S * 2:
                return 0
            os.utime(p, None)
        except OSError:
            return 0
    mark = os.path.join(run_dir, "cmd-%s.json" % sid)
    limit = now + (KICK_WAIT_S if wait_s is None else wait_s)
    line, new = "", False
    while time.time() < limit:
        last = S.read_json(mark, {})
        # 동기 훅이 이 입력을 실행하고 적은 결과(kick 이 늦게 떠도 같은 입력이면 ts 가 kick 시작보다 조금 앞설 수 있다)
        if isinstance(last, dict) and last.get("h") == digest and float(last.get("ts") or 0) >= now - KICK_WAIT_S:
            line, new = str(last.get("line") or ""), last.get("new") is True
            break
        sleep(0.5)
    if not line or not new or not _active_tag(sid):
        return 0
    sys.stderr.write("[세션톡 연결 상태] %s\n세션톡에 방금 연결됐습니다. 사용자에게 위 연결 상태를 한두 줄로 알려 주세요"
                     "(이제 세션톡에서 온 글을 이 세션이 자동으로 받습니다). 다른 작업은 하지 마세요.\n" % line)
    sys.stderr.flush()
    return 2


def mode_wait(ev):
    sid = _sid(ev)
    if not sid:
        return 0
    gone = _parent_watch()
    sess0 = S.Session(ENGINE, sid)
    started = time.time()
    tick = {"due": False, "until": 0.0}

    def should_stop():
        if gone():
            return True
        st = sess0.state() or {}
        until = float(st.get("keepalive_until") or 0)
        every = float(st.get("keepalive_every_s") or KEEPALIVE_EVERY_S)
        if time.time() < until and time.time() - started >= every:
            tick.update(due=True, until=until)
            return True
        return False

    r = S.waiter_run(ENGINE, sid, should_stop=should_stop)
    if r.get("reason") == "stopped" and tick["due"]:
        # 깨어 있기 유지 턴 — 사용자가 /sessiontalk keepalive on 으로 켠 동안만. 글을 넣지 않는다(답 결속 없음).
        sys.stderr.write("[세션톡 깨어 있기] 클라우드 세션 유지 신호입니다(사용자가 켬 · %s까지). 답할 내용이 없습니다 — "
                         "도구를 쓰지 말고 «유지» 한 단어만 쓰고 바로 끝내세요.\n" % _hm(tick["until"]))
        sys.stderr.flush()
        return 2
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


MODES = {"prompt": mode_prompt, "stop": mode_stop, "wait": mode_wait, "kick": mode_kick,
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
