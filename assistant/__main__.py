"""Command line use:

    python -m assistant "Which currency has the highest open exposure?"
    python -m assistant --check          # verify MySQL, Ollama and the models are ready
    python -m assistant --verify-audit   # check the audit log has not been altered
"""
from __future__ import annotations

import sys

from . import audit, db
from .config import settings
from .llm import LLMError, OllamaClient
from .pipeline import Assistant


def check() -> int:
    s, ok = settings(), True
    try:
        r = db.run_query("SELECT COUNT(*) FROM recon_breaks")
        print(f"[ok] MySQL: connected as {s.assistant_user}, {r.rows[0][0]:,} breaks in {s.mysql_database}")
    except Exception as exc:
        ok = False
        print(f"[!!] MySQL: {exc}\n     Run `python db/build_db.py` and check .env")
    try:
        models = OllamaClient().available_models()
        for wanted in (s.sql_model, s.embed_model):
            found = any(m == wanted or m.split(":")[0] == wanted for m in models)
            ok &= found
            print(f"[{'ok' if found else '!!'}] Ollama model {wanted}" + ("" if found else f"  ->  run `ollama pull {wanted}`"))
    except LLMError as exc:
        ok = False
        print(f"[!!] {exc}")
    return 0 if ok else 1


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "--check":
        return check()
    if args[0] == "--verify-audit":
        ok, msg = audit.verify()
        print(msg)
        return 0 if ok else 1

    a = Assistant().ask(" ".join(args))
    print(f"\nRoute: {a.route}   Status: {a.status}   ({a.latency_s}s, {a.model})\n")
    print(a.text)
    if a.sql:
        print("\nSQL:\n" + a.sql)
    if a.rows:
        print("\n" + " | ".join(a.columns))
        for row in a.rows[:15]:
            print(" | ".join("" if v is None else str(v) for v in row))
        if len(a.rows) > 15:
            print(f"... {len(a.rows) - 15} more row(s)")
    for src in a.sources:
        print(f"\nSource [{src['n']}]: {src['title']} > {src['section']}  ({src['doc']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
