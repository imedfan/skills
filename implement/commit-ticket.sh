#!/usr/bin/env bash
# Коммит исполнителя (скилл implement) в оркестровке play-orchestra: только в ветке тикета, без push.
# Лежит в одной папке с SKILL.md скилла implement; запускать из корня проекта.
# Использование:
#   <папка скилла>/commit-ticket.sh .scratch/tickets/NNN-<slug>.md <файл сообщения>
#       коммит тикета: заголовок `NNN: <название>` из первой строки тикета, тело — файл сообщения; затем Статус: done
#   <папка скилла>/commit-ticket.sh --fix .scratch/tickets/NNN-<slug>.md <файл сообщения>
#       коммит исправлений после ревью спеки: тикет любой из спеки (для проверки ветки и базы), сообщение — файл целиком
set -euo pipefail

fail() { printf 'commit-ticket: %s\n' "$1" >&2; exit "${2:-1}"; }

MODE=ticket
if [ "${1:-}" = "--fix" ]; then
  MODE=fix
  shift
fi

TICKET="${1:-}"
MESSAGE_FILE="${2:-}"
case "$TICKET" in
  .scratch/tickets/[0-9][0-9][0-9]-*.md) ;;
  *) fail "нужен путь вида .scratch/tickets/NNN-<slug>.md" ;;
esac
[ -f "$TICKET" ] || fail "тикет не найден: $TICKET"
[ -n "$MESSAGE_FILE" ] && [ -s "$MESSAGE_FILE" ] || fail "нужен непустой файл сообщения коммита вторым аргументом"

NAME="$(basename "$TICKET" .md)"
NUM="${NAME%%-*}"
TITLE="$(sed -n '1s/^# //p' "$TICKET")"
case "$TITLE" in
  "$NUM: "?*) ;;
  *) fail "первая строка тикета должна быть '# $NUM: <название>'" ;;
esac

BRANCH="$(git branch --show-current)"
TICKET_BRANCH="$(sed -n 's/^Ветка: *//p' "$TICKET" | head -n1)"
[ -n "$BRANCH" ] && [ "$TICKET_BRANCH" = "$BRANCH" ] \
  || fail "ветка тикета '$TICKET_BRANCH' не совпадает с текущей '$BRANCH'"

BASE_BRANCH="$(sed -n 's/^База: *//p' "$TICKET" | head -n1)"
[ -n "$BASE_BRANCH" ] || fail "в тикете нет строки 'База:'"
git rev-parse --verify --quiet "$BASE_BRANCH^{commit}" >/dev/null || fail "база '$BASE_BRANCH' не найдена"
git merge-base --is-ancestor "$BASE_BRANCH" HEAD || fail "база '$BASE_BRANCH' не предок текущей ветки"

STATUS="$(sed -n 's/^Статус: *//p' "$TICKET" | head -n1)"
if [ "$MODE" = ticket ]; then
  [ "$STATUS" != done ] || fail "тикет уже в статусе done"
else
  [ "$STATUS" = done ] || fail "режим --fix: тикет должен быть в статусе done, сейчас '$STATUS'"
fi

git add -A
git rm -q --cached --ignore-unmatch -- "$MESSAGE_FILE" >/dev/null
if git diff --cached --quiet; then
  fail "нет изменений для коммита" 3
fi

MESSAGE="$(mktemp)"
trap 'rm -f "$MESSAGE"' EXIT
if [ "$MODE" = ticket ]; then
  { printf '%s\n\n' "$TITLE"; cat "$MESSAGE_FILE"; } > "$MESSAGE"
else
  SUBJECT="$(sed -n '1p' "$MESSAGE_FILE")"
  [ -n "$SUBJECT" ] || fail "режим --fix: первая строка файла сообщения — заголовок коммита, она пустая"
  cat "$MESSAGE_FILE" > "$MESSAGE"
fi
git commit -q -F "$MESSAGE"

if [ "$MODE" = ticket ]; then
  sed -i '' 's/^Статус: .*/Статус: done/' "$TICKET" 2>/dev/null || sed -i 's/^Статус: .*/Статус: done/' "$TICKET"
  printf 'COMMITTED %s %s\n' "$NUM" "$(git rev-parse --short HEAD)"
else
  printf 'COMMITTED fix %s\n' "$(git rev-parse --short HEAD)"
fi
