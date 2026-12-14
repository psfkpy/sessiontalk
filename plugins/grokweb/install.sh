#!/bin/sh
# 세션톡 · grok.com/build 설치 — 작업 저장소 맨 위에서 한 번 실행한다.
#   curl -fsSL https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/grokweb/install.sh | sh
#   그 뒤 연결은 이 창에 /sessiontalk <연결 코드> (연결 + 대기 모드 자동) · 대기 끄기/켜기 /sessiontalk wait off · /sessiontalk wait
# 하는 일: .cursor/sessiontalk/ 에 훅 스크립트 3개를 받고, .cursor/hooks.json 에 세션톡 훅 3줄을 더한다(기존 훅은 그대로 둔다).
# 두 경로는 .git/info/exclude 에 넣어 저장소 커밋에 섞이지 않게 한다. 비밀값을 다루지 않는다.
set -e
SRC="${SESSIONTALK_SRC:-https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/grokweb}"
command -v python3 >/dev/null 2>&1 || { echo "세션톡 설치 실패: python3 이 없습니다"; exit 1; }
mkdir -p .cursor/sessiontalk
for f in scripts/st_cursor.py scripts/stplugin.py defaults.json repo-hooks.json; do
  case "$SRC" in
    http*) curl -fsSL "$SRC/$f" -o ".cursor/sessiontalk/$(basename "$f")" ;;
    *) cp "$SRC/$f" ".cursor/sessiontalk/$(basename "$f")" ;;
  esac
done
python3 - <<'PY'
import json, os
mine = json.load(open(".cursor/sessiontalk/repo-hooks.json", encoding="utf-8"))
path = ".cursor/hooks.json"
cur = {}
if os.path.exists(path):
    try:
        cur = json.load(open(path, encoding="utf-8"))
    except ValueError:
        raise SystemExit("세션톡 설치 중단: 기존 .cursor/hooks.json 을 읽지 못했습니다(형식 오류) — 고친 뒤 다시 실행하세요")
cur.setdefault("version", 1)
hooks = cur.setdefault("hooks", {})
for ev, items in mine["hooks"].items():
    lst = hooks.setdefault(ev, [])
    for it in items:
        if not any(isinstance(x, dict) and x.get("command") == it["command"] for x in lst):
            lst.append(it)
json.dump(cur, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
PY
# 한 줄 연결: `… | sh -s -- <연결 코드>` — 코드를 세션톡 홈의 보관 파일(0600)에 둔다. 연결은 다음 훅(대화 번호를 아는 쪽)이
# 이 파일을 읽어 하고 바로 지운다(10분 1회용 코드 · 화면·로그에 찍지 않는다).
if [ -n "${1:-}" ]; then
  python3 - "$1" <<'PY'
import json, os, re, sys, time
code = sys.argv[1].strip()
if not re.fullmatch(r"stc_[A-Za-z0-9_\-]{4,128}", code):
    raise SystemExit("세션톡: 연결 코드 형식이 아닙니다(stc_… 로 시작) — 세션톡 화면에서 다시 복사해 주세요")
home = os.environ.get("SESSIONTALK_HOME") or os.path.join(os.path.expanduser("~"), ".sessiontalk")
os.makedirs(home, mode=0o700, exist_ok=True)
p = os.path.join(home, "pending_connect.json")
fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump({"code": code, "ts": time.time()}, f)
os.replace(p + ".tmp", p)
PY
  PENDING=1
fi
# SESSIONTALK_KEEP=1 = 저장소 방식(설치한 파일을 커밋해 두고 새 작업마다 저절로 실리게) — 제외 목록에 넣지 않는다.
if [ "${SESSIONTALK_KEEP:-}" = "1" ]; then
  echo "세션톡 설치 완료(저장소 방식) — .cursor/hooks.json 과 .cursor/sessiontalk/ 를 커밋·푸시하면 새 작업마다 저절로 실립니다."
  [ -n "${PENDING:-}" ] && echo "세션톡 연결은 다음 대화에서 저절로 됩니다."
  [ -z "${PENDING:-}" ] && echo "새 작업에서는 /sessiontalk <코드> 만 입력하면 연결과 대기 모드가 함께 됩니다."
  exit 0
fi
if [ -d .git ]; then
  mkdir -p .git/info
  for p in .cursor/sessiontalk/ .cursor/hooks.json; do
    grep -qxF "$p" .git/info/exclude 2>/dev/null || echo "$p" >> .git/info/exclude
  done
fi
if [ -n "${PENDING:-}" ]; then
  echo "세션톡 설치 완료 — 연결은 이 대화가 다음으로 이어질 때 저절로 됩니다."
  echo "연결 뒤 대기 모드(반복 타이머 sessiontalk-wait)로 세션톡 글을 기다렸다가 답합니다. 끄기: /sessiontalk wait off · 다시 켜기: /sessiontalk wait"
else
  echo "세션톡 설치 완료 — 이제 세션톡 화면에서 연결 코드를 받아 이 창에 /sessiontalk <코드> 를 입력하세요(연결되면 대기 모드가 저절로 켜집니다 · 끄기 /sessiontalk wait off)."
fi
