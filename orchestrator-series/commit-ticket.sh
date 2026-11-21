#!/usr/bin/env bash
# Коммит одного тикета серии: только после VERDICT: APPROVE, только в ветке тикета, без push.
# Лежит в одной папке с SKILL.md скилла orchestrator-series; запускать из корня проекта, передав путь к тикету.
# Использование: <папка скилла>/commit-ticket.sh .scratch/tickets/NNN-<slug>.md
set -euo pipefail

fail() { printf 'commit-ticket: %s\n' "$1" >&2; exit "${2:-1}"; }

TICKET="${1:-}"
case "$TICKET" in
  .scratch/tickets/[0-9][0-9][0-9]-*.md) ;;
  *) fail "нужен путь вида .scratch/tickets/NNN-<slug>.md" ;;
esac
[ -f "$TICKET" ] || fail "тикет не найден: $TICKET"

BASE="$(basename "$TICKET" .md)"
NUM="${BASE%%-*}"
TITLE="$(sed -n '1s/^# //p' "$TICKET")"
case "$TITLE" in
  "$NUM: "?*) ;;
  *) fail "первая строка тикета должна быть '# $NUM: <название>'" ;;
esac

BRANCH="$(git branch --show-current)"
TICKET_BRANCH="$(sed -n 's/^Ветка: *//p' "$TICKET" | head -n1)"
[ -n "$BRANCH" ] && [ "$TICKET_BRANCH" = "$BRANCH" ] \
  || fail "ветка тикета '$TICKET_BRANCH' не совпадает с текущей '$BRANCH'"

REVIEW=".scratch/reviews/$BASE.md"
[ -f "$REVIEW" ] || fail "нет отчёта ревью: $REVIEW"
VERDICT="$(grep -o 'VERDICT: [A-Z_]*' "$REVIEW" | tail -n1 || true)"
[ "$VERDICT" = "VERDICT: APPROVE" ] || fail "последний вердикт ревью: '${VERDICT:-нет}', нужен VERDICT: APPROVE"

git add -A
if git diff --cached --quiet; then
  fail "нет изменений для коммита" 3
fi

MESSAGE="$(mktemp)"
trap 'rm -f "$MESSAGE"' EXIT
printf '%s\n' "$TITLE" > "$MESSAGE"
git commit -q -F "$MESSAGE"

sed -i '' 's/^Статус: .*/Статус: done/' "$TICKET" 2>/dev/null || sed -i 's/^Статус: .*/Статус: done/' "$TICKET"
printf 'COMMITTED %s %s\n' "$NUM" "$(git rev-parse --short HEAD)"
