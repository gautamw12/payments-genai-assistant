"""Plain-English question -> validated SQL -> result -> short explanation."""
from __future__ import annotations

import re

import pymysql

from . import db
from .config import settings
from .guardrails import Verdict, validate_sql
from .semantic import system_prompt

_FENCE = re.compile(r"```(?:sql|mysql)?\s*(.*?)```", re.S | re.I)
_REFUSAL = re.compile(r"CANNOT_ANSWER\s*:?\s*(.*)", re.I)
_BARE = re.compile(r"\b(SELECT|WITH)\b.*", re.S | re.I)


def extract_sql(reply: str) -> tuple[str | None, str | None]:
    """Returns (sql, refusal_reason). Exactly one of them is set, or neither if the reply is unusable."""
    reply = (reply or "").strip()
    fenced = _FENCE.search(reply)
    refusal = _REFUSAL.search(reply)
    if refusal and not fenced:
        return None, refusal.group(1).strip().splitlines()[0][:300] if refusal.group(1).strip() else "Request cannot be answered."
    candidate = fenced.group(1) if fenced else (_BARE.search(reply).group(0) if _BARE.search(reply) else None)
    if not candidate:
        return None, None
    return candidate.strip().rstrip(";").strip(), None


def _preview(columns: list[str], rows: list[list], limit: int = 20) -> str:
    def fmt(v):
        if isinstance(v, float):
            return f"{v:,.2f}"
        if isinstance(v, int) and not isinstance(v, bool):
            return f"{v:,}"
        return "" if v is None else str(v)

    lines = [" | ".join(columns)] + [" | ".join(fmt(v) for v in row) for row in rows[:limit]]
    return "\n".join(lines)


def answer_data_question(question: str, llm, explain: bool = True, max_attempts: int = 3, conn=None) -> dict:
    """Generate SQL (with up to two self-corrections), run it through the guardrails and the database.

    Returns a dict with: status (answered | refused | blocked | error), sql, columns, rows, explanation,
    verdict fields and the list of attempts. Nothing is executed unless validate_sql passes.
    """
    s = settings()
    messages = [{"role": "system", "content": system_prompt()}, {"role": "user", "content": question}]
    attempts: list[dict] = []
    out = {"status": "error", "sql": None, "raw_sql": None, "columns": [], "rows": [], "explanation": None,
           "guardrail": None, "reasons": [], "attempts": attempts}

    for attempt in range(1, max_attempts + 1):
        reply = llm.chat(messages, max_tokens=400)
        sql, refusal = extract_sql(reply)
        record = {"attempt": attempt, "reply": reply[:2000]}
        attempts.append(record)

        if refusal is not None:
            record["outcome"] = "model_refused"
            out.update(status="refused", reasons=[refusal], guardrail="model_refused")
            return out

        verdict: Verdict = validate_sql(sql or "", max_rows=s.max_rows)
        out.update(raw_sql=sql, guardrail=verdict.category)
        if not verdict.ok:
            record["outcome"] = f"blocked:{verdict.category}"
            if verdict.retryable and attempt < max_attempts:
                messages += [{"role": "assistant", "content": reply},
                             {"role": "user", "content": f"That was rejected: {verdict.reasons[0]} "
                                                         "Reply with a corrected query in a ```sql block."}]
                continue
            out.update(status="blocked", reasons=verdict.reasons)
            return out

        try:
            result = db.run_query(verdict.sql, conn=conn)
        except pymysql.MySQLError as exc:
            code, msg = (exc.args + (None, None))[:2]
            record["outcome"] = f"db_error:{code}"
            if code in (1142, 1143, 1044, 1045, 1227):  # privilege errors: the database refused, do not retry
                out.update(status="blocked", sql=verdict.sql, guardrail="database_privileges", reasons=[str(msg)])
                return out
            if attempt < max_attempts:
                messages += [{"role": "assistant", "content": reply},
                             {"role": "user", "content": f"MySQL returned an error: {msg}. "
                                                         "Reply with a corrected query in a ```sql block."}]
                continue
            out.update(status="error", sql=verdict.sql, reasons=[str(msg)])
            return out

        record["outcome"] = "executed"
        out.update(status="answered", sql=verdict.sql, columns=result.columns, rows=result.rows,
                   limit_applied=verdict.limit_applied)
        if explain:
            # Continue the same conversation so the model's cached context (the schema) is reused.
            follow_up = messages + [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": (
                    f"The query returned {len(result.rows)} row(s):\n{_preview(result.columns, result.rows)}\n\n"
                    "Now answer the original question for a finance manager in two or three plain sentences. "
                    "Quote figures exactly as they appear above, state the currency where relevant, "
                    "use no numbers that are not in the result, and do not mention SQL.")},
            ]
            out["explanation"] = llm.chat(follow_up, max_tokens=220).strip()
        return out

    return out
