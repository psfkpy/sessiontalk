#!/usr/bin/env python3
"""세션톡 · ChatGPT 웹 Codex(chatgpt.com/codex 클라우드 작업) 연결 도구 — 에이전트가 셸에서 직접 부르는 명령.

    python3 .sessiontalk/st_codexweb.py connect <연결 코드> [<세션톡 주소>]   이 작업을 세션톡에 연결(코드는 1회용 · 화면에 찍지 않는다 ·
                                                                     주소가 오면 그 서버로 붙고 다음부터 그 주소를 쓴다)
    python3 .sessiontalk/st_codexweb.py wait [--max-min N] [--resume | --auto]
                                                               세션톡 글이 올 때까지 막고 있다가 글·답 번호를 찍고 끝난다
                                                               (--auto = 예약 턴용: 대기가 이미 살아 있거나 꺼 둔 상태면 곧바로 끝난다)
    python3 .sessiontalk/st_codexweb.py keepalive             같은 채팅 예약(automations_create) 인자를 JSON 으로 찍는다
    python3 .sessiontalk/st_codexweb.py off                   대기 끔 표시(예약 턴이 대기를 다시 켜지 않는다) + 예약 끄기 안내
    python3 .sessiontalk/st_codexweb.py reply <답 번호> <<'ST_REPLY_END'
    (답 글)
    ST_REPLY_END                                               그 글에 한 번만 답한다(답은 표준 입력 · 따옴표 걱정 없음)
    python3 .sessiontalk/st_codexweb.py status | leave | version

〔웹 Codex 사실 — 지시 근거〕
  · 웹 Codex 는 플러그인 훅을 돌리지 않는다 → 이 도구는 훅 없이 에이전트가 부르는 평범한 명령이다.
  · 에이전트 인터넷은 기본 꺼짐 — 사용자가 환경 설정에서 허용 도메인(sessiontalk.app — 예전 3-38-60-10.sslip.io)을 더해야 본체에 닿는다.
  · 같은 작업의 VM·파일은 후속 메시지 사이에 약 7일 남는다 → 상태는 저장소 작업 폴더(.sessiontalk/state/)에 둔다.
  · 셸 `sleep 120` 이 끝까지 돌았다(30초 끊김 없음) → wait 는 기본 10분 막고 있는다.
  · 바깥에서 작업을 깨울 길은 없지만, 그 채팅 안의 예약(automations_create · thread_mode existing_chat · 최소 10분 간격)이
    사용자 입력 없이 같은 채팅·같은 컨테이너에 턴을 연다(실측 2026-12-18) → 턴이 끝나도 예약 턴이 `wait --auto` 로 대기를 다시 켠다.
상태·잠금·재시도·결속·상한은 같은 폴더 stplugin.py(공통 부품 사본 — 고치지 않는다)가 한다.
"""
import os
import random
import re
import sys
from urllib.parse import urlsplit
import time

# 도구 판 — 공개 저장소의 같은 파일 머리(첫 8KB 안)에서 이 줄을 읽어 새 판이 있는지 본다(status). 판을 올릴 때 이 값만 올린다.
TOOL_VERSION = "0.7.12"
UPDATE_SRC_DEFAULT = "https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/codexweb"
VERSION_RE = re.compile(r'^TOOL_VERSION = "([0-9]+(?:\.[0-9]+)*)"', re.M)
VERSION_CHECK_S = 2.0        # 새 판 확인 상한 — 에이전트 인터넷에 raw.githubusercontent.com 이 없으면 곧바로 실패하고 넘어간다

HERE = os.path.dirname(os.path.abspath(__file__))
# 상태 폴더: 지정이 없으면 이 도구 옆 state/ — 저장소 작업 폴더라 같은 작업의 후속 메시지 사이에 남는다.
# ($HOME 이 후속 사이에 남는지는 〔미확인〕이라 기대지 않는다.) state/.gitignore("*") 로 커밋·PR 에 섞이지 않게 한다.
LOCAL_HOME = os.path.join(HERE, "state")
if not os.environ.get("SESSIONTALK_HOME"):
    os.environ["SESSIONTALK_HOME"] = LOCAL_HOME
sys.path.insert(0, HERE)
import stplugin as S  # noqa: E402

# 공통 부품이 받는 엔진 이름은 claude·codex·grok 셋뿐(고치지 않는다) — 세션 키를 "cw-"+난수로 둬 Codex CLI 세션 키(uuid)와 겹치지 않게 한다.
ENGINE = "codex"
KEY_PREFIX = "cw-"
KEY_FILE = "codexweb.json"
WAIT_DEFAULT_MIN = 10.0
WAIT_MAX_MIN = 115.0
REPLY_ID_RE = re.compile(r"^d[0-9a-f]{12}$")
TIMEOUT_LINE = "대기 시간 끝 — 같은 명령을 다시 실행해 계속 기다리세요"
# (0.7.5 · 과제 23) wait 는 «앞에서 끝까지» — 12-22 실측: wait 가 글을 찍은 뒤 Codex 가 그 출력을 거두지 않고 턴을 끝냈다
# (확인 대기 1건 · 돌고 있는 대기 없음). 명령 도구가 먼저 돌아오거나 백그라운드로 두면 출력이 읽히지 않는다 → 모든 «wait 를 실행» 안내에 붙인다.
FOREGROUND = ("이 명령은 앞에서 실행해 끝날 때까지 기다리고 출력을 끝까지 읽으세요 — 백그라운드로 돌리지 말고, 출력을 읽기 전에 턴을 끝내지 마세요"
              "(명령 도구가 먼저 돌아와 실행 중인 세션을 주면 그 세션의 출력을 끝까지 읽어 오세요). "
              "글이 나오면 reply 로 답한 뒤 곧바로 wait 를 다시 실행하세요.")
