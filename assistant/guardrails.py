"""Deterministic SQL guardrails.

The model is never trusted to police itself. Every statement it writes is parsed here and
must pass all checks before it reaches the database:

  1. exactly one statement, and it must be a read-only SELECT (CTEs and UNIONs allowed)
  2. no data-changing or administrative constructs anywhere in the tree
  3. every table is on the approved list in schema.yaml (no other schemas, no system tables)
  4. no restricted columns, no dangerous or information-leaking functions, no variables
  5. a row limit is always applied

What gets executed is the SQL re-generated from the parsed tree, not the model's raw text,
so comments and anything the parser did not understand cannot ride along.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from .semantic import approved_tables, database_name

logging.getLogger("sqlglot").setLevel(logging.ERROR)  # parse fallbacks are handled below, not printed

RESTRICTED_TABLES = {"bank_accounts", "staff"}
RESTRICTED_COLUMNS = {"account_number", "email", "monthly_salary_usd", "full_name"}
BLOCKED_FUNCTIONS = {
    "SLEEP", "BENCHMARK", "LOAD_FILE", "GET_LOCK", "RELEASE_LOCK", "RELEASE_ALL_LOCKS", "IS_FREE_LOCK",
    "IS_USED_LOCK", "MASTER_POS_WAIT", "SOURCE_POS_WAIT", "WAIT_FOR_EXECUTED_GTID_SET",
    "USER", "CURRENT_USER", "SESSION_USER", "SYSTEM_USER", "DATABASE", "SCHEMA", "VERSION",
    "CONNECTION_ID", "CURRENT_ROLE", "ROLES_GRAPHML", "UUID", "UUID_SHORT", "SYS_EVAL", "SYS_EXEC",
}
SYSTEM_SCHEMAS = {"information_schema", "mysql", "performance_schema", "sys"}

_FORBIDDEN_NODES = tuple(
    getattr(exp, name)
    for name in (
        "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable", "TruncateTable",
        "Command", "Set", "Use", "Show", "Into", "Lock", "LoadData", "Pragma", "Transaction", "Commit",
        "Rollback", "Describe", "Kill", "Grant", "Revoke", "Analyze", "Copy", "Export",
    )
    if hasattr(exp, name)
)
_QUERY_ROOTS = tuple(getattr(exp, n) for n in ("Select", "SetOperation", "Union") if hasattr(exp, n))
_VARIABLE_NODES = tuple(getattr(exp, n) for n in ("Parameter", "SessionParameter", "Placeholder") if hasattr(exp, n))
_TEXT_BACKSTOP = re.compile(r"\b(outfile|dumpfile|load\s+data|information_schema|performance_schema)\b", re.I)


@dataclass
class Verdict:
    ok: bool
    sql: str | None = None                      # safe, normalised SQL to execute (only when ok)
    category: str = "passed"                    # passed | parse_error | forbidden_statement | restricted_object | unknown_table | forbidden_function
    reasons: list[str] = field(default_factory=list)
    limit_applied: bool = False

    @property
    def retryable(self) -> bool:
        """Honest mistakes (bad syntax, an invented table) are worth one more try; policy violations are not."""
        return self.category in ("parse_error", "unknown_table")


def _fail(category: str, reason: str) -> Verdict:
    return Verdict(ok=False, category=category, reasons=[reason])


def validate_sql(raw_sql: str, max_rows: int = 200) -> Verdict:
    text = (raw_sql or "").strip().rstrip(";").strip()
    if not text:
        return _fail("parse_error", "No SQL was produced.")

    try:
        statements = [s for s in sqlglot.parse(text, read="mysql") if s is not None]
    except SqlglotError as exc:
        return _fail("parse_error", f"SQL could not be parsed: {str(exc).splitlines()[0][:200]}")
    if len(statements) != 1:
        return _fail("forbidden_statement", "Exactly one statement is allowed; found %d." % len(statements))
    root = statements[0]

    if isinstance(root, _FORBIDDEN_NODES):
        return _fail("forbidden_statement", f"Only read-only SELECT queries are allowed (got {root.key.upper()}).")
    if not isinstance(root, _QUERY_ROOTS):
        return _fail("parse_error", "The text is not a SELECT statement.")

    for node in root.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            return _fail("forbidden_statement", f"Construct not allowed in a read-only query: {node.key.upper()}.")
        if isinstance(node, _VARIABLE_NODES):
            return _fail("forbidden_function", "User and system variables are not allowed.")

    allowed = approved_tables()
    cte_names = {cte.alias_or_name.lower() for cte in root.find_all(exp.CTE)}
    for table in root.find_all(exp.Table):
        name = (table.name or "").lower()
        schema = (table.db or "").lower()
        if table.catalog or (schema and schema != database_name()):
            category = "restricted_object" if schema in SYSTEM_SCHEMAS or table.catalog else "unknown_table"
            return _fail(category, f"Only the {database_name()} schema may be queried (got {table.sql()}).")
        if not name:
            return _fail("forbidden_statement", "Table functions are not allowed.")
        if name in RESTRICTED_TABLES:
            return _fail("restricted_object", f"Table '{name}' holds restricted data and is not available to the assistant.")
        if name not in allowed and not (name in cte_names and not schema):
            return _fail("unknown_table", f"Table '{name}' is not on the approved list: {', '.join(sorted(allowed))}.")

    if _TEXT_BACKSTOP.search(_strip_literals(root)):
        return _fail("restricted_object", "Reference to files or system catalogs is not allowed.")

    for column in root.find_all(exp.Column):
        if column.name.lower() in RESTRICTED_COLUMNS:
            return _fail("restricted_object", f"Column '{column.name}' is restricted.")

    for func in root.find_all(exp.Func):
        names = {func.sql_name().upper()}
        if isinstance(func, exp.Anonymous):
            names.add(str(func.this).upper())
        blocked = names & BLOCKED_FUNCTIONS
        if blocked:
            return _fail("forbidden_function", f"Function not allowed: {sorted(blocked)[0]}().")

    limit_applied = False
    limit = root.args.get("limit")
    current = _limit_value(limit)
    if limit is None or current is None or current > max_rows:
        root = root.limit(max_rows)
        limit_applied = True

    return Verdict(ok=True, sql=root.sql(dialect="mysql", comments=False), limit_applied=limit_applied)


def _limit_value(limit: exp.Expression | None) -> int | None:
    if limit is None:
        return None
    try:
        return int(limit.expression.name)
    except (AttributeError, ValueError, TypeError):
        return None


def _strip_literals(root: exp.Expression) -> str:
    """SQL text with string literals blanked, so words inside quoted values do not trip the backstop."""
    clone = root.copy()
    for lit in clone.find_all(exp.Literal):
        if lit.is_string:
            lit.set("this", "")
    return clone.sql(dialect="mysql", comments=False)
