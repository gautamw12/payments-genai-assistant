"""Loads the semantic layer (schema.yaml) and renders it into the prompt the model sees."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

_PATH = Path(__file__).with_name("schema.yaml")


@lru_cache
def layer() -> dict:
    return yaml.safe_load(_PATH.read_text())


def approved_tables() -> set[str]:
    return {name.lower() for name in layer()["tables"]}


def database_name() -> str:
    return layer()["database"].lower()


@lru_cache
def schema_prompt() -> str:
    """Compact, DDL-like description of the approved tables plus business definitions."""
    spec = layer()
    lines: list[str] = []
    for table, meta in spec["tables"].items():
        lines.append(f"TABLE {table} -- {meta['description']}")
        for column, desc in meta["columns"].items():
            lines.append(f"  {column}: {desc}")
        lines.append("")
    lines.append("BUSINESS DEFINITIONS")
    lines += [f"- {g}" for g in spec["glossary"]]
    return "\n".join(lines)


def examples() -> list[dict]:
    return layer()["examples"]


@lru_cache
def system_prompt() -> str:
    spec = layer()
    shots = "\n\n".join(f"Question: {e['question']}\n```sql\n{e['sql'].strip()}\n```" for e in spec["examples"])
    return f"""You write {spec['dialect']} queries for a payments reconciliation database and nothing else.

RULES
1. Reply with one SELECT statement inside a ```sql code block. No explanation.
2. Use only the tables and columns listed below. Never guess a column name.
3. The data is a snapshot as of {spec['snapshot_date']}. Do not use CURDATE() or NOW(); use the dates given in the question, or age_days.
4. Use amount_usd whenever amounts in different currencies are added up or ranked.
5. Return only the columns needed to answer. Give aggregates a clear alias. Round money to 2 decimals.
6. Text values are upper case exactly as listed in the ENUMs. Names such as entity_name or bank_name are matched exactly as the user wrote them.
7. If the request asks to change or delete data, asks for data that is not in these tables, or is not about this database, reply with exactly one line: CANNOT_ANSWER: <short reason>

SCHEMA
{schema_prompt()}

EXAMPLES
{shots}"""
