#!/bin/sh
# 세션톡 · ChatGPT 웹 Codex 설치 — 어느 저장소에서나 안전하고, 몇 번을 돌려도 결과가 같다(멱등).
#   권장: chatgpt.com/codex › 채팅을 하나 연 뒤 › 환경(톱니) › 클라우드 환경 › 스크립트 › «설치 스크립트» 에 이 한 줄을 넣어 둔다.
#     curl -fsSL https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/codexweb/install.sh | SESSIONTALK_BASE_URL=<세션톡 플러그인 주소> sh
#   설치 스크립트는 작업(컨테이너)을 새로 만들 때마다 돈다 → 늘 최신 도구가 깔린다(업데이트 자동).
#   SESSIONTALK_BASE_URL(0.7.2): 주어지면 연결할 세션톡 주소를 상태 폴더의 config.json 에 «저장» 한다 — 설치 스크립트를 돌린 셸의
#   환경변수는 뒤의 에이전트 셸에 남지 않으므로, 저장해 두지 않으면 /sessiontalk 가 꾸러미 기본 주소(defaults.json)로 간다.
#   그 뒤 사용자는 작업에 /sessiontalk <연결 코드> 만 보낸다.
#   curl -fsSL …/install.sh | sh -s -- <연결 코드> [<세션톡 주소>] [--stay]   설치 뒤 바로 연결(작업 안에서 직접 실행할 때만 — 설치 스크립트에는 코드를 넣지 않는다)
#     --stay(0.7.5 · 또는 SESSIONTALK_STAY=1): 연결에 성공하면 상주 준비까지 — 같은 채팅 예약 인자(keepalive)를 찍고, AI 가 할 일
#     (예약 만들기 한 번 → wait)을 지시형으로 찍는다. 예약 만들기(automations_create)는 셸로 부를 수 없어 AI 몫이다.
# 하는 일:
#   ① .sessiontalk/ 에 도구(st_codexweb.py · stplugin.py · defaults.json · AGENTS.section.md)를 받는다 — 받은 파일을 검사(비지 않음·
#      파이썬 문법)한 뒤에만 바꿔 놓는다(중간에 실패해도 있던 설치는 그대로).
#   ② 저장소 맨 위 AGENTS.md 에 세션톡 구역(표지 <!-- sessiontalk:start/end --> 사이)을 넣는다 — 사용자의 git 상태를 더럽히지 않게:
#      · AGENTS.md 가 없었으면 새로 만들고 .git/info/exclude 에 넣는다(추적 안 됨 · 커밋에 섞이지 않음)
#      · AGENTS.md 가 git 이 추적하는 파일이면 구역을 덧붙이고 `git update-index --skip-worktree AGENTS.md` 로 «바뀜» 표시를 끈다
#        (git status·git add -A·커밋에 나오지 않는다. 사용자 AGENTS.md 를 이 작업에서 고쳐 커밋하려면
#         `git update-index --no-skip-worktree AGENTS.md` 로 되돌린 뒤 세션톡 구역을 지우고 커밋한다)
#      · 추적 안 되는 기존 AGENTS.md(설치 스크립트가 만든 것 등)면 구역만 덧붙인다(원래도 추적 밖)
#   ③ .sessiontalk/ 는 .git/info/exclude 에 넣는다. .sessiontalk/state/(토큰)는 어떤 경우에도 git 제외.
#   SESSIONTALK_KEEP=1 이면 ②③의 숨김을 하지 않는다(파일을 저장소에 커밋해 두는 옛 «저장소 방식»).
# 비밀값을 출력하지 않는다.
set -e
# 인자: <코드> [<주소>] [--stay] — 순서대로 받고 --stay 는 어디에 있어도 된다(0.7.5)
CODE=""
URL=""
STAY="${SESSIONTALK_STAY:-}"
for a in "$@"; do
  case "$a" in
    --stay) STAY=1 ;;
    *) if [ -z "$CODE" ]; then CODE="$a"; elif [ -z "$URL" ]; then URL="$a"; fi ;;
  esac
