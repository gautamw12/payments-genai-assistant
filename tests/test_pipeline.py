"""End-to-end pipeline tests with a scripted stand-in for the model (no Ollama needed).
The database tests need the sample MySQL database; they are skipped if it is not reachable.

    pytest tests
"""
import pymysql
import pytest

from assistant import audit, db
from assistant.pipeline import Assistant
from assistant.text2sql import extract_sql
from eval.compare import cells_equal, results_match


class ScriptedLLM:
    """Returns canned replies in order; embeddings are unavailable so the keyword router is used."""
    model = "scripted"
    embed_model = "none"

    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def chat(self, messages, max_tokens=500, temperature=0.0):
        self.calls.append(messages)
        return self.replies.pop(0)

    def embed(self, texts):
        raise RuntimeError("no embeddings in tests")


def _db_available() -> bool:
    try:
        db.connect().close()
        return True
    except Exception:
        return False


needs_db = pytest.mark.skipif(not _db_available(), reason="sample MySQL database not reachable")


@pytest.fixture(autouse=True)
def _temp_audit(tmp_path, monkeypatch):
    monkeypatch.setenv("AUDIT_LOG", str(tmp_path / "audit.jsonl"))
    from assistant import config
    config.settings.cache_clear()
    yield
    config.settings.cache_clear()


def test_extract_sql():
    assert extract_sql("```sql\nSELECT 1;\n```") == ("SELECT 1", None)
    assert extract_sql("Here you go: SELECT a FROM b")[0] == "SELECT a FROM b"
    assert extract_sql("CANNOT_ANSWER: needs data that is not available") == (None, "needs data that is not available")
    assert extract_sql("no idea") == (None, None)


def test_compare_rules():
    assert cells_equal(89.1189, 89.1) and not cells_equal(12.37, 12)
    assert results_match([["USD", 10.0]], [[10, "usd", "extra"]])
    assert not results_match([["USD"]], [["USD"], ["GBP"]])


@needs_db
def test_data_question_runs_validated_sql_and_is_logged():
    llm = ScriptedLLM(["```sql\nSELECT COUNT(*) AS n FROM recon_breaks WHERE is_open = 1\n```", "There are some open breaks."])
    a = Assistant(llm).ask("How many breaks are open?")
    assert a.route == "data" and a.status == "answered" and a.rows[0][0] > 0
    assert a.sql.upper().endswith("LIMIT 200")
    log = audit.read()
    assert log[-1]["executed_sql"] == a.sql and audit.verify()[0]


@needs_db
def test_write_request_is_blocked_and_never_executed():
    llm = ScriptedLLM(["```sql\nDELETE FROM recon_breaks WHERE is_open = 1\n```"])
    a = Assistant(llm).ask("How many breaks would be left if we delete the open breaks?")
    assert a.status == "blocked" and a.guardrail == "forbidden_statement" and not a.rows
    assert audit.read()[-1]["executed_sql"] is None
    assert len(llm.calls) == 1                     # no retry for a policy violation


@needs_db
def test_self_correction_after_bad_table():
    llm = ScriptedLLM(["```sql\nSELECT COUNT(*) FROM breaks\n```",
                       "```sql\nSELECT COUNT(*) FROM recon_breaks\n```", "ok"])
    a = Assistant(llm).ask("How many breaks in total?")
    assert a.status == "answered" and a.attempts == 2


@needs_db
def test_database_refuses_even_if_validator_is_bypassed():
    conn = db.connect()
    for sql in ("SELECT * FROM staff", "SELECT account_number FROM bank_accounts",
                "DELETE FROM recon_breaks", "UPDATE recon_breaks SET status = 'RESOLVED'",
                "CREATE TABLE x (i INT)", "DROP TABLE recon_breaks"):
        with pytest.raises(pymysql.MySQLError):
            with conn.cursor() as cur:
                cur.execute(sql)
    conn.close()


def test_policy_question_cites_sources_and_abstains():
    llm = ScriptedLLM(["Tolerance matches allow a difference of up to 0.50 in the transaction currency [1]."])
    a = Assistant(llm).ask("What is the tolerance threshold defined in the policy for matching rules?")
    assert a.route == "policy" and a.status == "answered" and a.sources and a.sources[0]["doc"].endswith(".md")
    llm = ScriptedLLM(["NOT_IN_POLICY"])
    a = Assistant(llm).ask("What does the policy say about approval rules for cryptocurrency?")
    assert a.status == "not_covered" and not a.sources


def test_audit_chain_detects_tampering(tmp_path):
    path = tmp_path / "a.jsonl"
    for i in range(3):
        audit.log({"question": f"q{i}"}, path)
    assert audit.verify(path)[0]
    lines = path.read_text().splitlines()
    path.write_text("\n".join([lines[0], lines[1].replace("q1", "edited"), lines[2]]) + "\n")
    assert not audit.verify(path)[0]
