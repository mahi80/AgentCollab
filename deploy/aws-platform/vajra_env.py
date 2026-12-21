"""SSM parameters (JSON [[name, value], ...] on stdin) as the stack's .env, each value single-quoted so that docker
compose takes it as written: no $-substitution, no # comments. A value with a newline or a single quote is refused
(a PEM goes on one line with \\n, as on Render)."""
import json
import sys

for name, value in json.load(sys.stdin):
    key = name.rsplit("/", 1)[-1]
    if "\n" in value or "'" in value:
        sys.exit(f"{key}: has a newline or a single quote; keep it on one line (\\n) without single quotes")
    print(f"{key}='{value}'")
