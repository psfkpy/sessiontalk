#!/usr/bin/env python3
"""세션톡 Claude Code 플러그인 — 훅 진입점(얇은 어댑터).

    python3 st_hook.py session-start | session-end | prompt | stop | wait | kick | subagent-stop      (훅 입력 JSON 은 stdin)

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
import secrets
import sys
import time

# (0.6.3) 입출력을 UTF-8 로 고정한다 — Windows 파이썬은 파이프 입출력을 시스템 코드페이지(한국어 Windows = cp949)로 쓰므로,
#   훅이 내보낸 한글 안내가 Claude Code(UTF-8 로 읽음)에서 전부 깨져 보였다(2026-12-19 노트북 DESKTOP-I5L7ESQ 연결 직후 실측).
#   run.sh 도 PYTHONUTF8=1 을 주지만, run.sh 를 거치지 않고 불린 경우에도 같게 하려고 여기서 한 번 더 고정한다.
# (0.6.7) 내보내는 줄바꿈도 «\n» 그대로 — Windows 텍스트 모드는 \n 을 \r\n 으로 바꿔 내보내, 쉬는 세션을 깨울 때 stderr 로 넣은 글이
#   대화 기록에 CRLF 로 남았고 «넣은 글과 정확히 같은 입력» 확인이 한 글자 차이로 실패해 답이 올라가지 않았다(같은 노트북 실측 · 10분마다 재제공 반복).
for _st, _nl in ((sys.stdin, None), (sys.stdout, "\n"), (sys.stderr, "\n")):
    try:
        if _nl is None:
            _st.reconfigure(encoding="utf-8", errors="replace")
        else:
            _st.reconfigure(encoding="utf-8", errors="replace", newline=_nl)
    except Exception:
        pass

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
# (0.6.10) 깨움 글의 틀에는 «그 대기를 띄운 훅의 이름» 이 들어간다. 0.6.8 부터 세션 시작 훅(start-wait)도 대기를 띄우므로
#   'command "Stop"' 뿐 아니라 'command "SessionStart:<계기>"' 로도 남는다(2026-12-20 노트북 실측: "SessionStart:compact" —
#   틀이 달라 확인에 실패했고 답이 올라가지 않았다). 계기 이름은 Claude Code 의 SessionStart source 값(startup·resume·clear·compact)과
#   계기 없이 "SessionStart" 만 적히는 경우까지 받는다. 그 밖의 글자는 종전대로 한 글자도 다르면 안 된다.
WAKE_COMMANDS = ("Stop", "SessionStart", "SessionStart:startup", "SessionStart:resume", "SessionStart:clear", "SessionStart:compact")
WAKE_WRAPS = tuple((WAKE_WRAP[0].replace('command "Stop": ', 'command "%s": ' % c), WAKE_WRAP[1]) for c in WAKE_COMMANDS)
INPUT_PREFIXES = ("", STOP_FEEDBACK_PREFIX) + WAKE_WRAPS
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
#   → (0.5.4 · 회장님 승인 2026-12-12) 켜면 세션이 **haiku 배경 에이전트**를 한 번 띄우고, 그 에이전트가 `st_hook.py keepalive-beat` 를
#   되풀이한다(한 번에 KEEPALIVE_BEAT_S 기다렸다 CONTINUE/STOP). 메인 모델은 에이전트를 띄우는 한 턴만 쓰고, 주기 활동은 haiku 가 한다.
#   끄기·시간 상한·다시 켜기(새 id)면 beat 가 STOP 을 내고 에이전트가 스스로 끝난다. 기본 꺼짐.
#   (0.5.3 의 «세션 자체 모델로 3분마다 유지 턴» 은 세션 모델 사용량이 들어 걷어냈다.)
KEEPALIVE_BEAT_S = float(os.environ.get("SESSIONTALK_KEEPALIVE_BEAT_S") or 100.0)
#   100초 — Claude Code Bash 도구 기본 제한(2분) 안에서 끝나야 에이전트가 시간 초과 없이 되풀이한다. 에이전트 왕복을 더해도 위 실측 끊김(3분54초 이상)보다 짧다.
#   환경변수는 시험 전용(짧게). 재계량: 위 nginx 실측 · Bash 제한은 https://code.claude.com/docs/en/settings (BASH_DEFAULT_TIMEOUT_MS)
#   → (0.6.0 · 회장님 지시 2026-12-18 «24시간 상주») haiku 에이전트 대신 **메인 세션의 백그라운드 Bash 작업**(`keepalive-hold`)으로 바꿨다.
#   〔실측 2026-12-17 · 클라우드(웹) Claude Code · 회장님 세션 보고〕 ⓐ 턴이 없어도 추적되는 백그라운드 작업이 도는 동안 VM 이 멈추지 않았다
#     (10초 간격 시각 기록 680줄 · 05:34~07:27 UTC · 최장 간격 11초 · 그사이 약 1시간 반 무턴) ⓑ 백그라운드 작업이 끝나면 완료 알림이
#     사용자 입력 없이 새 턴을 열었고(120초 시험), 그 턴에서 다음 2시간 작업을 이어 띄웠다(한 바퀴 실증).
#     〔미확인〕 «추적되는 작업» 이 아니라 아무 프로세스나 돌아도 유지되는지(asyncRewake 대기 훅만 돌 때는 4~5분에 멈췄다 — 위 12-12 실측).
#   흐름: keepalive on → 메인이 hold 를 run_in_background 로 한 번 띄움 → hold 가 KEEPALIVE_HOLD_S 뒤 «REARM» 으로 끝남 → 완료 알림 턴 →
#     그 턴의 Stop 훅이 «대기 작업이 없다» 를 보고 같은 명령을 다시 띄우라고 막는다(기계 지시 · 모델 판단 없음). 메인 모델 사용 = 약 2시간에 한 턴.
#     받은 글을 깨우는 일은 그대로 Stop 의 asyncRewake 대기(`wait`)가 한다 — hold 는 VM 을 깨워 두기만 한다.
KEEPALIVE_HOLD_S = float(os.environ.get("SESSIONTALK_KEEPALIVE_HOLD_S") or 6900.0)
#   6900초(115분) — 백그라운드 Bash 작업 상한 2시간(위 세션 보고 «최대 2시간») 안에서 스스로 끝나 REARM 을 남긴다. 환경변수는 시험 전용.
KEEPALIVE_HOLD_BEAT_S = 10.0     # hold 가 «살아 있음» 을 세션 파일에 적는 간격
KEEPALIVE_HOLD_FRESH_S = 45.0    # 이보다 오래 신호가 없으면 Stop 훅이 hold 가 없다고 본다(신호 간격의 4배 남짓)
KEEPALIVE_REARM_MAX = 3          # hold 가 뜨지 않은 채 연달아 다시 띄우라고 막는 횟수 상한(모델이 따르지 않을 때 무한 막기 방지)
KEEPALIVE_HOLD_TIMEOUT_MS = 7200000   # 메인에 알려 주는 Bash timeout(2시간)
KEEPALIVE_DEFAULT_H = 24.0  # 켤 때 시간을 안 주면 24시간(0.6.0 — 주기 사용량이 haiku 100초마다에서 메인 2시간마다 한 턴으로 줄어 상한을 늘렸다)
_KEEPALIVE_OLD_DEFAULT_H = 4.0   # (0.5.x 기본값 기록) 켤 때 시간을 안 주면 4시간 — 잊고 켜 둔 채 사용량이 계속 나가는 것을 막는 상한(사용자가 1~24 로 바꾼다)
KEEPALIVE_MAX_H = 168.0     # 7일 — (0.6.9) 자동 연장이 생긴 뒤로는 «한 주기» 의 상한이다(누적 상한이 아니다)
# ── 자동 연장(0.6.9 · 회장님 지시 2026-12-19 «맥스 시간이 끝나면 다시 켜서 24시간 상주») ──
# 〔실사례 2026-12-18 10:24 KST〕 24시간으로 켠 세션 둘이 12-19 10:24 에 만료돼 hold 가 «STOP 깨어 있기 시간이 끝났습니다» 로 끝났고,
#   아무도 다시 켜지 않아 세션이 잠들어 «연결 끊김» 이 됐다. → 기본은 **자동 연장**: 켠 시간이 끝나면 같은 길이(keepalive_hours)로
#   새 주기를 연다. 연장은 **상태 파일 한 줄 고치기**라 모델 턴을 쓰지 않는다 — 도는 hold 가 만료를 보면 그 자리에서 연장하고 계속 돌며,
#   hold 가 없을 때(강제 종료·VM 멈춤 뒤)는 다음 Stop 훅이 연장한 뒤 기존 REARM 경로(«같은 명령을 다시 띄워라»)를 그대로 탄다.
#   새 상수는 없다: 주기 길이 = 켤 때 준 시간(없으면 KEEPALIVE_DEFAULT_H) · 한 주기 상한 = KEEPALIVE_MAX_H · 재무장 상한 = KEEPALIVE_REARM_MAX.
#   연장하지 않는 경우: off(id 지움) · once 로 켬 · 연결 해제(off/leave = tag·enabled 없음) · needs_relink · 세션 끝(ended).
#   `keepalive on [시간] once` = 한 번만(종전 동작) — 쓰는 양을 정해 두고 싶은 사람(예: 밤새 한 번만)을 위한 선택지.
KEEPALIVE_ONCE_WORD = "once"
# ── 연결 = 곧바로 상주(0.6.12 · 과제 24 · 회장님 12-22 «가이드대로 복사·붙여넣기 하면 그대로 24시간 상주») ──
# 전에는 깨어 있기가 기본 꺼짐이라, 연결만 한 클라우드 세션은 마지막 턴 뒤 4~5분이면 VM 이 멈춰(위 12-12 실측) 글을 받지 못했다.
# → 새로 연결되면 깨어 있기를 기본값(KEEPALIVE_DEFAULT_H 24시간 · 자동 연장)으로 함께 켜고, 연결 상태 확인 턴(kick)에 대기 작업 띄우기를
#   함께 싣는다(그 턴의 Stop 이 놓치면 기존 재무장 경로가 다시 띄우게 한다). 쓰는 양: 약 2시간(KEEPALIVE_HOLD_S)마다 메인 한 턴.
# 끄기: /sessiontalk keepalive off(그 세션) · 설정 keepalive_on_connect=false(이 컴퓨터의 새 연결 전부 — 종전 동작).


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
    # (0.6.14) 실행 환경 신고 — Claude Code 웹(claude.ai/code 클라우드)은 환경변수 CLAUDE_CODE_REMOTE 가 켜져 있다(공식 문서 «Claude Code on the web»:
    #   훅에서 원격 환경을 가리는 변수). 세션 키(uuid)로는 웹·터미널을 가릴 수 없어 본체가 목록 묶음에 이 값을 쓴다. 〔PM 클라우드 세션 실측 필요〕
    remote = str(os.environ.get("CLAUDE_CODE_REMOTE") or "").strip().lower() in ("1", "true", "yes")
    return {"idle_receive": bool(cfg.get("claude_idle_receive", True)), "env": "web" if remote else "cli"}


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
    둘째 사건도 입력을 막아야 원문(연결 코드)이 모델로 가지 않는다. 기록 파일에는 인자의 해시와 결과 줄(코드 없음)만 적는다.
    반환 (결과 줄, 기록) — 기록은 cmd-<sid>.json 에 적은 dict 에 fresh(이번 사건이 실제로 실행했나)를 더한 것."""
    run_dir = S.ensure_dir(os.path.join(S.home(), "run"))
    mark = os.path.join(run_dir, "cmd-%s.json" % sid)
    digest = hashlib.sha256(args.encode("utf-8")).hexdigest()
    lock = S.FileLock(os.path.join(run_dir, "cmd-%s.lock" % sid), stale_s=40.0)
    lock.acquire(timeout=20.0)
    try:
        last = S.read_json(mark, {})
        if isinstance(last, dict) and last.get("h") == digest and time.time() - float(last.get("ts") or 0) < 10.0:
            return _no_code(str(last.get("line") or ""), args), dict(last, fresh=False)
        words = args.split()
        tag0 = _active_tag(sid)
        if words and words[0].lower() == "keepalive":
            res = keepalive_command(sid, words[1:])
        else:
            res = S.run_command(ENGINE, sid, args, cwd, capabilities=_capabilities(S.load_config()))
        line = _no_code(S.scrub(res.get("line") or ""), args)
        tag1 = _active_tag(sid)
        if (tag1 and tag1 != tag0 and not (words and words[0].lower() in NON_CONNECT)
                and S.load_config().get("keepalive_on_connect", True) is not False):
            ka = keepalive_command(sid, ["on"])          # 연결 = 곧바로 상주(0.6.12) — 기본 24시간 · 자동 연장
            if ka.get("ok") and ka.get("ka_id"):
                res = dict(res, ka_id=ka["ka_id"], ka_until=ka["ka_until"])
                line += " · 깨어 있기 켬(쉬는 동안에도 받기 · %g시간씩 자동 연장 · 끄기: /sessiontalk keepalive off)" % KEEPALIVE_DEFAULT_H
        # new = 이 입력이 «연결 안 됨 → 연결됨» 으로 바꿨다(kick 이 상태 확인 턴을 일으킬지의 유일한 근거 — 실행한 쪽이 적는다.
        #   kick 이 스스로 «전/후» 를 재면 본체가 빠를 때 이미 연결된 뒤를 «전» 으로 읽어 놓친다 · 2026-12-12 실측 경합)
        rec = {"h": digest, "ts": time.time(), "line": line, "new": bool(tag1) and tag1 != tag0,
               "ka": res.get("ka_id") or "", "ka_until": res.get("ka_until") or 0}
        S.write_json(mark, rec)
        return line, dict(rec, fresh=True)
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
    # (0.6.1) 24시간 넘게 켤 수 있어 시각만으로는 «지금» 처럼 읽혔다(클라우드 세션 보고 2026-12-18) → 날짜와 한국 시각을 함께.
    return time.strftime("%m-%d %H:%M KST", time.gmtime(ts + 9 * 3600)) + time.strftime(" · %H:%M UTC", time.gmtime(ts))