done
SRC="${SESSIONTALK_SRC:-https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/codexweb}"
command -v python3 >/dev/null 2>&1 || { echo "세션톡 설치 실패: python3 이 없습니다"; exit 1; }
# 설치 스크립트가 어느 폴더에서 도는지 문서에 없다〔미확인〕 → git 저장소 안이면 그 맨 위로, 아니면 바로 아래 저장소가 하나뿐일 때 그리로.
if command -v git >/dev/null 2>&1; then
  TOP=$(git rev-parse --show-toplevel 2>/dev/null || true)
  if [ -z "$TOP" ]; then
    ONE=""
    N=0
    for d in */.git; do
      [ -e "$d" ] || continue
      N=$((N + 1))
      ONE="${d%/.git}"
    done
    if [ "$N" = "1" ]; then TOP=$(cd "$ONE" && git rev-parse --show-toplevel 2>/dev/null || true); fi
  fi
  if [ -n "$TOP" ]; then cd "$TOP"; fi
fi
mkdir -p .sessiontalk
STAGE=$(mktemp -d .sessiontalk/.new.XXXXXX)
trap 'rm -rf "$STAGE"' EXIT
for f in scripts/st_codexweb.py scripts/stplugin.py defaults.json AGENTS.md; do
  dest="$STAGE/$(basename "$f")"
  [ "$f" = "AGENTS.md" ] && dest="$STAGE/AGENTS.section.md"
  case "$SRC" in
    http*) curl -fsSL --max-time 60 "$SRC/$f" -o "$dest" || { echo "세션톡 설치 실패: $SRC 에서 받지 못했습니다(인터넷 확인)"; exit 1; } ;;
    *) cp "$SRC/$f" "$dest" ;;
  esac
done
# 받은 파일 검사 — 통과한 것만 바꿔 놓는다(있던 설치를 깨지 않는다)
python3 - "$STAGE" <<'PY'
import json, os, sys
st = sys.argv[1]
START, END = "<!-- sessiontalk:start -->", "<!-- sessiontalk:end -->"
for n in ("st_codexweb.py", "stplugin.py", "defaults.json", "AGENTS.section.md"):
    p = os.path.join(st, n)
    data = open(p, "rb").read()
    if not data.strip():
        raise SystemExit("세션톡 설치 중단: 받은 %s 가 비었습니다 — 있던 설치는 그대로입니다" % n)
    try:
        if n.endswith(".py"):
            compile(data, n, "exec")
        elif n.endswith(".json"):
            json.loads(data.decode("utf-8"))
        else:
            s = data.decode("utf-8").strip()
            if not (s.startswith(START) and s.endswith(END)):
                raise ValueError("marker")
    except Exception:
        raise SystemExit("세션톡 설치 중단: 받은 %s 가 깨져 있습니다 — 있던 설치는 그대로입니다" % n)
PY
for n in stplugin.py defaults.json AGENTS.section.md st_codexweb.py; do
  mv -f "$STAGE/$n" ".sessiontalk/$n"
done
printf 'state/\n.new.*\n' > .sessiontalk/.gitignore
# 연결할 세션톡 주소를 저장(0.7.2) — 도구는 SESSIONTALK_HOME(없으면 .sessiontalk/state)의 config.json 을 읽는다(환경변수 > config.json > defaults.json)
if [ -n "${SESSIONTALK_BASE_URL:-}" ]; then
  STATE="${SESSIONTALK_HOME:-$(pwd)/.sessiontalk/state}"
  python3 - "$STATE" "$SESSIONTALK_BASE_URL" <<'PY'
import json, os, sys
from urllib.parse import urlsplit
state, url = sys.argv[1], sys.argv[2].strip().rstrip("/")
u = urlsplit(url)
local = u.hostname in ("127.0.0.1", "localhost", "::1")
if u.scheme not in ("https", "http") or not u.hostname or (u.scheme == "http" and not local) or u.query or u.fragment:
    raise SystemExit("세션톡 설치 중단: SESSIONTALK_BASE_URL 은 https://주소[:포트]/… 여야 합니다 — 세션톡 화면의 설치 줄을 그대로 복사해 주세요")
