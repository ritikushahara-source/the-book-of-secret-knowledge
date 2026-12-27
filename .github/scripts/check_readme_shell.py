#!/usr/bin/env python3
"""Run ShellCheck on the bash code blocks of a Markdown file.

Existing failures are recorded in a baseline file, keyed by a hash of each
block's text. The check fails only when a block that is not in the baseline
has a ShellCheck warning or error. Editing a baseline block changes its hash,
so an edited block must pass or be added to the baseline on purpose.

Usage:
  check_readme_shell.py README.md --baseline .github/shellcheck-baseline.txt
  check_readme_shell.py README.md --baseline .github/shellcheck-baseline.txt --update
"""

import argparse
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import tempfile

FENCE_OPEN = re.compile(r"^(\s*)```(bash|sh|shell)\s*$")
SEVERITY = "warning"  # report warnings and errors; info and style are ignored


def extract_blocks(lines):
    """Yield (start_line, text) for each bash block; text is dedented."""
    i = 0
    while i < len(lines):
        m = FENCE_OPEN.match(lines[i])
        if not m:
            i += 1
            continue
        indent, start = m.group(1), i + 1
        close = re.compile(r"^" + re.escape(indent) + r"```\s*$")
        body = []
        i += 1
        while i < len(lines) and not close.match(lines[i]):
            line = lines[i]
            body.append(line[len(indent):] if line.startswith(indent) else line)
            i += 1
        yield start, "\n".join(line.rstrip() for line in body) + "\n"
        i += 1


def fingerprint(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def shellcheck(text, workdir):
    """Return a list of ShellCheck findings at SEVERITY or worse."""
    path = pathlib.Path(workdir) / "block.sh"
    path.write_text("#!/usr/bin/env bash\n" + text, encoding="utf-8")
    proc = subprocess.run(
        ["shellcheck", "-f", "json1", "-S", SEVERITY, str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode not in (0, 1):  # 1 means findings were reported
        raise RuntimeError(f"shellcheck failed: {proc.stderr.strip()}")
    data = json.loads(proc.stdout or "{}")
    return data.get("comments", [])


def load_baseline(path):
    if not path.exists():
        return set()
    entries = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            entries.add(line.split()[0])
    return entries


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("markdown")
    parser.add_argument("--baseline", required=True, type=pathlib.Path)
    parser.add_argument("--update", action="store_true",
                        help="rewrite the baseline with every block that fails today")
    args = parser.parse_args()

    lines = pathlib.Path(args.markdown).read_text(encoding="utf-8").splitlines()
    failing = {}   # fingerprint -> (start_line, [findings])
    total = 0
    with tempfile.TemporaryDirectory() as workdir:
        for start, text in extract_blocks(lines):
            total += 1
            findings = shellcheck(text, workdir)
            if findings:
                failing[fingerprint(text)] = (start, findings)

    if args.update:
        header = (
            "# ShellCheck baseline for " + args.markdown + ".\n"
            "# One line per bash block that fails ShellCheck at warning level.\n"
            "# Format: <fingerprint> <first line in the file> <codes>\n"
            "# Regenerate with: check_readme_shell.py <file> --baseline <this file> --update\n"
        )
        rows = [
            f"{fp} L{start} {' '.join(sorted({'SC' + str(f['code']) for f in findings}))}"
            for fp, (start, findings) in sorted(failing.items(), key=lambda kv: kv[1][0])
        ]
        args.baseline.write_text(header + "\n".join(rows) + "\n", encoding="utf-8")
        print(f"baseline written: {len(rows)} of {total} blocks recorded")
        return 0

    known = load_baseline(args.baseline)
    new = {fp: v for fp, v in failing.items() if fp not in known}
    fixed = known - set(failing)

    print(f"checked {total} bash blocks; {len(failing)} fail ShellCheck; "
          f"{len(known)} in baseline")
    if fixed:
        print(f"{len(fixed)} baseline entries no longer fail; remove them with --update")
    if not new:
        print("PASS: no new ShellCheck findings")
        return 0

    print(f"FAIL: {len(new)} block(s) with new ShellCheck findings:")
    for fp, (start, findings) in sorted(new.items(), key=lambda kv: kv[1][0]):
        print(f"  {args.markdown} line {start} (fingerprint {fp})")
        for f in findings:
            print(f"    {f['line']}:{f['column']} {f['level']} SC{f['code']}: {f['message']}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