def _ka_hours(st):
    """한 주기의 길이(시간) — 켤 때 준 값. 없거나(0.6.8 이전에 켬) 범위 밖이면 KEEPALIVE_DEFAULT_H."""
    try:
        h = float(st.get("keepalive_hours") or 0)
    except (TypeError, ValueError):
        h = 0.0
    return h if 0 < h <= KEEPALIVE_MAX_H else KEEPALIVE_DEFAULT_H


def _ka_renewable(st):
    """켠 시간이 끝났을 때 자동 연장해도 되나 — 되면 None, 안 되면 사람이 읽는 이유.
    연결 중(tag·enabled — off/leave 면 없다) · 재등록 필요 아님 · 세션 끝 아님 · once 아님 · id 있음(keepalive off 면 지워진다)."""
    if not re.fullmatch(r"[0-9a-f]{8}", str(st.get("keepalive_id") or "")):
        return "깨어 있기가 꺼졌습니다"
    if not (st.get("tag") and st.get("enabled")):
        return "세션톡 연결이 해제됐거나 꺼졌습니다"
    if st.get("needs_relink"):
        return "세션톡 연결을 다시 해야 해 연장하지 않습니다"
    if st.get("ended"):
        return "세션이 끝나 연장하지 않습니다"
    if st.get("keepalive_auto") is False:
        return "한 번만 켬(once) — 자동 연장 없음"
    return None