WAIT_START = "세션톡 대기 중(최대 %g분 · 글이 오면 곧바로 끝남) — " + FOREGROUND
REDELIVER = "[앞에서 답하지 않은 글을 다시 꺼냅니다 — 아래 블록의 답 번호로 한 번만 답하세요]"
# (0.7.6 · 과제 23 «기계적 보장») 찍은 글의 임대 — 이 시간 안에 reply 가 없으면 다음 wait(예약 턴 포함)가 그 글을 «다시 낼 글» 로 되돌려
# 새 회차로 다시 찍는다(공통 부품 requeue_stale · 6A P-1 그대로). 회차가 offer_max(3)에 닿으면 본체에 ack failed(unconfirmed) —
# 본체는 실패 3회(FAIL_MAX)까지 다시 주고, 그 뒤 화면에 «답하지 못함». 10분 = 같은 채팅 예약 간격(KEEPALIVE_EVERY_MIN):
# AI 가 한 번 놓쳐도 다음 예약 턴이 기계적으로 그 글을 다시 꺼낸다. 「AI 가 답을 쓰는 중」 은 알 길이 없어(훅 없음) 시간으로만 판정한다.
REOFFER_S = 10 * 60.0
# 사용자에게 보이는 명령은 /sessiontalk 한 벌(Claude Code·Grok 웹과 같다). 옛 말(«세션톡 연결 <코드>»·«세션톡 대기 모드»·«세션톡 대기 끝»)은
# AGENTS.md 가 같은 뜻으로 받아 준다 — 안내 문구에는 /sessiontalk 꼴만 쓴다.
CONNECT_WORDS = "/sessiontalk <코드>"
WAIT_ON_WORDS = "/sessiontalk wait"
WAIT_OFF_WORDS = "/sessiontalk wait off"
CAPS = {"idle_receive": False, "env": "web"}   # (0.7.8) env = 실행 환경 신고(Codex 웹) —      # 쉬는 창 수신 수단 없음 — 대기는 wait 가 도는 동안만(턴이 끝나면 예약 턴이 다시 켠다)
OFF_FILE = "codexweb_off.json"      # «대기 끔» 표시 — 있으면 예약 턴(wait --auto)이 대기를 다시 켜지 않는다
HEARTBEAT_S = 15.0                  # 대기 중인 wait 가 «살아 있음» 을 적는 간격
ALIVE_STALE_S = 60.0                # 이보다 오래 적지 않은 wait 는 죽은 것으로 본다
KEEPALIVE_TITLE = "sessiontalk keepalive"
# ── 기계 점검 표식(0.7.11 · 12-28 회장님 설계 «체크리스트 강제형») — 각 단계가 실제로 성공했을 때만 도구가 «ST-OK …» 한 줄을 찍는다.
#   연결 덩어리·AGENTS.md 가 «세 줄을 그대로 붙여 보고 · 없으면 ‹미완료 — 그 단계 다시›» 를 요구한다. 사용자는 세 줄로 완료를 확인한다.
#   ① connect 성공 → ST_OK_CONNECT ② 예약을 만든(켠) 뒤 AI 가 돌려받은 예약 id 로 keepalive-ok → ST_OK_KEEPALIVE(예약 턴이 실제로 오면 저절로 확인)
#   ③ wait 가 대기에 들어감 → ST_OK_WAIT. ②가 확인되지 않은 채 wait 를 돌리면 ST_MISSING_KA 를 함께 찍는다(대기는 계속 — 막지 않는다).
#   훅이 없는 플랫폼이라 AI 가 지시를 어기는 것을 막을 수는 없다 — 빠진 단계를 눈과 출력으로 드러내는 것까지(완전 기계 = Codex CLI).
ST_OK_CONNECT = "ST-OK connect"
ST_OK_KEEPALIVE = "ST-OK keepalive (예약 id %s)"
ST_OK_WAIT = "ST-OK wait alive (대기 시작 %s · 최대 %g분)"
ST_MISSING_KA = ("ST-MISSING keepalive — 미완료: ② 예약 단계가 확인되지 않았습니다. 이 대기가 끝나면 «미완료 — ②단계 다시» 라고 쓰고 "
                 "`%s keepalive` 가 찍는 인자로 automations_create(이미 있으면 automations_update 로 is_enabled true) → "
                 "돌려받은 예약 id 로 `%s keepalive-ok <예약 id>` 를 실행한 뒤 wait 를 다시 실행하세요.")
KA_ID_RE = re.compile(r"^[A-Za-z0-9_.:\-]{1,100}$")
CHECKLIST = ("점검 — 각 단계 직후 채팅에 그대로 한 줄씩 붙이세요: [x] 연결됨: «ST-OK connect» 줄 · [x] 예약 생성·켜짐: «ST-OK keepalive …» 줄 · "
             "[x] 자가점검: selftest 의 «✅ …» 또는 «❌ E-… » 줄 · [x] wait 실행·출력 끝까지 읽음: «ST-OK wait alive …» 줄. "
             "ST-OK 줄이 없는 단계가 있거나 «ST-MISSING» 이 찍히면 «미완료 — ②단계 다시» 처럼 쓰고 그 단계를 다시 실행하세요. "
             "selftest 가 «❌» 면 그 줄을 사용자에게 그대로 보여 주고 그 줄의 «다음:» 을 하세요. 출력을 끝까지 읽기 전에 턴을 끝내지 마세요.")
STAY_NEXT = ("[세션톡 상주 — 사용자가 이미 요청했습니다 · 확인을 묻지 마세요] 지금 바로 «실제로 실행»: "
             "② 위 인자 그대로 mcp__codex_apps__automations_create 를 한 번 호출하세요(이 채팅에 «%s» 예약이 이미 있으면 automations_update 로 "
             "is_enabled true) → 돌려받은 예약 id 로 `%s keepalive-ok <예약 id>` 실행(«ST-OK keepalive» 줄) "
             "③ `%s selftest` 실행(자가점검 — 결과 줄을 사용자에게 그대로 보고) "
             "④ `%s wait` 를 실행하고 그 출력의 안내를 따르세요(그 명령이 끝나면 출력대로 같은 명령을 다시 실행 · «ST-OK wait alive» 줄). "
             "사용자는 /sessiontalk wait · keepalive 를 따로 칠 필요가 없습니다. " + CHECKLIST + " " + FOREGROUND)
CONNECTED_NEXT = ("사용자가 이미 24시간 상주를 요청했습니다 — 확인을 묻지 말고 지금 바로 «실제로 실행»: "
                  "② `%s keepalive` 가 찍는 인자로 automations_create(이 채팅에 «%s» 예약이 이미 있으면 automations_update 로 켜기) → "
                  "돌려받은 예약 id 로 `%s keepalive-ok <예약 id>` 실행 "
                  "③ `%s selftest` 실행(자가점검 — 결과 줄을 사용자에게 그대로 보고) "
                  "④ `%s wait` 를 실행하고 그 출력의 안내를 따르세요. " + CHECKLIST + " " + FOREGROUND)
KEEPALIVE_EVERY_MIN = 10            # 웹 Codex 예약의 최소 간격(실측: 10분 미만은 받지 않는다)
# ── 대기 공백 좁히기(0.7.10 · 12-27 회장님 지적 «원래 즉시 됐다» · PM 실측: 대기 중 글 7초 · 대기 사이 공백에 온 글 최대 약 10분) ──
# 0.7.9 까지: wait 기본 10분 = 예약 간격 10분. 예약 턴이 10분 대기를 마치고 턴을 끝내면(실측 «10분 18초 작업함») 그사이 지난 예약 눈금은
# 그 턴이 돌던 중이라 새 턴을 열지 못했고(공백이 다음 눈금까지 ≈ 9분 40초 — 실측 «약 10분 뒤 가져감» 과 맞음), 다음 눈금까지 아무도 조회하지 않았다.
# 0.7.10: --max-min 을 주지 않은 wait 는 «다음 예약 눈금 TICK_MARGIN_S 전» 에 끝난다(예약 눈금 = keepalive_spec 의 10분 눈금 · 에포크 600초 배수).
#   AI 가 같은 턴에서 wait 를 다시 돌리면 공백 0(규칙 2 그대로) · 턴을 끝내면 곧 오는 눈금이 새 예약 턴을 연다(공백 ≈ 여유 − 마무리 + 턴 시작).
#   한 번의 대기가 MIN_WAIT_S 보다 짧아지면 그다음 눈금까지. 실제 공백은 대기 구간 기록(WAIT_LOG)으로 재고 status 가 수치로 보여 준다.
TICK_S = KEEPALIVE_EVERY_MIN * 60
TICK_MARGIN_S = 45.0                # 근거: 실측 예약 턴 «10분 18초» = 대기 10분 + 마무리 18초 → 여유를 그 두 배 남짓
MIN_WAIT_S = 60.0
WAIT_LOG_KEEP_S = 48 * 3600.0       # 대기 구간 기록을 이만큼 남긴다(공백 수치 = 최근 24시간)
# ── 상주 재기동(0.7.1 · 회장님 지시 2026-12-19 «맥스 시간이 끝나면 다시 켜서 24시간 상주») ──
# 상주가 끝나는 지점과 이 판의 재기동 규칙(전부 출력 줄 + AGENTS.md 규칙 · 종료 코드는 0 그대로 — 0 아닌 값은 에이전트가 «실패» 로 읽고 되풀이한다):
#   ① wait 한 번의 시간 끝(기본 10분 · 상한 WAIT_MAX_MIN) → TIMEOUT_LINE → 같은 명령 다시(0.7.0 그대로)
#   ② 턴이 끝남(이유 무관 · 턴 길이 상한은 〔미실측〕) → 같은 채팅 예약 턴이 wait --auto 로 다시 켬(0.7.0 그대로)
#   ③ 예약 자체가 사라지거나 꺼짐 — 만료 기한이 있는지 〔미확인〕(코드·문서 근거 없음 · 실측은 1회 재기동뿐). 턴이 끝난 뒤에는 고칠 길이 없으므로,
#      대기가 도는 동안 AUTOMATION_CHECK_S 마다 한 번 TIMEOUT_LINE 뒤에 «예약 점검» 을 붙여 에이전트가 peek → 없으면 만들고·꺼졌으면 켠다.
#   ④ 하루 자동 답 상한(daily_max) — 0.7.0 은 대기를 멈추고 예약까지 끄게 해 그날로 상주가 끝났다. 하루 상한은 UTC 날짜가 바뀌면 저절로 풀리므로
#      이제는 글을 꺼내지 않은 채 계속 기다린다(턴 유지 · 예약 유지) → 날짜가 바뀌면 같은 wait 가 이어서 꺼낸다.
#   ⑤ 연속 자동 답 상한(consecutive_max) — 사람의 입력이 있어야 풀리는 안전장치라 종전대로 멈춘다(회장님 결정 사항 · README).
#   ⑥ 연결 없음·재연결 필요·대기 끔(off)·leave — 재기동하지 않는다(종전대로 예약을 끄게 한다).
AUTOMATION_CHECK_S = WAIT_MAX_MIN * 60.0   # 115분 — 근거: wait 한 번의 상한과 같은 값(= Claude 깨어 있기 재무장 주기 KEEPALIVE_HOLD_S 6900초)
KA_FILE = "codexweb_keepalive.json"        # 상주 기록(예약 점검 시각·예약 턴 재기동 횟수) — 토큰 없음
RC_USAGE = 2                        # 사용법 오류(모르는 명령·잘못된 인자)
RC_FAIL = 1                         # 예외로 실패(같은 명령을 다시)


