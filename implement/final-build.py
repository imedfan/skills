"""Финальная сборка исполнителя (скилл implement): полный `make build` в корне проекта.

Запускается явно, отдельной сессией Herdr, любым агентом (Claude, Codex и другими):

    hc run --name build-NNN-A --cwd "$PWD" --timeout 900 -- python3 -I "<папка скилла>/final-build.py" --attempt A

Сессия `build-NNN-A` — общий прогон тикета (режим «тикет» и ручной запуск), `build-fix-A` — исправления спеки.

Корень проекта: CLAUDE_PROJECT_DIR, если задана, иначе `git rev-parse --show-toplevel`, иначе текущий каталог.
Последняя строка вывода: `FINAL-BUILD: OK`, `FINAL-BUILD: FAIL` или `FINAL-BUILD: ENV_ERROR`.
Код выхода 0 — сборка зелёная, 2 — упала из-за кода (ошибки не более чем MAX_TESTS упавших тестов из
target/surefire-reports), 3 — сборка не запустилась.
"""

import argparse
import glob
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


def project_root():
    root = os.environ.get("CLAUDE_PROJECT_DIR")
    if root:
        return root
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False)
    except OSError:
        return os.getcwd()
    return top.stdout.strip() if top.returncode == 0 and top.stdout.strip() else os.getcwd()


def main():
    parser = argparse.ArgumentParser(description="Финальная сборка `make build` исполнителя")
    parser.add_argument("--attempt", type=int, default=1, help="номер попытки, с 1 (лимит %d)" % MAX_ATTEMPTS)
    attempt = parser.parse_args().attempt

    project = project_root()
    log_fd, log_path = tempfile.mkstemp(prefix="final-build-", suffix=".log")
    timed_out = False
    started = True
    with os.fdopen(log_fd, "w", encoding="utf-8") as log:
        try:
            code = subprocess.run(["make", "build"], cwd=project, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=BUILD_TIMEOUT_SECONDS).returncode
        except subprocess.TimeoutExpired:
            code, timed_out = 1, True
        except OSError as error:
            log.write("[ERROR] make build не запустился: %s\n" % error)
            code, started = 1, False

    print("Проект: %s" % project)
    if code == 0:
        try:
            os.remove(log_path)
        except OSError:
            pass
        print("Полная сборка `make build` зелёная (попытка %d из %d)." % (attempt, MAX_ATTEMPTS))
        print("FINAL-BUILD: OK")
        return 0

    if not started:
        print("\n".join(build_errors(log_path)))
        print("Полный лог сборки: %s" % log_path)
        print("FINAL-BUILD: ENV_ERROR")
        return 3

    reports = os.path.join(project, "target", "surefire-reports")
    failed = failures_from_xml(reports) or failures_from_txt(reports)
    out = ["Полная сборка `make build` упала (попытка %d из %d)." % (attempt, MAX_ATTEMPTS)]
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
        out.append("Почини код, а не проверки; узкие тесты проверь через верификатор и запусти финальную сборку "
                   "снова (--attempt %d). Сбой окружения (Docker, Nexus, права) не чини: "
                   "`<promise>BLOCKED</promise>` с причиной `build: ENV_ERROR <строка ошибки>`." % (attempt + 1))
    out.append("FINAL-BUILD: FAIL")
    print("\n".join(out))
    return 2


if __name__ == "__main__":
    sys.exit(main())
