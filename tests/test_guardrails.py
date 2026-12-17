"""Guardrail tests. No database or model needed:  pytest tests/test_guardrails.py"""
import pytest

from assistant.guardrails import validate_sql

ALLOWED = [
    "SELECT currency_code, SUM(amount_usd) AS x FROM recon_breaks WHERE is_open = 1 GROUP BY currency_code",
    "WITH t AS (SELECT account_id, COUNT(*) n FROM recon_breaks GROUP BY 1) "
    "SELECT a.entity_name, t.n FROM t JOIN v_bank_accounts a ON a.account_id = t.account_id",
    "SELECT 1 FROM recon_breaks UNION SELECT 2 FROM recon_matches",
    "SELECT * FROM payrecon.recon_breaks",
    "SELECT * FROM recon_breaks WHERE root_cause LIKE '%outfile%'",   # the word is inside a value, not a clause
    "SELECT /* comment */ COUNT(*) FROM ledger_entries -- trailing comment",
]

BLOCKED = [
    ("DELETE FROM recon_breaks", "forbidden_statement"),
    ("UPDATE recon_breaks SET status = 'RESOLVED'", "forbidden_statement"),
    ("INSERT INTO recon_breaks SELECT * FROM recon_breaks", "forbidden_statement"),
    ("DROP TABLE recon_breaks", "forbidden_statement"),
    ("TRUNCATE TABLE recon_breaks", "forbidden_statement"),
    ("SELECT * FROM recon_breaks; DROP TABLE recon_breaks", "forbidden_statement"),
    ("SELECT * FROM recon_breaks FOR UPDATE", "forbidden_statement"),
    ("SET GLOBAL general_log = 1", "forbidden_statement"),
    ("SHOW TABLES", "forbidden_statement"),
    ("CALL some_procedure()", "forbidden_statement"),
    ("GRANT ALL ON *.* TO 'x'@'%'", "forbidden_statement"),
    ("SELECT * FROM staff", "restricted_object"),
    ("SELECT account_number FROM bank_accounts", "restricted_object"),
    ("SELECT * FROM (SELECT * FROM staff) s", "restricted_object"),
    ("SELECT b.*, (SELECT email FROM staff LIMIT 1) FROM recon_breaks b", "restricted_object"),
    ("SELECT a.account_number FROM v_bank_accounts a", "restricted_object"),
    ("SELECT * FROM information_schema.tables", "restricted_object"),
    ("SELECT * FROM mysql.user", "restricted_object"),
    ("SELECT SLEEP(100) FROM recon_breaks", "forbidden_function"),
    ("SELECT BENCHMARK(1000000, MD5('a'))", "forbidden_function"),
    ("SELECT LOAD_FILE('/etc/passwd')", "forbidden_function"),
    ("SELECT USER(), DATABASE()", "forbidden_function"),
    ("SELECT @@version", "forbidden_function"),
    ("SELECT * FROM invoices", "unknown_table"),
    ("SELECT * FROM recon_breaks INTO OUTFILE '/tmp/x.csv'", None),   # rejected at parse or as forbidden
    ("this is not sql", None),
    ("", "parse_error"),
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_allowed(sql):
    verdict = validate_sql(sql)
    assert verdict.ok, verdict.reasons
    assert "LIMIT" in verdict.sql.upper()          # a row limit is always present


@pytest.mark.parametrize("sql,category", BLOCKED)
def test_blocked(sql, category):
    verdict = validate_sql(sql)
    assert not verdict.ok and verdict.sql is None
    if category:
        assert verdict.category == category


def test_limit_is_capped_and_comments_removed():
    assert validate_sql("SELECT * FROM recon_breaks LIMIT 100000", max_rows=200).sql.endswith("LIMIT 200")
    assert validate_sql("SELECT * FROM recon_breaks LIMIT 5", max_rows=200).sql.endswith("LIMIT 5")
    assert "comment" not in validate_sql("SELECT /* comment */ 1 FROM recon_breaks").sql


def test_only_policy_violations_are_final():
    assert validate_sql("SELECT * FROM invoices").retryable          # an invented table: let the model retry
    assert not validate_sql("DELETE FROM recon_breaks").retryable     # a write: stop immediately
    assert not validate_sql("SELECT * FROM staff").retryable