def out(line):
    """사람·모델에게 나가는 모든 줄 — 토큰·연결 코드는 가린다."""
    print(S._CODE_PAT.sub("[가림]", S.scrub(line)))


def _self_cmd():
    if HERE.replace(os.sep, "/").endswith("/.sessiontalk"):
        return "python3 .sessiontalk/st_codexweb.py"
    import shlex
    return "python3 " + shlex.quote(os.path.join(HERE, "st_codexweb.py"))


def _guard_state_dir():
    """기본 상태 폴더면 .gitignore("*") 를 둔다 — 토큰 파일이 커밋·PR 에 들어가지 않게."""
    if os.path.abspath(S.home()) != os.path.abspath(LOCAL_HOME):
        return
    try:
        S.ensure_dir(LOCAL_HOME)
        gi = os.path.join(LOCAL_HOME, ".gitignore")
        if not os.path.exists(gi):
            with open(gi, "w", encoding="utf-8") as f:
                f.write("*\n")
    except OSError:
        pass


def _key(create=False):
    path = os.path.join(S.home(), KEY_FILE)
    k = (S.read_json(path, {}) or {}).get("key")
    if isinstance(k, str) and S.KEY_RE.match(k) and k.startswith(KEY_PREFIX):
        return k
    if not create:
        return None
    k = KEY_PREFIX + os.urandom(8).hex()
    S.write_json(os.path.join(S.ensure_dir(S.home()), KEY_FILE), {"key": k, "ts": time.time()})
    return k


def _session():
    k = _key()
    if not k:
        return None
    try:
        sess = S.Session(ENGINE, k)
    except ValueError:
        return None
    return sess if sess.active() else None


def _opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        if i + 1 < len(args):
            return args[i + 1]
    return default


NOT_CONNECTED = ("세션톡에 연결돼 있지 않습니다 — 대기를 멈추고 턴을 끝내세요. "
                 "사용자에게: 세션톡 화면에서 연결 코드를 받아 이 작업에 «%s» 를 보내라고 알려 주세요." % CONNECT_WORDS)
RELINK = ("세션톡 연결이 바뀌어(계정·주소 변경) 다시 연결해야 합니다 — 대기를 멈추고 턴을 끝내세요. "
          "사용자에게: 새 연결 코드로 «%s» 를 보내라고 알려 주세요." % CONNECT_WORDS)


# ───────────── connect · status · leave ─────────────
def cmd_connect(args):
    code = args[0].strip() if args else ""
    url = args[1].strip() if len(args) > 1 else ""          # (0.7.3) 연결 줄에 함께 온 세션톡 주소
    _guard_state_dir()
    if code and not S.CODE_RE.match(code):
        out("세션톡 연결 실패: 연결 코드 형식이 아닙니다(stc_ 로 시작) — 세션톡 화면에서 다시 복사해 «%s» 로 보내 주세요"
            % CONNECT_WORDS)
        return 0
    key = _key(create=True)
    res = S.run_command(ENGINE, key, (code + " " + url).strip(), os.getcwd(), capabilities=CAPS)
    line = res.get("line") or "세션톡: 처리했습니다"
    sess = S.Session(ENGINE, key)
    if res.get("ok") and sess.active():
        # 사용자가 직접 보낸 연결 요청 = 사용자 활동 — 연속 자동 답 계수를 0 으로(공통 부품의 사용자 턴 경계)
        S.user_prompt(ENGINE, key, None)
        sess.log("cw_connect")
        _set_off(False)
        _ka_mark(check_at=time.time())       # 곧바로 keepalive 로 예약을 건다 — 점검은 AUTOMATION_CHECK_S 뒤부터
        out(line)
        out(ST_OK_CONNECT)                   # (0.7.11) 기계 점검 표식 ① — 연결이 실제로 성공했을 때만
        # (0.7.4) 지시형 — «한 번에 연결» 은 작업 중간에 설치해 AGENTS.md 의 규칙 5 가 이 턴의 지침에 없을 수 있다.
        #   «다음: …» 만으로는 예약 만들기를 «사용자 확인이 필요한 일» 로 보고 되물었다(회장님 12-22) → 이미 요청했음을 분명히.
        out(CONNECTED_NEXT % (_self_cmd(), KEEPALIVE_TITLE, _self_cmd(), _self_cmd(), _self_cmd()))
        out("사용자 안내: 대기 끄기 %s · 다시 켜기 %s · 상태 /sessiontalk status · 떠나기 /sessiontalk leave"
            % (WAIT_OFF_WORDS, WAIT_ON_WORDS))
    else:
        out(line)
        if res.get("code") == "code_invalid":           # (0.7.2) 다른 서버에 연결을 시도했을 때가 많다 — 어느 서버로 갔는지 알려 준다
            host = urlsplit(url or S.load_config().get("base_url") or "").netloc or "(주소 없음)"
            out("연결을 시도한 세션톡: %s — 연결 코드를 받은 세션톡 화면의 주소와 다르면, 그 화면의 연결 줄"
                "(/sessiontalk <코드> <주소>)을 그대로 복사해 새 코드로 다시 연결하세요." % host)
    return 0


