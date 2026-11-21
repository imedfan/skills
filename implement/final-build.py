"""Stop-хук исполнителя: полный `make build` после `<promise>COMPLETE</promise>`.

Код выхода 0 — исполнителю можно завершаться. Код выхода 2 — сборка упала: stderr уходит исполнителю
и содержит ошибки не более чем MAX_TESTS упавших тестов из target/surefire-reports.
"""

import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

MAX_TESTS = 15
MAX_ATTEMPTS = 3
STACK_LINES = 12
BUILD_TIMEOUT_SECONDS = 780
COMPLETE = "<promise>COMPLETE</promise>"


def last_assistant_text(payload):
    text = payload.get("last_assistant_message")
    if isinstance(text, str) and text:
        return text
    path = payload.get("transcript_path")
    if not isinstance(path, str) or not os.path.isfile(path):
        return ""
    found = ""
    with open(path, encoding="utf-8", errors="replace") as transcript:
        for line in transcript:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("type") != "assistant":
                continue
            content = (entry.get("message") or {}).get("content") or []
            parts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
            if parts:
                found = "\n".join(parts)
    return found


def failures_from_xml(reports):
    failed = []
    for path in sorted(glob.glob(os.path.join(reports, "TEST-*.xml"))):
        try:
            suite = ET.parse(path).getroot()
        except ET.ParseError:
            continue
        for case in suite.iter("testcase"):
            for kind in ("failure", "error"):
                node = case.find(kind)
                if node is None:
                    continue
                name = "%s#%s" % (case.get("classname", "?"), case.get("name", "?"))
                head = "%s: %s" % (node.get("type", kind), (node.get("message") or "").strip())
                stack = (node.text or "").strip().splitlines()[:STACK_LINES]
                failed.append((name, head, stack))
                break
    return failed


def failures_from_txt(reports):
    failed = []
    marker = re.compile(r"^(\S+) -- Time elapsed: .* <<< (FAILURE|ERROR)!$")
    for path in sorted(glob.glob(os.path.join(reports, "*.txt"))):
        if path.endswith("-output.txt"):
            continue
        with open(path, encoding="utf-8", errors="replace") as report:
            lines = report.read().splitlines()
        for index, line in enumerate(lines):
            match = marker.match(line)
            if not match:
                continue
            body = []
            for following in lines[index + 1:]:
                if not following.strip() or marker.match(following):
                    break
                body.append(following)
            failed.append((match.group(1), body[0] if body else match.group(2), body[1:STACK_LINES]))
    return failed


def build_errors(log_path):
    with open(log_path, encoding="utf-8", errors="replace") as log:
        lines = [line.rstrip() for line in log if line.startswith("[ERROR]")]
    return lines[:40]


def attempt_number(session_id):
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id or "no-session")
    path = os.path.join(tempfile.gettempdir(), "dra-final-build-%s.count" % safe)
    try:
        with open(path, encoding="utf-8") as counter:
            current = int(counter.read().strip() or "0")
    except (OSError, ValueError):
        current = 0
    return path, current + 1


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        payload = {}
    if COMPLETE not in last_assistant_text(payload):
        return 0

    project = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd()
    counter_path, attempt = attempt_number(payload.get("session_id"))
    log_fd, log_path = tempfile.mkstemp(prefix="dra-final-build-", suffix=".log")
    timed_out = False
    with os.fdopen(log_fd, "w", encoding="utf-8") as log:
        try:
            code = subprocess.run(["make", "build"], cwd=project, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=BUILD_TIMEOUT_SECONDS).returncode
        except subprocess.TimeoutExpired:
            code, timed_out = 1, True
        except OSError as error:
            log.write("[ERROR] make build не запустился: %s\n" % error)
            code = 1

    if code == 0:
        for path in (counter_path, log_path):
            try:
                os.remove(path)
            except OSError:
                pass
        return 0

    with open(counter_path, "w", encoding="utf-8") as counter:
        counter.write(str(attempt))

    reports = os.path.join(project, "target", "surefire-reports")
    failed = failures_from_xml(reports) or failures_from_txt(reports)
    out = ["Полная сборка `make build` упала (попытка %d из %d). Сообщение COMPLETE не принято." % (attempt, MAX_ATTEMPTS)]
    if timed_out:
        out.append("Сборка не уложилась в %d с." % BUILD_TIMEOUT_SECONDS)
    if failed:
        out.append("Упавших тестов: %d, показано: %d." % (len(failed), min(len(failed), MAX_TESTS)))
        for name, head, stack in failed[:MAX_TESTS]:
            out.append("")
            out.append("FAIL %s" % name)
            out.append("  %s" % head[:600])
            out.extend("  %s" % line[:300] for line in stack)
    else:
        out.append("Упавших тестов в target/surefire-reports нет; строки [ERROR] сборки:")
        out.extend(build_errors(log_path) or ["(строк [ERROR] нет)"])
    out.append("")
    out.append("Полный лог сборки: %s" % log_path)
    if attempt >= MAX_ATTEMPTS:
        out.append("Лимит попыток исчерпан: код больше не правь, заверши отчётом с `<promise>BLOCKED</promise>` "
                   "и причиной `build: <что упало>`.")
    else:
        out.append("Почини код, а не проверки; узкие тесты проверь через верификатор и снова заверши отчётом "
                   "с `<promise>COMPLETE</promise>`. Сбой окружения (Docker, Nexus, права) не чини: "
                   "`<promise>BLOCKED</promise>` с причиной `build: ENV_ERROR <строка ошибки>`.")
    sys.stderr.write("\n".join(out) + "\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