def _keepalive_renew(sess, ka, now):
    """만료된 깨어 있기(id = ka)를 같은 길이로 한 주기 연장한다. 반환: 새 종료 시각, 연장하지 않았으면 None.
    잠금 안에서 다시 확인한다(그사이 off·다시 켜기·다른 프로세스의 연장이 있었으면 건드리지 않는다)."""
    got = {}

    def fn(st):
        if st.get("keepalive_id") != ka or float(st.get("keepalive_until") or 0) > now or _ka_renewable(st):
            return
        st["keepalive_until"] = now + _ka_hours(st) * 3600.0
        st["keepalive_renewals"] = int(st.get("keepalive_renewals") or 0) + 1
        st["keepalive_renewed_at"] = now
        got["until"], got["n"] = st["keepalive_until"], st["keepalive_renewals"]
    if sess.update(fn) is None or not got:
        return None
    sess.log("keepalive_renew", n=got["n"], hours=round((got["until"] - now) / 3600.0, 3))
    return got["until"]


def _ka_usage():
    return "사용법: /sessiontalk keepalive on [시간] [once] | off | status"


def keepalive_command(sid, rest):
    """`/sessiontalk keepalive [on [시간] [once] | off | status]` — 이 세션(로컬 상태)만 바꾼다. 본체·모델을 거치지 않는다."""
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
        if sess.update(keepalive_until=0, keepalive_id="", keepalive_hold_at=0, keepalive_rearm_tries=0) is None:
            return {"ok": False, "code": "locked", "line": "세션톡 깨어 있기: 세션 파일이 잠겨 끄지 못했습니다 — 잠시 뒤 다시"}
        return {"ok": True, "line": "세션톡 깨어 있기 끔(자동 연장도 멈춤) — 클라우드 세션은 마지막 대화 뒤 몇 분이면 멈추고, 다시 열 때 보관된 글을 받습니다"}
    if sub == "on" and len(rest) <= 3:
        opts = [w.lower() for w in rest[1:]]
        once = KEEPALIVE_ONCE_WORD in opts
        nums = [w for w in opts if w != KEEPALIVE_ONCE_WORD]
        if len(nums) > 1 or opts.count(KEEPALIVE_ONCE_WORD) > 1:
            return {"ok": False, "code": "usage", "line": _ka_usage()}
        try:
            hours = float(nums[0]) if nums else KEEPALIVE_DEFAULT_H
        except ValueError:
            hours = -1.0
        if not 0 < hours <= KEEPALIVE_MAX_H:
            return {"ok": False, "code": "usage", "line": "세션톡 깨어 있기: 시간은 0보다 크고 %g 이하(예: /sessiontalk keepalive on 2)" % KEEPALIVE_MAX_H}
        until = now + hours * 3600.0
        ka_id = secrets.token_hex(4)            # 다시 켜면 새 id — 앞서 띄운 대기 작업은 다음 신호에서 STOP 을 받고 끝난다(중복 방지)
        if sess.update(keepalive_until=until, keepalive_id=ka_id, keepalive_beat_at=0, keepalive_hold_at=0, keepalive_rearm_tries=0,
                       keepalive_hours=hours, keepalive_auto=not once, keepalive_on_at=now,
                       keepalive_renewals=0, keepalive_renewed_at=0) is None:
            return {"ok": False, "code": "locked", "line": "세션톡 깨어 있기: 세션 파일이 잠겨 켜지 못했습니다 — 잠시 뒤 다시"}
        tail = ("한 번만 — 시간이 끝나면 꺼집니다" if once
                else "시간이 끝나면 끌 때까지 %g시간씩 자동 연장" % hours)
        return {"ok": True, "ka_id": ka_id, "ka_until": until,
                "line": ("세션톡 깨어 있기 켬(%s까지 · %s) — 이 세션이 백그라운드 대기 작업을 하나 띄워 쉬는 동안 클라우드 세션이 멈추지 않게 합니다"
                         "(약 2시간마다 이 세션이 한 턴으로 대기 작업을 다시 띄웁니다) · 끄기: /sessiontalk keepalive off") % (_hm(until), tail)}
    if not rest or (sub == "status" and len(rest) == 1):
        st = sess.state() or {}
        until = float(st.get("keepalive_until") or 0)
        why = _ka_renewable(st)
        if until > now or (until > 0 and why is None):
            beat = float(st.get("keepalive_hold_at") or 0)
            if beat and now - beat <= KEEPALIVE_HOLD_FRESH_S and _hold_alive(st.get("keepalive_hold_pid")):
                sig = "대기 작업 신호 %d초 전" % int(now - beat)
            else:
                sig = "대기 작업 신호 없음 — 떠 있지 않으면 /sessiontalk keepalive on 으로 다시 켜세요"
            parts = ["%s까지" % _hm(until) if until > now else "시간 끝 — 다음 대기 작업·턴 끝에서 자동 연장"]
            if st.get("keepalive_auto") is False:
                parts.append("한 번만(once) — 자동 연장 없음")
            else:
                parts.append("자동 연장 %d회(%g시간씩)" % (int(st.get("keepalive_renewals") or 0), _ka_hours(st)))
                if why:
                    parts.append("연장 안 함: %s" % why)
            on_at = float(st.get("keepalive_on_at") or 0)
            if on_at:
                parts.append("켠 지 %.1f시간" % ((now - on_at) / 3600.0))
            parts.append(sig)
            return {"ok": True, "line": "세션톡 깨어 있기: 켜짐(%s) · 끄기: /sessiontalk keepalive off" % " · ".join(parts)}
        return {"ok": True, "line": "세션톡 깨어 있기: 꺼짐 · 켜기: /sessiontalk keepalive on [시간(기본 %g)] [once]" % KEEPALIVE_DEFAULT_H}
    return {"ok": False, "code": "usage", "line": _ka_usage()}