def _vtuple(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return ()


def remote_version(timeout=VERSION_CHECK_S):
    """공개 저장소(또는 SESSIONTALK_SRC)의 도구 판 — 모르면 None. 막지 않는다(짧은 상한 · 어떤 실패도 None)."""
    if os.environ.get("SESSIONTALK_UPDATE_CHECK", "1") == "0":
        return None
    src = os.environ.get("SESSIONTALK_SRC") or UPDATE_SRC_DEFAULT
    try:
        if src.startswith("http://") or src.startswith("https://"):
            import urllib.request
            req = urllib.request.Request(src.rstrip("/") + "/scripts/st_codexweb.py",
                                         headers={"Range": "bytes=0-8191", "User-Agent": "sessiontalk-codexweb/" + TOOL_VERSION})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                head = r.read(8192).decode("utf-8", "replace")
        else:
            with open(os.path.join(src, "scripts", "st_codexweb.py"), encoding="utf-8") as f:
                head = f.read(8192)
    except Exception:
        return None
    m = VERSION_RE.search(head)
    return m.group(1) if m else None


def version_line():
    """«도구 판 X» + (새 판이 있으면) 안내 한 줄. 새 작업은 설치 스크립트가 늘 최신을 깔므로 보통은 아무 말도 덧붙지 않는다."""
    line = "세션톡 도구 판 %s" % TOOL_VERSION
    rv = remote_version()
    if rv and _vtuple(rv) > _vtuple(TOOL_VERSION):
        line += (" — 새 판 %s 이 있습니다: 새 작업을 열면 설치 스크립트가 새 판을 깝니다"
                 "(지금 바꾸려면 설치 한 줄을 다시 실행)" % rv)
    return line


def cmd_version(_args):
    print(TOOL_VERSION)
    return 0


def cmd_status(_args):
    key = _key()
    if not key:
        out("세션톡: 연결되지 않음 — 세션톡 화면에서 연결 코드를 받아 «%s» 를 보내세요" % CONNECT_WORDS)
    else:
        out(S.status(ENGINE, key).get("line") or "세션톡: 상태를 읽지 못했습니다")
        out(keepalive_line())
        out(gap_line())
    out(version_line())
    return 0


def cmd_leave(_args):
    key = _key()
    if not key:
        out("세션톡: 이 작업은 연결돼 있지 않습니다")
        return 0
    res = S.leave(ENGINE, key)
    if res.get("ok"):
        try:
            os.unlink(os.path.join(S.home(), KEY_FILE))
        except OSError:
            pass
        _set_off(True)
    out(res.get("line") or "세션톡: 처리했습니다")
    if res.get("ok"):
        out("이 채팅의 예약 «%s» 이 있으면 automations_update 로 끄세요(is_enabled false)." % KEEPALIVE_TITLE)
    return 0


# ───────────── wait · reply (grokweb st_cursor.py 의 검증된 설계를 훅 없이) ─────────────
def _open_delivery(st):
    """앞선 wait 가 찍었는데 아직 답이 없는 글 — 같은 답 번호로 다시 찍는다(멱등)."""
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
        "1) 위 글에 보낸 사람의 언어로 간결하게 답을 쓰고, 아래 명령으로 보내세요(답은 heredoc 안에 — 따옴표·줄바꿈 그대로 됩니다):",
        "%s reply %s <<'ST_REPLY_END'" % (cmd, did),
        "(여기에 답)",
        "ST_REPLY_END",
        "2) 보낸 뒤 바로 다시 기다리세요: %s wait — 앞에서 실행해 끝날 때까지 기다려 출력을 읽으세요(백그라운드 금지)" % cmd,
        "사용자가 «%s» 라고 하기 전에는 스스로 턴을 끝내지 마세요." % WAIT_OFF_WORDS,
        "===== 끝 ====="])


def _cap_line(kind, cfg):
    head = ("하루 자동 답 상한(%d)" % int(cfg.get("daily_max", 100)) if kind == "daily"
            else "연속 자동 답 상한(%d)" % int(cfg.get("consecutive_max", 8)))
    return ("세션톡 %s에 닿아 받은 글을 더 꺼내지 않습니다 — 대기를 멈추고 턴을 끝내세요. "
            "사용자에게: 계속하려면 이 작업에 «%s» 를 보내라고 알려 주세요(그 뒤 `%s wait --resume` 으로 상한이 풀립니다)."
            % (head, WAIT_ON_WORDS, _self_cmd()))


# ───────────── 깨어 있기: 대기 살아 있음 · 대기 끔 표시 · 예약 ─────────────
AUTO_DISABLE = (" 예약 턴이라면: 이 채팅의 예약 «%s» 을 automations_update 로 끄세요(is_enabled false) — "
                "사용자가 다시 /sessiontalk wait 를 보내면 켭니다." % KEEPALIVE_TITLE)
AUTO_NOT_CONNECTED = NOT_CONNECTED + AUTO_DISABLE
AUTO_OFF = ("세션톡 대기는 꺼 둔 상태입니다(/sessiontalk wait off) — 이 예약 턴은 아무것도 하지 말고 끝내세요."
            + AUTO_DISABLE)
AUTO_ALIVE = "세션톡 대기 살아 있음 — 이 예약 턴은 아무것도 하지 말고 «대기 살아 있음» 한 줄만 답하고 끝내세요."


def _owner_path(sess):
    return os.path.join(sess.dir, "cliwait.json")


def _beat(sess, nonce):
    """내가 대기 주인일 때만 «살아 있음» 시각을 새로 적는다(잠금 안 — 이어받은 새 wait 의 기록을 덮지 않는다)."""
    with sess.locked(timeout=1.0) as held:
        if not held:
            return
        rec = S.read_json(_owner_path(sess), {}) or {}
        if rec.get("nonce") == nonce:
            rec["ts"] = time.time()
            S.write_json(_owner_path(sess), rec)


def _release_owner(sess, nonce):
    with sess.locked(timeout=1.0) as held:
        if not held:
            return
        rec = S.read_json(_owner_path(sess), {}) or {}
        if rec.get("nonce") == nonce:
            rec["ts"] = 0
            S.write_json(_owner_path(sess), rec)


def _pid_is_wait(pid):
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, ValueError, TypeError, OverflowError):
        return False
    except PermissionError:
        pass
    try:
        with open("/proc/%d/cmdline" % int(pid), "rb") as f:
            cmd = f.read()
    except OSError:
        return True                 # /proc 이 없는 곳 — 살아 있는 pid 로만 판정
    return b"st_codexweb" in cmd


def wait_alive(sess, now=None):
    """다른 wait 가 지금 돌고 있나 — 기록된 pid 가 살아 있는 st_codexweb 프로세스이고 «살아 있음» 이 ALIVE_STALE_S 안."""
    now = time.time() if now is None else now
    rec = S.read_json(_owner_path(sess), {}) or {}
    try:
        age = now - float(rec.get("ts") or 0)
    except (TypeError, ValueError):
        return False
    if not 0 <= age <= ALIVE_STALE_S:
        return False
    return rec.get("pid") != os.getpid() and _pid_is_wait(rec.get("pid"))


def _ka_path():
    return os.path.join(S.home(), KA_FILE)


def _ka_rec():
    rec = S.read_json(_ka_path(), {})
    return rec if isinstance(rec, dict) else {}


def _ka_mark(bump=None, **fields):
    """상주 기록 고치기(실패해도 무시 — 표시·점검 주기용). bump = 1 늘릴 칸 이름."""
    try:
        rec = _ka_rec()
        if bump:
            rec[bump] = int(rec.get(bump) or 0) + 1
        rec.update(fields)
        S.write_json(os.path.join(S.ensure_dir(S.home()), KA_FILE), rec)
    except (OSError, ValueError, TypeError):
        pass


def _hm(ts):
    return time.strftime("%m-%d %H:%M UTC", time.gmtime(ts)) if ts else "없음"