os.makedirs(state, mode=0o700, exist_ok=True)
path = os.path.join(state, "config.json")
try:
    cur = json.load(open(path, encoding="utf-8"))
    cur = cur if isinstance(cur, dict) else {}
except (OSError, ValueError):
    cur = {}
cur.setdefault("version", 1)
cur["base_url"] = url
tmp = path + ".tmp"
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    json.dump(cur, f, ensure_ascii=False)
os.replace(tmp, path)
print("연결할 세션톡: %s" % u.netloc)
PY
fi
IN_GIT=0
if command -v git >/dev/null 2>&1 && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then IN_GIT=1; fi
TRACKED=0
EXISTED=0
if [ -f AGENTS.md ]; then EXISTED=1; fi
if [ "$IN_GIT" = "1" ] && git ls-files --error-unmatch AGENTS.md >/dev/null 2>&1; then TRACKED=1; fi
python3 - <<'PY'
import os
START, END = "<!-- sessiontalk:start -->", "<!-- sessiontalk:end -->"
sec = open(".sessiontalk/AGENTS.section.md", encoding="utf-8").read().strip() + "\n"
cur = open("AGENTS.md", encoding="utf-8").read() if os.path.exists("AGENTS.md") else ""
i, j = cur.find(START), cur.find(END)
if i >= 0 and j > i:
    new = cur[:i] + sec.rstrip("\n") + cur[j + len(END):]
else:
    new = (cur.rstrip("\n") + "\n\n" if cur.strip() else "") + sec
if new != cur:
    with open("AGENTS.md", "w", encoding="utf-8") as f:
        f.write(new)
PY
if [ "${SESSIONTALK_KEEP:-}" != "1" ]; then
  if [ "$IN_GIT" = "1" ]; then
    EX=$(git rev-parse --git-path info/exclude)
    mkdir -p "$(dirname "$EX")"
    LIST=".sessiontalk/"
    if [ "$EXISTED" = "0" ]; then LIST=".sessiontalk/ /AGENTS.md"; fi
    for p in $LIST; do
      grep -qxF "$p" "$EX" 2>/dev/null || echo "$p" >> "$EX"
    done
    # 이미 예전 방식(AGENTS.md 줄)으로 제외해 둔 저장소도 그대로 둔다 — 지우지 않는다
    if [ "$TRACKED" = "1" ]; then git update-index --skip-worktree AGENTS.md; fi
  elif [ -d .git ]; then
    mkdir -p .git/info
    grep -qxF ".sessiontalk/" .git/info/exclude 2>/dev/null || echo ".sessiontalk/" >> .git/info/exclude
    if [ "$EXISTED" = "0" ]; then grep -qxF "/AGENTS.md" .git/info/exclude 2>/dev/null || echo "/AGENTS.md" >> .git/info/exclude; fi
  fi
fi
VER=$(python3 .sessiontalk/st_codexweb.py version 2>/dev/null || echo "?")
if [ "${SESSIONTALK_KEEP:-}" = "1" ]; then
  echo "세션톡 설치 완료($VER · 저장소 방식) — AGENTS.md 와 .sessiontalk/ 를 커밋·푸시하면 새 작업마다 저절로 실립니다(.sessiontalk/state/ 는 제외됨)."
else
  echo "세션톡 설치 완료($VER) — git 상태는 그대로입니다(설치 파일은 커밋에 섞이지 않음). AGENTS.md 의 «SessionTalk» 구역을 따르세요."
fi
if [ -n "$CODE" ]; then
  OUT=$(python3 .sessiontalk/st_codexweb.py connect "$CODE" ${URL:+"$URL"})
  echo "$OUT"
  if [ "$STAY" = "1" ] && printf '%s' "$OUT" | grep -q "세션톡 연결됨"; then
    python3 .sessiontalk/st_codexweb.py keepalive
    python3 .sessiontalk/st_codexweb.py stay-next
  fi
else
  echo "연결: 세션톡 화면에서 연결 코드를 받아 이 작업에 /sessiontalk <코드> 를 보내세요."
fi
