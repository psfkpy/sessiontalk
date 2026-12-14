#!/bin/sh
# 세션톡 · ChatGPT 웹 Codex 설치 — 작업 저장소 맨 위에서 한 번 실행한다(시작 저장소를 쓰지 않는 사용자용).
#   curl -fsSL https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/codexweb/install.sh | sh
#   curl -fsSL …/install.sh | sh -s -- <연결 코드>        설치 뒤 바로 연결
# 하는 일: .sessiontalk/ 에 도구(st_codexweb.py · stplugin.py · defaults.json)를 받고, AGENTS.md 에 세션톡 규칙 구역을
# 더한다(표지 사이만 바꾼다 — 다시 실행해도 겹치지 않는다). .sessiontalk/state/(토큰)는 항상 git 제외.
# SESSIONTALK_KEEP=1 이 아니면 .sessiontalk/ 전체를 .git/info/exclude 에 넣는다(이 작업 커밋·PR 에 섞이지 않게).
# 비밀값을 출력하지 않는다.
set -e
SRC="${SESSIONTALK_SRC:-https://raw.githubusercontent.com/psfkpy/sessiontalk/main/plugins/codexweb}"
command -v python3 >/dev/null 2>&1 || { echo "세션톡 설치 실패: python3 이 없습니다"; exit 1; }
mkdir -p .sessiontalk
for f in scripts/st_codexweb.py scripts/stplugin.py defaults.json AGENTS.md; do
  dest=".sessiontalk/$(basename "$f")"
  [ "$f" = "AGENTS.md" ] && dest=".sessiontalk/AGENTS.section.md"
  case "$SRC" in
    http*) curl -fsSL "$SRC/$f" -o "$dest" || { echo "세션톡 설치 실패: $SRC 에서 받지 못했습니다(환경 인터넷 허용 도메인에 raw.githubusercontent.com 이 있는지 확인)"; exit 1; } ;;
    *) cp "$SRC/$f" "$dest" ;;
  esac
done
printf 'state/\n' > .sessiontalk/.gitignore
NEW_AGENTS=0
[ -f AGENTS.md ] || NEW_AGENTS=1
python3 - <<'PY'
import os
START, END = "<!-- sessiontalk:start -->", "<!-- sessiontalk:end -->"
sec = open(".sessiontalk/AGENTS.section.md", encoding="utf-8").read().strip() + "\n"
if not (sec.startswith(START) and sec.rstrip().endswith(END)):
    raise SystemExit("세션톡 설치 중단: 받은 AGENTS.md 구역 형식이 다릅니다")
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
if [ -d .git ] && [ "${SESSIONTALK_KEEP:-}" != "1" ]; then
  mkdir -p .git/info
  [ "$NEW_AGENTS" = "1" ] && LIST=".sessiontalk/ AGENTS.md" || LIST=".sessiontalk/"
  for p in $LIST; do
    grep -qxF "$p" .git/info/exclude 2>/dev/null || echo "$p" >> .git/info/exclude
  done
fi
if [ "${SESSIONTALK_KEEP:-}" = "1" ]; then
  echo "세션톡 설치 완료(저장소 방식) — AGENTS.md 와 .sessiontalk/ 를 커밋·푸시하면 새 작업마다 저절로 실립니다(.sessiontalk/state/ 는 제외됨)."
else
  echo "세션톡 설치 완료 — AGENTS.md 의 «SessionTalk» 구역을 따르세요."
fi
if [ -n "${1:-}" ]; then
  python3 .sessiontalk/st_codexweb.py connect "$1"
else
  echo "연결: 세션톡 화면에서 연결 코드를 받아 이 작업에 «세션톡 연결 <코드>» 를 보내세요."
fi