AUTOMATION_CHECK = ("예약 점검(약 %d분마다 한 번): 이 채팅에 예약 «%s» 이 있고 켜져 있는지 automations_peek 로 보세요 — 없으면 `%s keepalive` 가 "
                    "찍는 인자로 mcp__codex_apps__automations_create 를 한 번 부르고, 꺼져 있으면 automations_update 로 켜세요(is_enabled true). "
                    "있고 켜져 있으면 아무것도 하지 않습니다. 예약은 턴이 끝난 뒤 이 채팅을 다시 여는 유일한 수단이고 만료가 있는지 확인되지 않아 "
                    "대기가 도는 동안 미리 살려 둡니다. 그런 뒤 곧바로 wait 를 다시 실행하세요.")
CONSECUTIVE_NOTE = ("연속 자동 답 상한(%d)에 닿아 받은 글을 잠시 꺼내지 않습니다(옛 공통 부품) — 예약은 그대로 두고, 턴을 끝내지 말고 "
                    "같은 명령으로 계속 기다리세요.")
DAILY_NOTE = ("하루 자동 답 상한(%d)에 닿아 받은 글은 UTC 날짜가 바뀐 뒤부터 꺼냅니다 — 예약은 그대로 두고, 턴을 끝내지 말고 "
              "같은 명령으로 계속 기다리세요.")


def _off_path():
    return os.path.join(S.home(), OFF_FILE)


def _is_off():
    return bool((S.read_json(_off_path(), {}) or {}).get("off"))


def _set_off(flag):
    if flag:
        S.write_json(os.path.join(S.ensure_dir(S.home()), OFF_FILE), {"off": True, "ts": time.time()})
    elif os.path.exists(_off_path()):
        try:
            os.unlink(_off_path())
        except OSError:
            pass


def keepalive_spec(now=None):
    """같은 채팅 예약(automations_create) 인자 — 첫 실행은 다음 10분 눈금(최소 5분 뒤) · 10분마다."""
    now = time.time() if now is None else now
    step = KEEPALIVE_EVERY_MIN * 60
    start = (int(now) // step + 1) * step
    if start - now < 300:
        start += step
    dt = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(start))
    root = os.path.dirname(HERE) if HERE.replace(os.sep, "/").endswith("/.sessiontalk") else os.getcwd()
    import shlex
    prompt = ("SessionTalk keepalive (scheduled turn). Run exactly: cd %s && python3 .sessiontalk/st_codexweb.py wait --auto "
              "— then follow the SessionTalk section of AGENTS.md, rule 5 (scheduled keepalive turn). "
              "If it says the wait is alive or turned off, do nothing else and end this turn."
              % shlex.quote(root))
    return {"title": KEEPALIVE_TITLE, "thread_mode": "existing_chat", "timing_mode": "exact_schedule",
            "schedule": "BEGIN:VEVENT\nDTSTART:%s\nRRULE:FREQ=MINUTELY;INTERVAL=%d\nEND:VEVENT" % (dt, KEEPALIVE_EVERY_MIN),
            "prompt": prompt}


def keepalive_line(now=None):
    """상주 상태 한 줄 — 대기 켬/끔 · 지금 대기가 도는지 · 예약 턴이 대기를 다시 켠 횟수 · 예약 점검 안내 횟수."""
    now = time.time() if now is None else now
    sess, rec = _session(), _ka_rec()
    if _is_off():
        head = "대기 꺼 둠(%s 로 다시 켬)" % WAIT_ON_WORDS
    else:
        head = "대기 켬 · 지금 대기 %s" % ("도는 중" if sess is not None and wait_alive(sess, now) else "없음(다음 예약 턴이 다시 켬 · 최대 %d분)" % KEEPALIVE_EVERY_MIN)
    return ("세션톡 깨어 있기: %s · 예약 턴 재기동 %d회(마지막 %s) · 예약 점검 안내 %d회(마지막 %s) · 하루 상한 대기 %d회"
            % (head, int(rec.get("auto_starts") or 0), _hm(float(rec.get("auto_last") or 0)),
               int(rec.get("checks") or 0), _hm(float(rec.get("check_at") or 0)), int(rec.get("daily_waits") or 0)))


