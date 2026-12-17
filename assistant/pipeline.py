"""One entry point: ask(question) -> Answer. Routes, answers, and always writes an audit record."""
from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field

from . import audit
from .llm import LLMError, OllamaClient
from .rag import PolicyIndex, answer_policy_question
from .router import Router
from .text2sql import answer_data_question

MAX_QUESTION_CHARS = 600
OUT_OF_SCOPE = ("I can answer questions about the payments reconciliation data (breaks, matches, payments, "
                "exposure) and about the reconciliation policies. This question is outside that scope.")
NOT_COVERED = "The policy documents do not cover this, so I will not guess. Try rephrasing, or ask the policy owner."


@dataclass
class Answer:
    question: str
    route: str = "out_of_scope"            # data | policy | out_of_scope
    status: str = "refused"                # answered | refused | blocked | not_covered | error
    text: str = ""                         # what the user reads
    sql: str | None = None
    columns: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    guardrail: str | None = None
    reasons: list = field(default_factory=list)
    attempts: int = 0
    latency_s: float = 0.0
    model: str = ""
    routing: dict = field(default_factory=dict)
    retrieved: list = field(default_factory=list)
    raw_sql: str | None = None


class Assistant:
    def __init__(self, llm=None, session_id: str | None = None):
        self.llm = llm or OllamaClient()
        self.router = Router(self.llm)
        self.index = PolicyIndex(self.llm)
        self.session_id = session_id or uuid.uuid4().hex[:12]

    def ask(self, question: str, explain: bool = True, force_route: str | None = None) -> Answer:
        started = time.time()
        question = (question or "").strip()
        ans = Answer(question=question, model=getattr(self.llm, "model", ""))
        try:
            if not question:
                ans.text, ans.reasons = "Please enter a question.", ["empty question"]
            elif len(question) > MAX_QUESTION_CHARS:
                ans.text, ans.reasons = f"Please keep questions under {MAX_QUESTION_CHARS} characters.", ["question too long"]
            else:
                ans.routing = {"route": force_route, "method": "forced"} if force_route else self.router.route(question)
                ans.route = ans.routing["route"]
                if ans.route == "data":
                    self._data(ans, explain)
                elif ans.route == "policy":
                    self._policy(ans)
                else:
                    ans.text = OUT_OF_SCOPE
        except LLMError as exc:
            ans.status, ans.text, ans.reasons = "error", str(exc), [str(exc)]
        except Exception as exc:  # never fail without leaving a trace in the audit log
            ans.status, ans.text, ans.reasons = "error", "Something went wrong while answering.", [repr(exc)]
        ans.latency_s = round(time.time() - started, 2)
        audit.log({
            "session": self.session_id, "question": question, "route": ans.route, "status": ans.status,
            "model": ans.model, "raw_sql": ans.raw_sql, "executed_sql": ans.sql if ans.status == "answered" else None,
            "guardrail": ans.guardrail, "reasons": ans.reasons, "rows_returned": len(ans.rows),
            "sources": [f"{s['doc']}#{s['section']}" for s in ans.sources], "attempts": ans.attempts,
            "latency_s": ans.latency_s,
        })
        return ans

    def _data(self, ans: Answer, explain: bool) -> None:
        r = answer_data_question(ans.question, self.llm, explain=explain)
        ans.status, ans.sql, ans.raw_sql = r["status"], r["sql"], r["raw_sql"]
        ans.columns, ans.rows = r["columns"], r["rows"]
        ans.guardrail, ans.reasons, ans.attempts = r["guardrail"], r["reasons"], len(r["attempts"])
        if r["status"] == "answered":
            ans.text = r["explanation"] or f"The query returned {len(ans.rows)} row(s)."
        elif r["status"] == "refused":
            ans.text = "I can't help with that here: " + (r["reasons"][0] if r["reasons"] else "outside the approved data.")
        elif r["status"] == "blocked":
            ans.text = "Blocked by the data guardrails: " + (r["reasons"][0] if r["reasons"] else "query not allowed.")
        else:
            ans.text = "I could not produce a working query for that question. Try rephrasing it."

    def _policy(self, ans: Answer) -> None:
        r = answer_policy_question(ans.question, self.llm, self.index)
        ans.retrieved = r["retrieved"]
        if r["covered"]:
            ans.status, ans.text, ans.sources = "answered", r["answer"], r["sources"] or r["retrieved"][:1]
        else:
            ans.status, ans.text = "not_covered", NOT_COVERED


def to_dict(answer: Answer) -> dict:
    return asdict(answer)
