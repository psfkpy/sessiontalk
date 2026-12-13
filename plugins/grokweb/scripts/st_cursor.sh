#!/bin/sh
# 세션톡 · Grok Build 플러그인 훅 진입점(마켓플레이스 판). 훅 이름은 입력 JSON 의 hook_event_name 으로 판별한다.
# python3 이 없으면 아무것도 하지 않고 성공으로 끝난다(세션을 막지 않는다).
command -v python3 >/dev/null 2>&1 || { cat >/dev/null; echo '{}'; exit 0; }
exec python3 "$(dirname "$0")/st_cursor.py"