def aligned_deadline(now=None):
    """(0.7.10) --max-min 없는 wait 의 끝 시각 = 다음 예약 눈금 TICK_MARGIN_S 전(그때까지 MIN_WAIT_S 가 안 되면 그다음 눈금)."""
    now = time.time() if now is None else now
    tick = (int(now) // TICK_S + 1) * TICK_S
    while tick - TICK_MARGIN_S - now < MIN_WAIT_S:
        tick += TICK_S
    return tick - TICK_MARGIN_S


def _wait_log(start, end, why):
    """대기 구간 하나 [시작, 끝, 끝난 까닭] 을 상주 기록에 더한다(공백 수치용 · 토큰 없음 · 실패해도 무시)."""
    try:
        rec = _ka_rec()
        wins = [w for w in (rec.get("waits") or []) if isinstance(w, list) and len(w) == 3 and end - float(w[1]) <= WAIT_LOG_KEEP_S]
        wins.append([round(start, 1), round(end, 1), why])
        rec["waits"] = wins[-600:]
        S.write_json(os.path.join(S.ensure_dir(S.home()), KA_FILE), rec)
    except (OSError, ValueError, TypeError):
        pass


def gap_stats(wins, now=None, span_s=24 * 3600.0):
    """최근 span_s 동안 대기 구간 사이의 공백(앞 구간 끝 → 다음 구간 시작) — (공백 수, 중앙값 초, 최대 초, 대기로 덮인 비율)."""
    now = time.time() if now is None else now
    ws = sorted((float(a), float(b)) for a, b, _w in wins if now - float(b) <= span_s)
    if not ws:
        return 0, 0.0, 0.0, 0.0
    gaps, covered, cur_s, cur_e = [], 0.0, ws[0][0], ws[0][1]
    for a, b in ws[1:]:
        if a > cur_e:
            gaps.append(a - cur_e)
            covered += cur_e - cur_s
            cur_s, cur_e = a, b
        else:
            cur_e = max(cur_e, b)
    covered += cur_e - cur_s
    total = max(1.0, ws[-1][1] - ws[0][0])
    gs = sorted(gaps)
    med = gs[len(gs) // 2] if gs else 0.0
    return len(gs), med, (gs[-1] if gs else 0.0), covered / total


def gap_line(now=None):
    n, med, mx, cov = gap_stats(_ka_rec().get("waits") or [], now)
    if not n and not cov:
        return "대기 공백(최근 24시간): 기록 없음"
    return "대기 공백(최근 24시간): %d회 · 중앙값 %d초 · 최대 %d초 · 대기로 덮인 시간 %d%%" % (n, round(med), round(mx), round(cov * 100))


def cmd_keepalive(_args):
    import json
    if _session() is None:
        out(NOT_CONNECTED)
        return 0
    _ka_mark(check_at=time.time())           # 지금 예약을 걸거나 켠다 — 점검은 AUTOMATION_CHECK_S 뒤부터
    out("세션톡 깨어 있기 예약 — 이 채팅에 같은 제목(%s)의 예약이 이미 있으면(automations_peek) 새로 만들지 말고 "
        "automations_update 로 켜세요(is_enabled true). 없으면 아래 인자 그대로 mcp__codex_apps__automations_create 를 한 번 부르세요"
        "(schedule 의 \\n 은 실제 줄바꿈):" % KEEPALIVE_TITLE)
    print(json.dumps(keepalive_spec(), ensure_ascii=False, indent=1))
    out("예약을 만든(또는 켠) 뒤 돌려받은 예약 id 로 `%s keepalive-ok <예약 id>` 를 실행하세요 — «ST-OK keepalive» 줄이 그 확인입니다." % _self_cmd())
    return 0


def ka_confirmed():
    rec = _ka_rec()
    return bool(rec.get("ka_ok_id") or rec.get("ka_ok_auto"))


# ── 설치 자가점검(0.7.11 · 12-28 회장님 «폴링 체크가 정상이면 사용 가능, 아니면 에러코드») ──
# 네 가지를 실제로 확인한다: ① 서버 도달 ② 연결(토큰·세션 등록 — 본체가 이 토큰을 받음) ③ 예약 확인(keepalive-ok 또는 실제 예약 턴)
# ④ 폴링 한 바퀴(wait 와 같은 길 — 본체 받은 글 조회가 응답함). 앞 단계가 실패하면 뒤는 «건너뜀».
# 정직 고지: «지금 이 순간 끝까지 됨» 만 확인한다 — 앞으로 예약 턴이 10분마다 실제로 뜨는지는 ChatGPT(Codex 웹) 소관이라 설치 때 보장할 수 없다.
SELFTEST_OK = "✅ 세션톡 등록·활성화 완료 — 바로 대화 가능"
SELFTEST_NOTE = ("(자가점검은 «지금 끝까지 됨» 만 확인합니다 — 앞으로 예약 턴이 10분마다 실제로 뜨는지는 Codex 웹(ChatGPT)이 정하는 일이라 "
                 "설치 때 보장할 수 없습니다. 완전 기계(훅)는 Codex CLI.)")
SELFTEST_FAIL = {
    "E-NET": "세션톡 서버(%s)에 닿지 않습니다(%s). 다음: Codex 환경 «네트워크 접속 › 추가 허용 도메인» 에 %s 가 있는지 보고 «환경 업데이트» 뒤 "
             "새 채팅에서 연결 덩어리를 다시 붙여 넣으세요.",
    "E-AUTH": "세션톡 연결이 유효하지 않습니다(%s). 다음: 세션톡 화면 더보기 › 연결 › Codex 웹에서 새 연결 코드를 받아 덩어리를 다시 붙여 넣으세요.",
    "E-SCHED": "keepalive 예약이 확인되지 않았습니다. 다음: automations_peek 로 이 채팅의 «%s» 예약을 보고 — 없으면 `%s keepalive` 인자로 "
               "automations_create, 꺼져 있으면 automations_update(is_enabled true) — 돌려받은 예약 id 로 `%s keepalive-ok <예약 id>` 뒤 selftest 를 다시.",
    "E-WAIT": "받은 글 조회(폴링)가 응답하지 않습니다(%s). 다음: 잠시 뒤 selftest 를 다시 — 계속되면 세션톡 운영자에게 이 줄을 알려 주세요.",
}
NET_CODES = ("network", "timeout", "no_base_url", "insecure_url")
AUTH_CODES = ("token_revoked", "unauthorized", "no_token", "needs_relink", "not_registered", "session_unknown", "http_401", "http_403")


def selftest(api=None):
    """[(항목, 'ok'|'fail'|'skip', 설명)], 첫 실패 코드(없으면 None), 실패 사유 줄."""
    items, first, why = [], None, ""
    sess = _session()
    cfg = S.load_config()
    api = api or S.Api(cfg)
    auth = S._auth_raw() or {}
    base = str(auth.get("base_url") or cfg.get("base_url") or "").rstrip("/")
    host = urlsplit(base).netloc or "(주소 없음)"
    # ① 서버 도달 — 인증 없이 아무 경로나: HTTP 응답이 오면(401·404 포함) 닿은 것
    t0 = time.time()
    r = api._call("GET", "/selftest-ping", auth=False, base=base or None, timeout=8.0)
    if not r.get("ok") and r.get("code") in NET_CODES:
        items.append(("서버 도달", "fail", host))
        first, why = "E-NET", SELFTEST_FAIL["E-NET"] % (host, r.get("code"), host)
    else:
        items.append(("서버 도달", "ok", "%s · %d ms" % (host, round((time.time() - t0) * 1000))))
    # ② 연결 — 이 채팅의 세션이 있고 본체가 그 토큰을 받는다(상태 알림 한 번)
    if first:
        items.append(("연결", "skip", ""))
    else:
        st = (sess.state() or {}) if sess is not None else {}
        if sess is None or not sess.active():
            code = "not_registered"
        elif not S.binding_ok(sess, st):
            code = "needs_relink"
        else:
            rr = S.notify_status(sess, api, "waiting", timeout=8.0)
            code = None if rr.get("ok") else str(rr.get("code") or "error")
        if code is None:
            items.append(("연결", "ok", "세션 등록 · 토큰 유효"))
        elif code in NET_CODES:
            items.append(("연결", "fail", code))
            first, why = "E-NET", SELFTEST_FAIL["E-NET"] % (host, code, host)
        else:
            items.append(("연결", "fail", code))
            first, why = ("E-AUTH" if code in AUTH_CODES or code.startswith("http_4") else "E-WAIT"), ""
            why = SELFTEST_FAIL[first] % code
    # ③ 예약 — keepalive-ok 로 적은 예약 id 또는 실제로 온 예약 턴
    rec = _ka_rec()
    if rec.get("ka_ok_id") or rec.get("ka_ok_auto"):
        items.append(("예약", "ok", ("예약 id %s" % rec["ka_ok_id"]) if rec.get("ka_ok_id") else "예약 턴이 실제로 왔음"))
    else:
        items.append(("예약", "fail", "확인 없음"))
        if not first:
            first, why = "E-SCHED", SELFTEST_FAIL["E-SCHED"] % (KEEPALIVE_TITLE, _self_cmd(), _self_cmd())
    # ④ 폴링 한 바퀴 — wait 와 같은 길(본체 받은 글 조회 · 짧은 긴 대기)
    if first in ("E-NET", "E-AUTH"):
        items.append(("폴링", "skip", ""))
    else:
        t1 = time.time()
        rf = S.inbox_fetch(sess, api, 1.0)
        if rf.get("ok"):
            items.append(("폴링", "ok", "본체 응답 %.1f초%s" % (time.time() - t1, " · 받은 글 %d" % rf["new"] if rf.get("new") else "")))
        else:
            code = str(rf.get("code") or "error")
            items.append(("폴링", "fail", code))
            if not first:
                first = "E-NET" if code in NET_CODES else ("E-AUTH" if code in AUTH_CODES else "E-WAIT")
                why = SELFTEST_FAIL[first] % ((host, code, host) if first == "E-NET" else (code,))
    return items, first, why


def cmd_selftest(_args):
    if sess_none_line():
        return 0
    items, first, why = selftest()
    _session().log("cw_selftest", result=first or "ok")
    for i, (name, res, note) in enumerate(items):
        out("  %s %s %s%s" % ("①②③④"[i], name, {"ok": "✓", "fail": "✗", "skip": "· 건너뜀"}[res], (" — " + note) if note else ""))
    if first:
        out("❌ %s — %s" % (first, why))
    else:
        out(SELFTEST_OK)
        rec = _ka_rec()
        out(ST_OK_CONNECT)
        out(ST_OK_KEEPALIVE % (rec.get("ka_ok_id") or "예약 턴 확인"))
        out("ST-OK selftest (서버·연결·예약·폴링)")
    out(SELFTEST_NOTE)
    return 0


def sess_none_line():
    if _session() is None:
        out("❌ E-AUTH — " + SELFTEST_FAIL["E-AUTH"] % "이 채팅은 연결돼 있지 않음")
        out(SELFTEST_NOTE)
        return True
    return False


def cmd_keepalive_ok(args):
    """(0.7.11) ② 확인 — AI 가 automations_create/update 로 돌려받은 예약 id 를 적는다 → «ST-OK keepalive» 한 줄."""
    if _session() is None:
        out(NOT_CONNECTED)
        return 0
    aid = args[0].strip() if args else ""
    if not KA_ID_RE.match(aid):
        out("사용법: keepalive-ok <예약 id> — automations_create(또는 automations_update)가 돌려준 예약 id 를 그대로 주세요")
        return RC_USAGE
    _ka_mark(ka_ok_id=aid, ka_ok_at=time.time(), check_at=time.time())
    out(ST_OK_KEEPALIVE % aid)
    return 0


def cmd_stay_next(_args):
    """(0.7.5) install.sh --stay 의 마지막 줄 — 셸이 못 하는 일(예약 만들기)만 AI 에게 지시형으로."""
    if _session() is None:
        out(NOT_CONNECTED)
        return 0
    out(STAY_NEXT % (KEEPALIVE_TITLE, _self_cmd(), _self_cmd(), _self_cmd()))
    return 0


def cmd_off(_args):
    _set_off(True)
    sess = _session()
    if sess is not None:
        sess.log("cw_off")
    out("세션톡 대기 끔 — 예약 턴이 대기를 다시 켜지 않습니다. 이 채팅의 예약 «%s» 을 automations_update 로 끄세요"
        "(is_enabled false). 사용자에게: «대기 모드 끔 — 다시 켜려면 %s»" % (KEEPALIVE_TITLE, WAIT_ON_WORDS))
    return 0


def cmd_wait(args, sleep=time.sleep):
    aligned = _opt(args, "--max-min", None) is None      # (0.7.10) 기본 대기는 예약 눈금에 맞춰 끝난다
    try:
        max_min = float(_opt(args, "--max-min", WAIT_DEFAULT_MIN))
    except ValueError:
        max_min = -1.0
    if not 0 < max_min <= WAIT_MAX_MIN:
        out("사용법: wait [--max-min N] [--resume | --auto] — N 은 0보다 크고 %g 이하(분)" % WAIT_MAX_MIN)
        return RC_USAGE
    auto = "--auto" in args
    if auto and "--resume" in args:
        out("사용법: --auto(예약 턴) 와 --resume(사용자가 직접 보낸 /sessiontalk wait) 은 함께 쓰지 않습니다")
        return RC_USAGE
    sess = _session()
    if sess is None:
        out(AUTO_NOT_CONNECTED if auto else NOT_CONNECTED)
        return 0
    st = sess.state() or {}
    if not S.binding_ok(sess, st):
        out(RELINK + (AUTO_DISABLE if auto else ""))
        return 0
    if auto:
        if _is_off():
            out(AUTO_OFF)
            return 0
        # (0.7.5 · 과제 23) 답하지 않은 글(찍었지만 reply 가 없어 수신 확인 전)이 있으면 «살아 있는 대기» 가 보여도 이 예약 턴이 이어받아
        # 그 글을 먼저 다시 찍는다. 그 대기는 이미 글을 찍고 끝났거나(출력이 읽히지 않음) 아무도 읽지 않는 자리에 남은 것이다 —
        # 대기는 글을 찍는 순간 끝나므로, 답 안 한 글이 남아 있는데 대기가 돈다는 것은 앞 턴이 그 출력을 거두지 못했다는 뜻이다.
        if _open_delivery(st):
            sess.log("cw_auto_redeliver", delivery=_open_delivery(st))
        elif wait_alive(sess):
            sess.log("cw_auto_skip")
            _ka_mark(check_at=time.time(), ka_ok_auto=time.time())   # 예약 턴이 왔다 = 예약이 살아 있다(② 저절로 확인)
            out(AUTO_ALIVE)
            return 0
        sess.log("cw_auto_start")
        _ka_mark(bump="auto_starts", auto_last=time.time(), check_at=time.time(), ka_ok_auto=time.time())
    else:
        _set_off(False)         # 사용자·에이전트가 대기를 켰다 — «대기 끔» 표시를 지운다
    if "--resume" in args:
        # 사용자가 이 작업에 직접 /sessiontalk wait(«세션톡 대기 모드») 를 보낸 직후에만 — 사용자 활동으로 쳐서 연속 상한 계수를 0 으로.
        # 웹 Codex 에는 «사용자 입력» 훅이 없어 이것이 유일한 신호다(에이전트의 자기 신고 — AGENTS.md 규칙).
        S.user_prompt(ENGINE, sess.key, None)
        sess.log("cw_resume")
    # 둘이 돌면 나중 것이 이어받는다(앞의 것은 조용히 끝남). 글 전달 기록(offer)은 공통 부품의 세션 잠금 안.
    owner = _owner_path(sess)
    nonce = "%d-%s" % (os.getpid(), os.urandom(5).hex())
    ppid0 = os.getppid()
    S.write_json(owner, {"nonce": nonce, "pid": os.getpid(), "ts": time.time()})
    beat_at = time.time()
    sess.log("cw_wait_start", max_min=max_min)
    cfg = S.load_config()
    api = S.Api(cfg)
    try:
        S.notify_status(sess, api, "waiting")
    except Exception:
        pass
    t_start = time.time()
    deadline = aligned_deadline(t_start) if aligned else t_start + max_min * 60.0
    daily_capped = False
    print(WAIT_START % round((deadline - t_start) / 60.0, 1), flush=True)
    out(ST_OK_WAIT % (time.strftime("%H:%M:%S UTC", time.gmtime(t_start)), round((deadline - t_start) / 60.0, 1)))   # (0.7.11) 표식 ③
    if not auto and not ka_confirmed():
        out(ST_MISSING_KA % (_self_cmd(), _self_cmd()))
    sys.stdout.flush()
    why = "exit"
    try:
        why = _wait_loop(sess, owner, nonce, ppid0, beat_at, cfg, api, deadline, daily_capped, sleep)
    finally:
        _wait_log(t_start, time.time(), why)
    return 0


def _wait_loop(sess, owner, nonce, ppid0, beat_at, cfg, api, deadline, daily_capped, sleep):
    """wait 의 본 고리 — 끝난 까닭을 돌려준다(대기 구간 기록용): msg · timeout · gone · takeover · orphan · relink."""
    while True:
        st = sess.state() or {}
        if not st.get("tag") or not st.get("enabled"):
            out(NOT_CONNECTED)
            return "gone"
        if (S.read_json(owner, {}) or {}).get("nonce") != nonce:
            out("다른 대기 명령이 이어받았습니다 — 이 출력은 무시하세요.")
            return "takeover"
        if os.getppid() != ppid0:
            # 부른 셸이 사라졌다(턴이 끝나 남겨진 프로세스) — 아무도 읽지 않는 출력에 글을 꺼내지 않도록 조용히 끝낸다.
            # 대기 기록을 지워 다음 예약 턴이 «살아 있음» 으로 오판하지 않게 한다.
            sess.log("cw_orphan")
            _release_owner(sess, nonce)
            return "orphan"
        if time.time() - beat_at >= HEARTBEAT_S:
            beat_at = time.time()
            _beat(sess, nonce)
        if _open_delivery(st):
            # 임대가 끝난(REOFFER_S) 답 없는 글 → 다시 낼 글로(회차 +1) · 상한이면 본체에 실패 알림. 그 밖에는 같은 번호로 다시 찍는다.
            r = S.requeue_stale(sess, dict(cfg, offer_timeout_s=REOFFER_S, busy_stale_s=0))
            if r:
                sess.log("cw_reoffer", result=r)
                st = sess.state() or {}
        did = _open_delivery(st)
        again = bool(did)
        if not did:
            try:
                S.sync(sess, cfg, api, time.time() + float(cfg.get("stop_budget_s", 8.0)), fetch=True)
            except Exception:
                pass
            if not S.binding_ok(sess):
                out(RELINK)
                return "relink"
            d = S.offer_next(sess, cfg, "wait")
            did = d.get("delivery_id") if d.get("text") else None
            if not did and d.get("capped"):
                # (0.7.1) 하루 상한은 UTC 날짜가 바뀌면 저절로 풀린다 — 멈추지 않고(예약도 끄지 않고) 글을 꺼내지 않은 채 계속 기다린다.
                # (0.7.7) 공통 부품 0.5.2 부터 자동 답 상한이 없다(회장님 결정 12-22) — 이 갈래는 옛 공통 부품일 때만 온다. 그때도 대기를
                #   멈추거나 예약을 끄지 않는다(전에는 연속 상한에서 대기를 멈추고 예약까지 끄게 해 사람이 없는 상주가 8턴 뒤 끝났다).
                if daily_capped != d["capped"]:
                    daily_capped = d["capped"]
                    sess.log("cw_capped", kind=d["capped"], waiting=True)
                    _ka_mark(bump="daily_waits" if d["capped"] == "daily" else "cap_waits")
                    try:
                        S.notify_status(sess, api, "waiting", reason="cap_" + d["capped"])
                    except Exception:
                        pass
        if did:
            block = _message_block(sess, did)
            if block:
                att = int(((sess.state() or {}).get("deliveries") or {}).get(did, {}).get("attempt") or 1)
                again = again or att > 1            # 임대가 끝나 새 회차로 다시 낸 글도 «다시 꺼냄»
                sess.log("cw_wait_offer", delivery=did, again=again, attempt=att)
                if again:
                    print(REDELIVER)
                print(block)        # 본문은 _message_block 이 이미 가렸다
                # 답을 쓰는 동안(수 분)에도 예약 턴이 «대기 살아 있음» 으로 보게 기록을 새로 적어 둔다 — 답 뒤 곧 wait 를 다시 돈다
                _beat(sess, nonce)
                return "msg"
        left = deadline - time.time()
        if left <= 0:
            out(TIMEOUT_LINE + " — " + FOREGROUND)
            if daily_capped == "daily":
                out(DAILY_NOTE % int(cfg.get("daily_max", 100)))
            elif daily_capped:
                out(CONSECUTIVE_NOTE % int(cfg.get("consecutive_max", 8)))
            now = time.time()
            if now - float(_ka_rec().get("check_at") or 0) >= AUTOMATION_CHECK_S:
                _ka_mark(bump="checks", check_at=now)
                sess.log("cw_automation_check")
                out(AUTOMATION_CHECK % (int(AUTOMATION_CHECK_S // 60), KEEPALIVE_TITLE, _self_cmd()))
            _beat(sess, nonce)
            return "timeout"
        sleep(max(0.01, min(left, float(cfg.get("idle_poll_s", 2.0)) + random.uniform(0, 0.3))))


def cmd_reply(args):
    rid = args[0] if args else ""
    if not REPLY_ID_RE.match(rid):
        out("사용법: reply <답 번호(d+12자리)>  — 답 글은 표준 입력(heredoc)으로")
        return RC_USAGE
    try:
        data = sys.stdin.buffer.read()
    except (OSError, AttributeError):
        data = b""
    text = data.decode("utf-8", "replace").strip()
    if not text:
        out("답 글이 비었습니다 — heredoc 안에 답을 써서 다시 보내세요.")
        return 0
    sess = _session()
    if sess is None:
        out(NOT_CONNECTED)
        return 0
    cfg = S.load_config()
    now = time.time()
    # 수신 확인은 답할 때 — 에이전트가 그 글에 답을 냈다는 것이 «받았다» 의 증거(grokweb 대기 모드와 같은 이름 engine_followup)
    S.confirm_delivery_ex(sess, rid, "engine_followup", now, None, cfg)
    res = {"r": "locked"}

    def work(st):
        d = (st.get("deliveries") or {}).get(rid)
        if not isinstance(d, dict):
            res["r"] = "unknown"
            return
        if not d.get("confirmed_at"):
            res["r"] = "gone"
            return
        if d.get("answered"):
            res["r"] = "dup"
            return
        d["answered"] = True        # «답함» — 같은 글에 두 번 올리지 않는다
        S._queue_decided(st, {"reply_to": d["msg_id"], "room": d.get("room"), "rid": d["delivery_id"],
                              "text": text, "ts": now})
        if st.get("turn_origin") == rid:
            st["turn_origin"] = None
        held = st.get("held_answer")
        if isinstance(held, dict) and held.get("delivery_id") == rid:
            st.pop("held_answer", None)
        st["turn_active"] = False
        S._flush_decided(sess, st, cfg, now)
        res["r"] = "ok"
    sess.update(work)
    r, again = res["r"], _self_cmd() + " wait"
    if r == "locked":
        out("세션 파일이 잠깐 잠겨 있어 보내지 못했습니다 — 같은 명령을 한 번 더 실행하세요.")
    elif r == "unknown":
        out("답 번호 %s 를 찾지 못했습니다 — 대기 출력에 적힌 번호를 그대로 쓰세요." % rid)
    elif r == "gone":
        out("그 글은 이미 끝났습니다(만료·다른 경로로 처리됨) — 답을 보내지 않았습니다. 다시 기다리세요: %s" % again)
    elif r == "dup":
        out("이미 보냈습니다(답 번호 %s) — 다시 기다리세요: %s" % (rid, again))
    else:
        sess.log("cw_reply", delivery=rid, bytes=len(text.encode("utf-8")))
        lim = S.limits_of(cfg)
        cut = len(text.encode("utf-8")) > int(lim["text_max_bytes"]) * int(lim["parts_max"])
        try:
            S.sync(sess, cfg, None, time.time() + float(cfg.get("stop_budget_s", 8.0)), fetch=False)
        except Exception:
            pass
        left = len(S.outbox_pending(sess))
        out("보냄" + (" (너무 길어 뒷부분은 잘렸습니다)" if cut else "") +
            (" — 망이 느려 일부는 다음 대기 중에 마저 올립니다" if left else "") + " · 다시 기다리세요: %s — %s" % (again, FOREGROUND))
    return 0


CLI = {"connect": cmd_connect, "wait": cmd_wait, "reply": cmd_reply, "status": cmd_status, "leave": cmd_leave,
       "version": cmd_version, "keepalive": cmd_keepalive, "off": cmd_off,
       "stay-next": cmd_stay_next, "keepalive-ok": cmd_keepalive_ok, "selftest": cmd_selftest}
USAGE = ("사용법: %s connect <연결 코드> | wait [--max-min N] [--resume | --auto] | reply <답 번호> | keepalive | keepalive-ok <예약 id> | selftest | off | "
         "status | leave | version")


def main(argv):
    if len(argv) < 2 or argv[1] not in CLI:
        out(USAGE % _self_cmd())
        return RC_USAGE             # 모르는 명령은 성공(0)으로 끝내지 않는다
    try:
        return CLI[argv[1]](argv[2:]) or 0
    except Exception as exc:        # 에이전트가 부르는 명령 — 죽지 않고 한 줄로 알린다(예외 본문은 찍지 않는다)
        out("세션톡 %s 실패(%s) — 잠시 뒤 같은 명령을 다시 실행하세요." % (argv[1], type(exc).__name__))
        return RC_FAIL


if __name__ == "__main__":
    sys.exit(main(sys.argv))
