#!/bin/sh
# 세션톡 훅 실행기 — 쓸 수 있는 파이썬을 «먼저 고르고 한 번만» 실행한다.   사용: sh run.sh <st_hook.py 경로> <모드> [인자…]
# 왜(0.6.2 · 2026-12-19 실측 · Windows 11 노트북 DESKTOP-I5L7ESQ · Git Bash): Python 3.12 가 깔려 있어도 `python3` 라는 실행 파일은 없고,
#   그 이름은 Microsoft Store 바로가기(…/WindowsApps/python3 · «Python was not found» · 종료 코드 49)로 잡혀 훅이 전부 조용히 실패했다.
#   `python3 … || python …` 로 잇지 않는 이유: 이 플러그인의 훅은 종료 코드 2 를 «세션을 깨워라» 신호로 쓴다(kick·wait) — 이으면 정상적인 2 뒤에
#   같은 훅이 한 번 더 돌아 글이 두 번 처리된다. 그래서 Store 바로가기는 경로(WindowsApps)로 걸러 내고 exec 로 한 번만 넘긴다.
#   같은 노트북에서 확인: python(3.12)으로 실행 · 종료 코드 2 그대로 전달 · 한글·공백 경로(C:\…·/c/… 둘 다) · 파이썬 없음 안내 · sh 한 번 더 띄우는 값 약 70ms.
find_py() {
  for n in python3 python; do
    c=$(command -v "$n" 2>/dev/null)
    case "$c" in ""|*WindowsApps*) ;; *) printf '%s\n' "$c"; return 0;; esac
  done
  # 이름으로 처음 잡힌 것이 Store 바로가기면, PATH 의 나머지 폴더에서 진짜 파이썬을 찾는다(바로가기 폴더가 앞에 놓인 PC).
  oifs=$IFS; IFS=:
  for d in $PATH; do
    IFS=$oifs
    case "$d" in ""|*WindowsApps*) continue;; esac
    for n in python3 python3.exe python python.exe; do
      if [ -f "$d/$n" ] && [ -x "$d/$n" ]; then printf '%s\n' "$d/$n"; return 0; fi
    done
  done
  IFS=$oifs
  return 1
}
# (0.6.3) 파이썬 입출력·파일 기본 인코딩을 UTF-8 로 — Windows 기본(cp949)이면 한글 안내가 깨진다. 사용자가 이미 정해 둔 값은 건드리지 않는다.
: "${PYTHONUTF8:=1}"; : "${PYTHONIOENCODING:=utf-8}"; export PYTHONUTF8 PYTHONIOENCODING
p=$(find_py)
if [ -n "$p" ]; then exec "$p" "$@"; fi
if command -v py >/dev/null 2>&1; then exec py -3 "$@"; fi
# 파이썬이 없다 — 훅의 실패가 세션을 막으면 안 되므로 0 으로 끝내되, 세션 시작과 사용자 입력 때만 이유를 보인다(턴마다 되풀이하지 않는다).
case "$2" in session-start|prompt) printf '%s\n' '{"systemMessage":"세션톡 플러그인: 파이썬(python3·python·py)을 찾지 못해 동작하지 않습니다 — Python 3 를 설치한 뒤 앱을 다시 시작하세요"}';; esac
exit 0