def _command_args(ev):
    """이 입력이 `/sessiontalk …` 이면 인자 문자열, 아니면 None."""
    if ev.get("hook_event_name") == "UserPromptExpansion":
        if ev.get("command_name") in COMMAND_NAMES:
            return ev.get("command_args") if isinstance(ev.get("command_args"), str) else ""
        return None
    prompt = ev.get("prompt") if isinstance(ev.get("prompt"), str) else ""
    m = PROMPT_RE.match(prompt)
    return (m.group(1) or "") if m else None


def _is_keepalive_on(args):
    words = [w.lower() for w in (args or "").split()]
    return len(words) >= 2 and words[0] == "keepalive" and words[1] == "on"


def mode_prompt(ev):
    sid = _sid(ev)
    if not sid:
        return 0
    event = ev.get("hook_event_name")
    prompt = ev.get("prompt") if isinstance(ev.get("prompt"), str) else ""
    args = _command_args(ev)
    if args is not None:
        line, rec = _run_command_once(sid, args.strip(), ev.get("cwd") if isinstance(ev.get("cwd"), str) else None)
        hook_event = event if event in ("UserPromptExpansion", "UserPromptSubmit") else "UserPromptSubmit"
        if _is_keepalive_on(args) and re.fullmatch(r"[0-9a-f]{8}", str(rec.get("ka") or "")):
            # (0.2.1 · 회장님 실사례 2026-12-14) 켜기에 성공한 `/sessiontalk keepalive on` 은 **막지 않는다** — 사용자의 입력이
            #   모델에 보여야 «에이전트를 띄워라» 지시를 사용자 요청으로 믿는다(전에는 입력을 막고 kick 깨움으로 지시를 넣어,
            #   모델이 «대화에 그런 입력이 없다» 며 주입을 의심하고 다시 확인을 물었다 — 두 단계). 지시는 〔확인〕 additionalContext
            #   («added to Claude's context alongside the submitted/expanded prompt»)로 붙인다. 두 사건(Expansion·Submit)이 다 와도
            #   지시는 실제로 실행한 첫 사건에만 붙인다(에이전트 중복 방지) · 둘째 사건도 막지 않는다(막으면 입력 전체가 사라진다).
            #   연결 코드는 이 입력에 없다(인자 = keepalive on [시간]) — 원문이 모델로 가도 된다.
            if rec.get("fresh"):
                S.user_prompt(ENGINE, sid, prompt, prefixes=INPUT_PREFIXES)      # 막지 않은 입력 = 사용자 턴
                _out({"hookSpecificOutput": {"hookEventName": hook_event,
                                             "additionalContext": _keepalive_context(sid, line, rec["ka"],
                                                                                     float(rec.get("ka_until") or 0))}})
            return 0
        # 〔확인〕 decision:block = 그 입력을 막는다(모델에 가지 않는다) · reason 은 사용자에게만 보이고 맥락에 넣지 않는다 ·
        # suppressOriginalPrompt = block 안내 끝에 원문(연결 코드)을 붙이지 않는다. additionalContext 는 쓰지 않는다.
        # 막은 입력은 턴이 아니다 → user_prompt(턴 시작 표시)를 부르지 않는다.
        _out({"decision": "block", "reason": line,
              "hookSpecificOutput": {
                  "hookEventName": hook_event,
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
    rearm = _keepalive_rearm(sess, sid, chain)
    if rearm:
        # 받은 글이 없을 때만 — 깨어 있기가 켜져 있는데 대기 작업이 없으면 같은 명령을 다시 띄우게 한다(0.6.0).
        _out(dict({"decision": "block", "reason": rearm}, **({"systemMessage": res["notice"]} if res.get("notice") else {})))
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
    words = [w.lower() for w in args.split()]
    # keepalive on 도 여기서 끝난다(0.2.1) — 에이전트 지시는 막지 않은 입력의 additionalContext 로 동기 훅(prompt)이 붙인다.
    #   kick 이 깨움으로 또 넣으면 사용자 입력이 없는 턴의 지시가 되어 모델이 의심하고, 에이전트도 둘이 될 수 있다.
    #   ka_id/ka_until 기록(cmd-<sid>.json · 세션 상태)은 동기 훅이 그대로 적는다 — keepalive-beat 의 STOP/CONTINUE 는 그것만 본다.
    if words and words[0] in NON_CONNECT:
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
    ka = str(last.get("ka") or "")
    if re.fullmatch(r"[0-9a-f]{8}", ka):
        # (0.6.12) 연결과 함께 켠 깨어 있기 — 같은 턴에서 대기 작업을 띄운다(사용자가 연결한 것 = 상주 요청 · 되묻지 않음)
        sys.stderr.write("[세션톡 연결 상태] %s\n세션톡에 방금 연결됐고 깨어 있기(24시간 상주)도 함께 켜졌습니다 — 사용자가 연결한 것이 곧 상주 요청이니 "
                         "다시 확인을 묻지 마세요. 지금 할 일 두 가지만:\n① %s② 띄운 뒤 사용자에게 위 연결 상태를 한두 줄로 알리고 끝내세요"
                         "(이제 세션톡 글을 쉬는 동안에도 자동으로 받습니다 · 끄기: /sessiontalk keepalive off). 다른 작업은 하지 마세요.\n"
                         "나중에 그 작업이 «REARM» 으로 끝났다는 알림이 오면 같은 명령을 같은 방법으로 다시 띄우고 다른 말 없이 턴을 끝내세요.\n"
                         % (line, _hold_how(sid, ka)))
    else:
        sys.stderr.write("[세션톡 연결 상태] %s\n세션톡에 방금 연결됐습니다. 사용자에게 위 연결 상태를 한두 줄로 알려 주세요"
                         "(이제 세션톡에서 온 글을 이 세션이 자동으로 받습니다). 다른 작업은 하지 마세요.\n" % line)
    sys.stderr.flush()
    return 2


def _hold_cmd(sid, ka):
    # (0.6.2) «python3» 이름에 기대지 않는다 — 지금 이 훅을 돌리고 있는 파이썬 그대로(Windows 는 python3 가 Store 바로가기일 수 있다 · run.sh 주석).
    return '"%s" "%s" keepalive-hold %s %s' % (sys.executable or "python3", os.path.join(HERE, "st_hook.py"), sid, ka)


def _hold_how(sid, ka):
    return ("Bash 도구를 run_in_background: true, timeout: %d 로 한 번 호출해 다음 명령을 실행하세요(description: \"세션톡 깨어 있기\"):\n%s\n"
            % (KEEPALIVE_HOLD_TIMEOUT_MS, _hold_cmd(sid, ka)))


def _keepalive_context(sid, line, ka, until):
    """막지 않은 `/sessiontalk keepalive on` 입력에 붙이는 additionalContext — 보이는 사용자 입력에 묶인 지시.
    메인 모델이 백그라운드 대기 작업(hold)을 하나 띄운다."""
    return ("세션톡 명령 결과: %s\n"
            "[세션톡 깨어 있기] 위 사용자 입력 /sessiontalk keepalive on 을 처리합니다 — 사용자가 직접 친 명령이고, 플러그인 훅이 "
            "깨어 있기를 이미 켰습니다(%s까지 · id %s). 남은 일은 백그라운드 대기 작업을 띄우는 것 하나입니다. "
            "사용자에게 다시 확인을 묻지 마세요. 이 명령에 한해 스킬 본문의 «결과 한 줄만 답한다·도구를 호출하지 않는다» 대신 아래를 따릅니다.\n"
            "%s"
            "이 작업은 기다리기만 합니다(출력 없음) — 끝나기를 기다리지 말고, 띄운 뒤 사용자에게 "
            "«세션톡 깨어 있기 켬 — 백그라운드 대기 작업이 유지합니다(끄기: /sessiontalk keepalive off)» 한 줄만 알리고 끝내세요.\n"
            "나중에 그 작업이 «REARM» 으로 끝났다는 알림이 오면, 같은 방법으로 같은 명령을 다시 띄우고 다른 말 없이 턴을 끝내세요. "
            "«STOP» 으로 끝났으면 아무것도 하지 마세요.\n"
            % (line, _hm(until), ka, _hold_how(sid, ka)))


def _hold_alive(pid):
    """그 pid 가 지금 keepalive-hold 로 살아 있나. (0.6.1 · 클라우드 실측 2026-12-18 user·007d6dfb) 대기 작업을 강제로 끄면(종료 코드 143)
    끝맺음 코드가 돌지 않아 신호가 최대 KEEPALIVE_HOLD_FRESH_S 동안 «살아 있음» 으로 남았고, 바로 뒤의 Stop 이 다시 띄우라는 지시를
    건너뛰어 세션이 약 5분 뒤 멈췄다 → 신호가 새것이어도 프로세스를 직접 본다. /proc 을 못 읽는 환경이면 신호만 믿는다(종전 동작)."""
    try:
        pid = int(pid or 0)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return b"keepalive-hold" in f.read()
    except FileNotFoundError:
        return not os.path.isdir("/proc/self")       # /proc 이 있는데 그 pid 가 없다 = 죽었다 · /proc 자체가 없으면 모른다 → 신호를 믿는다
    except OSError:
        return True


def _keepalive_rearm(sess, sid, chain):
    """Stop 에서: 깨어 있기가 켜져 있는데 살아 있는 대기 작업이 없으면 다시 띄우라는 지시 글, 아니면 None."""
    st = sess.state() or {}
    now = time.time()
    ka = str(st.get("keepalive_id") or "")
    if not re.fullmatch(r"[0-9a-f]{8}", ka):
        return None
    until = float(st.get("keepalive_until") or 0)
    if until <= now:
        # (0.6.9) 켠 시간이 끝났다 — 자동 연장 대상이면(once·off·연결 해제·needs_relink·세션 끝이 아니면) 여기서 연장하고
        #   아래 기존 재무장 경로를 그대로 탄다. hold 가 돌고 있었다면 hold 가 먼저 연장했을 것이다(이곳은 hold 가 없던 경우).
        until = _keepalive_renew(sess, ka, now) if until > 0 else None
        if until is None:
            return None
        st = sess.state() or {}
    if now - float(st.get("keepalive_hold_at") or 0) <= KEEPALIVE_HOLD_FRESH_S and _hold_alive(st.get("keepalive_hold_pid")):
        return None
    tries = int(st.get("keepalive_rearm_tries") or 0)
    if tries >= KEEPALIVE_REARM_MAX or chain >= _block_cap():
        return None
    sess.update(keepalive_rearm_tries=tries + 1)
    return ("[세션톡 깨어 있기] 깨어 있기가 켜져 있는데(%s까지) 백그라운드 대기 작업이 돌고 있지 않습니다 — 사용자가 켠 기능의 자동 유지입니다. "
            "다시 확인을 묻지 말고, %s"
            "띄운 뒤 다른 말 없이 턴을 끝내세요.\n" % (_hm(until), _hold_how(sid, ka)))


def keepalive_hold(argv, sleep=time.sleep):
    """(메인 세션이 백그라운드 Bash 로 실행) KEEPALIVE_HOLD_S 동안 기다리며 «살아 있음» 을 적는다 → REARM 또는 STOP 한 줄. 항상 종료 코드 0.
    본체·망을 쓰지 않는다 — VM 을 깨워 두는 것이 전부다."""
    sid, ka = (argv + ["", ""])[:2]
    if not S.KEY_RE.match(sid or "") or not re.fullmatch(r"[0-9a-f]{8}", ka or ""):
        print("STOP 잘못된 인자")
        return 0
    try:
        sess = S.Session(ENGINE, sid)
    except ValueError:
        print("STOP 세션 없음")
        return 0
    me = os.getpid()
    end = time.time() + KEEPALIVE_HOLD_S
    beat_at = 0.0
    try:
        while True:
            st = (sess.state() or {}) if sess.active() else None
            now = time.time()
            if st is None:
                print("STOP 세션톡 연결이 해제됐거나 꺼졌습니다")
                return 0
            if st.get("keepalive_id") != ka:
                print("STOP 깨어 있기가 꺼졌거나 다시 켜졌습니다")
                return 0
            until = float(st.get("keepalive_until") or 0)
            if now >= until:
                why = _ka_renewable(st)
                if why:
                    print("STOP 깨어 있기 시간이 끝났습니다 — %s" % why)
                    return 0
                # (0.6.9) 자동 연장 — 상태만 고치고 이 작업은 그대로 돈다(모델 턴 0). 잠금 실패·경합이면 다음 바퀴에 다시 본다.
                _keepalive_renew(sess, ka, now)
                continue
            other = int(st.get("keepalive_hold_pid") or 0)
            if other not in (0, me) and now - float(st.get("keepalive_hold_at") or 0) <= KEEPALIVE_HOLD_FRESH_S:
                print("STOP 대기 작업이 이미 돌고 있습니다")
                me = 0                          # 남의 신호를 지우지 않는다
                return 0
            if now >= end:
                print("REARM %s까지 — 같은 명령을 Bash run_in_background 로 다시 실행하라" % _hm(until))
                return 0
            if now - beat_at >= KEEPALIVE_HOLD_BEAT_S:
                sess.update(keepalive_hold_at=now, keepalive_hold_pid=me, keepalive_rearm_tries=0)   # 잠금 실패해도 다음 박자에 다시
                beat_at = now
            sleep(min(2.0, max(0.05, end - now)))
    finally:
        if me:
            try:
                if int((sess.state() or {}).get("keepalive_hold_pid") or 0) == me:
                    sess.update(keepalive_hold_at=0, keepalive_hold_pid=0)      # 끝났다 — Stop 훅이 곧바로 «없음» 으로 본다
            except Exception:
                pass


def keepalive_beat(argv, sleep=time.sleep):
    """(haiku 에이전트가 되풀이 실행) KEEPALIVE_BEAT_S 동안 기다리며 상태를 본다 → CONTINUE 또는 STOP 한 줄. 항상 종료 코드 0."""
    sid, ka = (argv + ["", ""])[:2]
    if not S.KEY_RE.match(sid or "") or not re.fullmatch(r"[0-9a-f]{8}", ka or ""):
        print("STOP 잘못된 인자")
        return 0
    try:
        sess = S.Session(ENGINE, sid)
    except ValueError:
        print("STOP 세션 없음")
        return 0
    end = time.time() + KEEPALIVE_BEAT_S
    first = True
    while True:
        st = (sess.state() or {}) if sess.active() else None
        now = time.time()
        if st is None:
            print("STOP 세션톡 연결이 해제됐거나 꺼졌습니다")
            return 0
        if st.get("keepalive_id") != ka:
            print("STOP 깨어 있기가 꺼졌거나 다시 켜져 다른 에이전트가 맡았습니다")
            return 0
        until = float(st.get("keepalive_until") or 0)
        if now >= until:
            print("STOP 깨어 있기 시간이 끝났습니다")
            return 0
        if first:
            sess.update(keepalive_beat_at=now)          # 상태 표시용(잠금 실패해도 무시)
            first = False
        if now >= end:
            print("CONTINUE %s까지 — 같은 명령을 다시 실행하라" % _hm(until))
            return 0
        sleep(min(2.0, max(0.05, end - now)))


# ───────────── 깨어 있기 에이전트가 스스로 끝나려 할 때 (SubagentStop · 0.2.2) ─────────────
# 〔실측 2026-12-15 · 클라우드(웹) Claude Code · 플러그인 0.2.1〕 `/sessiontalk keepalive on 2` 로 띄운 haiku 배경 에이전트가
#   beat 9번(약 14분) 뒤 STOP 없이 «보고»를 쓰고 스스로 끝났다 — 깨어 있기는 2시간 창이 남았는데 조용히 멈췄다.
# → SubagentStop 훅이 «이 세션의 깨어 있기가 아직 켜져 있고, 끝나려는 에이전트가 바로 그 에이전트»일 때만 막고 같은 명령을 다시 시킨다.
# 계약 근거(공식 문서 https://code.claude.com/docs/en/hooks — 2026-12-15 열람):
#   〔확인〕 SubagentStop 입력 = 공통 필드(session_id = 부모 세션 · transcript_path = 부모 세션 기록) + stop_hook_active·agent_id·
#           agent_type·agent_transcript_path(에이전트 자기 기록 · subagents/ 폴더)·last_assistant_message
#   〔확인〕 출력 {"decision":"block","reason":…} = 에이전트가 멈추지 않고 reason 을 받아 계속한다(Stop 과 같은 규칙)
#   〔확인〕 matcher 는 agent_type 에 맞춘다 · matcher 를 생략하면 agent_type 이 빈 내부 에이전트에도 돈다(그래서 여기서 걸러 낸다)
#   〔확인〕 stop 훅 연속 이어가기 8번 상한은 도구 호출마다 초기화 — beat 는 Bash 호출이라 정상 반복에선 상한에 닿지 않는다
#   〔추정〕 웹(클라우드) Claude Code 에서도 배경(run_in_background) 에이전트에 SubagentStop 이 같은 입력으로 온다 → 실측 필요
SUBAGENT_HEAD_B = 64 * 1024        # 에이전트 기록 앞부분(처음 지시 — beat 명령 원문이 있다)
SUBAGENT_TAIL_B = 256 * 1024       # 뒷부분(최근 beat 호출·결과). 둘 다 읽는 상한 — 기록이 커져도 훅은 빠르다
SUBAGENT_BLOCK_MAX = 3             # 새 beat 없이 연달아 끝나려 하면 이 횟수까지만 막고 그 뒤엔 놓아 준다(무한 막기 방지)


def _read_head_tail(path):
    """(앞, 뒤) 텍스트 — 각각 상한 바이트만. 파일이 작으면 뒤 = 전체."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(0)
        head = f.read(min(size, SUBAGENT_HEAD_B))
        f.seek(max(0, size - SUBAGENT_TAIL_B))
        tail = f.read(SUBAGENT_TAIL_B)
    return head.decode("utf-8", "replace"), tail.decode("utf-8", "replace")


def _last_beat_word(tail):
    """에이전트 기록 뒷부분에서 마지막 도구 결과 중 CONTINUE/STOP 으로 시작하는 것의 첫 낱말(없으면 None).
    지시문·훅 reason 에도 'STOP' 글자가 있으므로 tool_result 본문만 본다(부분 문자열 금지)."""
    last = None
    for ln in tail.splitlines():
        if '"tool_result"' not in ln:
            continue
        try:
            rec = json.loads(ln)
        except ValueError:
            continue                                   # 잘린 첫 줄 등
        content = ((rec.get("message") or {}).get("content")) if isinstance(rec, dict) else None
        if not isinstance(content, list):
            continue
        for c in content:
            if not isinstance(c, dict) or c.get("type") != "tool_result":
                continue
            body = c.get("content")
            if isinstance(body, list):
                body = "".join(x.get("text", "") for x in body if isinstance(x, dict))
            if isinstance(body, str):
                w = body.lstrip().split(" ", 1)[0].split("\n", 1)[0]
                if w in ("CONTINUE", "STOP"):
                    last = w
    return last


def mode_subagent_stop(ev):
    """우리 깨어 있기 에이전트가 깨어 있기 창 안에서 끝나려 하면 막고 beat 명령을 다시 시킨다. 그 밖엔 전부 통과(출력 없음)."""
    sid = _sid(ev)
    if not sid:
        return 0
    sess = S.Session(ENGINE, sid)
    if not sess.active():
        return 0
    st = sess.state() or {}
    ka = st.get("keepalive_id")
    until = float(st.get("keepalive_until") or 0)
    now = time.time()
    if not (isinstance(ka, str) and re.fullmatch(r"[0-9a-f]{8}", ka)) or now >= until:
        return 0                                       # 꺼짐·만료 → 놓아 준다
    path = ev.get("agent_transcript_path")
    if not isinstance(path, str) or not path:
        return 0
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        return 0
    head, tail = _read_head_tail(path)
    needle = "keepalive-beat %s %s" % (sid, ka)        # 이 세션·지금 id 의 명령 — 옛 id 의 에이전트는 남이다
    if needle not in head and needle not in tail:
        return 0
    if _last_beat_word(tail) == "STOP":
        return 0
    # 새 beat 없이 거듭 끝나려 하면 SUBAGENT_BLOCK_MAX 번까지만 막는다. beat 가 돌면 keepalive_beat_at 이 바뀐다.
    agent = str(ev.get("agent_id") or "")[:64]
    beat_at = float(st.get("keepalive_beat_at") or 0)
    prev = st.get("ka_subagent_block") if isinstance(st.get("ka_subagent_block"), dict) else {}
    same = prev.get("agent") == agent and float(prev.get("beat_at") or 0) == beat_at
    n = int(prev.get("n") or 0) + 1 if same else 1
    if n > SUBAGENT_BLOCK_MAX:
        sess.log("ka_subagent_release", n=n, stop_hook_active=bool(ev.get("stop_hook_active")))
        return 0
    if sess.update(ka_subagent_block={"agent": agent, "beat_at": beat_at, "n": n}) is None:
        return 0                                       # 계수를 못 적으면 막지 않는다(무한 막기보다 멈춤이 낫다)
    cmd = 'python3 "%s" keepalive-beat %s %s' % (os.path.join(HERE, "st_hook.py"), sid, ka)
    _out({"decision": "block",
          "reason": ("세션톡 깨어 있기가 아직 켜져 있습니다(%s까지). 같은 명령을 다시 실행하세요: %s "
                     "— 출력이 STOP 으로 시작할 때만 끝내세요. 보고·요약은 쓰지 마세요." % (_hm(until), cmd))})
    return 0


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
        S.session_started(ENGINE, sid, ev.get("transcript_path") if isinstance(ev.get("transcript_path"), str) else None,
                          supersede_waiter=True)   # (0.6.4) 이전 창의 대기를 물러나게 한다 — stplugin.session_started 설명
    return 0


def mode_start_wait(ev):
    """(0.6.8) 세션 시작 훅: 시작 처리 뒤 곧바로 쉬는 창 대기로 들어간다.
    왜: 대기는 Stop 훅에서만 떴다 → 앱을 다시 켠 뒤 사용자가 말을 걸지 않으면(턴이 없으면) 대기가 없어 본체에는 «연결 끊김» 으로 보이고
    세션톡 글이 들어오지 못했다(2026-12-19 노트북 실측: 재시작 뒤 9시간 «연결 끊김», 보낸 글 미전달).
    시작 처리와 대기를 훅 둘로 나누지 않는 이유: 같은 사건의 훅은 동시에 돈다 — 대기가 먼저 잠금을 잡으면 시작 처리가 그것을 «이전 창의 대기» 로 보고 물러나게 한다.
    턴이 돌고 있으면 대기는 조회하지 않고 기다리고(turn_busy), 턴 끝의 Stop 훅 wait 는 잠금이 잡혀 있어 바로 끝난다 — 대기는 늘 하나다."""
    mode_session_start(ev)
    return mode_wait(ev)


def mode_session_end(ev):
    sid = _sid(ev)
    if sid:
        S.session_ended(ENGINE, sid)
    return 0


MODES = {"prompt": mode_prompt, "stop": mode_stop, "wait": mode_wait, "kick": mode_kick,
         "session-start": mode_session_start, "start-wait": mode_start_wait, "session-end": mode_session_end, "subagent-stop": mode_subagent_stop}


def _where(exc):
    """(0.6.5) 예외가 난 마지막 자리 « 파일:줄 함수» — 파일 이름·줄·함수 이름뿐이라 본문·토큰이 섞이지 않는다."""
    try:
        tb = exc.__traceback__
        while tb is not None and tb.tb_next is not None:
            tb = tb.tb_next
        if tb is None:
            return ""
        return " %s:%d %s" % (os.path.basename(tb.tb_frame.f_code.co_filename), tb.tb_lineno, tb.tb_frame.f_code.co_name)
    except Exception:
        return ""


def under_grok(env=None):
    """(0.6.16 · 12-23 PM 실측) Grok CLI(Grok Build)는 ~/.claude 의 Claude Code 플러그인도 읽어 이 훅을 Grok 세션에서 돌린다 — 그러면
    Grok 플러그인(sessiontalk-grok)과 같은 세션을 두 번 등록·처리하게 된다. Grok 은 모든 훅 프로세스에 GROK_HOOK_EVENT·GROK_SESSION_ID 를
    준다(공식 문서 docs.grok.com/build/features/hooks) — 그 값이 있으면 이 Claude 플러그인 훅은 아무것도 하지 않는다(Grok 쪽은 Grok 플러그인이 맡는다)."""
    env = os.environ if env is None else env
    return bool(env.get("GROK_HOOK_EVENT") or env.get("GROK_SESSION_ID"))


def main(argv):
    mode = argv[1] if len(argv) > 1 else ""
    if under_grok() and mode not in ("keepalive-hold", "keepalive-beat"):
        return 0                            # Grok 안 — 출력 없이 끝(Grok 플러그인이 처리)
    if mode == "keepalive-hold":            # 훅이 아니라 메인 세션의 백그라운드 Bash 가 부른다(입력은 인자 · stdin 없음)
        try:
            return keepalive_hold(list(argv[2:4]))
        except Exception as exc:
            print("STOP 오류 %s" % type(exc).__name__)
            return 0
    if mode == "keepalive-beat":            # (0.5.x 호환) 예전 haiku 에이전트가 부른다 — 새로 켜면 id 가 바뀌어 STOP 을 받는다
        try:
            return keepalive_beat(list(argv[2:4]))
        except Exception as exc:
            print("STOP 오류 %s" % type(exc).__name__)
            return 0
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
                f.write("%d %s %s%s\n" % (int(time.time()), mode, type(exc).__name__, _where(exc)))
        except OSError:
            pass
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
