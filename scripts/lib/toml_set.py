#!/usr/bin/env python3
"""Set `key = value` inside one [section] of a TOML file, in place.

Usage: toml_set.py FILE SECTION KEY VALUE [--optional]

SECTION "" means the top level (before the first [section]).
VALUE is written as given, so quote strings yourself: '"tcp://127.0.0.1:26657"'.
Fails loudly if the key is not found, unless --optional is passed, because a
silently ignored setting is how two local nodes end up fighting over a port.
"""
import re
import sys


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--optional"]
    optional = "--optional" in sys.argv[1:]
    if len(args) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    path, section, key, value = args
    with open(path, encoding="utf-8") as f:
        lines = f.readlines()

    current = ""
    header = re.compile(r"^\s*\[([^\[\]]+)\]\s*(#.*)?$")
    keyline = re.compile(r"^(\s*)" + re.escape(key) + r"(\s*)=")
    done = False
    for i, line in enumerate(lines):
        m = header.match(line)
        if m:
            current = m.group(1).strip()
            continue
        if current == section and keyline.match(line):
            indent = keyline.match(line).group(1)
            lines[i] = f"{indent}{key} = {value}\n"
            done = True
            break

    if not done:
        if optional:
            return 0
        where = f"[{section}]" if section else "top level"
        print(f"toml_set: key '{key}' not found in {where} of {path}", file=sys.stderr)
        return 1

    with open(path, "w", encoding="utf-8") as f:
        f.writelines(lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
