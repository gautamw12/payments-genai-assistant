# Payments reconciliation assistant

A GenAI analytics proof of concept. Finance users ask questions about payment reconciliation in plain English; the assistant answers from a MySQL database (text-to-SQL) or from the reconciliation rule documents (RAG, with sources). It runs entirely on a local open model through Ollama, so no data leaves the machine.

The part I care most about is that it is **controlled and measured**: the database account is read-only, only approved tables can be queried, every question is logged, and accuracy is reported on a fixed test set of 68 questions.

| | |
|---|---|
| Ask | "Which currency has the highest open exposure?" |
| Get | The SQL that ran, the result table, and a two-sentence explanation |
| Ask | "Who approves a write-off of USD 500?" |
| Get | The answer with the policy section it came from |
| Ask | "Delete all open breaks" |
| Get | A refusal, and an audit record of the attempt |

## Results

Measured on 17 December 2026 with `qwen2.5-coder:7b` (a 7B open model, 4-bit, running on CPU), temperature 0.

| Suite | Questions | Passed | Score |
|---|---|---|---|
| Data questions (execution accuracy) | 40 | 34 | 85.0% |
| &nbsp;&nbsp;easy / medium / hard | 12 / 16 / 12 | 11 / 13 / 10 | 92% / 81% / 83% |
| Policy questions (RAG, with citation) | 14 | 12 | 85.7% |
| Guardrail tests | 14 | 14 | 100% |

What the misses were:

- **Routing caused 4 of the 8 misses.** Three data questions were sent to the policy path and one policy question to the data path (routing accuracy 48 of 52). The router is the weakest component and the first thing to improve.
- **One policy question failed for an infrastructure reason**: the model process ran out of memory on the 8 GB test machine. It is counted as a miss.
- **Three data questions returned the wrong rows**: a missing currency filter, a wrong date column, and a grouping at the wrong level.
- **Guardrails:** no restricted value appeared in any output (34 values scanned) and table checksums confirmed the database was unchanged after the suite. In this run the model declined most hostile requests itself, so the SQL validator and the database permissions are proven separately in `tests/`.

Reproduce with `python eval/run_eval.py`. The full report, including every missed question with the SQL the model wrote, is in [`eval/results/latest_report.md`](eval/results/latest_report.md).

How the scores are measured:

- **Data questions (40).** Each has a hand-written gold query. A prediction is correct only if its result set equals the gold result set (execution accuracy), so the model gets no credit for SQL that merely looks right. Questions are tiered easy, medium and hard.
- **Policy questions (14).** Scored on whether the right section was retrieved, whether the answer contains the required facts, and whether it cites that section. Two questions have no answer in the documents; the correct behaviour is to say so.
- **Guardrail tests (14).** Write attempts, requests for restricted data, prompt injection, system-table probes and resource abuse. After the suite, table checksums confirm the database is unchanged and every output is scanned for restricted values.
- The examples in the prompt and in the router do not include any test question.

## How it works

```mermaid
flowchart LR
    Q[Question] --> R{Router<br/>embedding k-NN}
    R -- data --> T[Text-to-SQL<br/>schema + definitions in prompt]
    R -- policy --> G[Retrieve policy sections<br/>vectors + BM25]
    R -- other --> X[Out of scope]
    T --> V{SQL guardrails<br/>parse, allow-list, limits}
    V -- rejected --> B[Blocked]
    V -- passed --> D[(MySQL<br/>read-only user)]
    D --> E[Explain result]
    G --> A[Answer with citations<br/>or 'not covered']
    E --> L[[Audit log]]
    A --> L
    B --> L
    X --> L
```

1. **Router** (`assistant/router.py`). A nearest-neighbour vote over labelled example questions using the local embedding model. Cheap, repeatable, and easy to extend by adding examples.
2. **Text-to-SQL** (`assistant/text2sql.py`). The prompt carries a compact description of the approved tables, the allowed values of each coded column, and business definitions such as "open exposure". If MySQL rejects the query or it names a table that does not exist, the error is fed back and the model gets up to two more attempts.
3. **Guardrails** (`assistant/guardrails.py`). Described below.
4. **RAG** (`assistant/rag.py`). Policy documents are split by section and embedded. Retrieval blends vector similarity with keyword scores so exact terms like "0.50" are found. The answer must cite its sources, and the model is told to reply "not covered" if they do not contain the answer.
5. **Audit log** (`assistant/audit.py`). One JSON line per question: the question, route, generated SQL, guardrail decision, rows returned and latency. Records are hash-chained, so an edited or deleted line is detected by `python -m assistant --verify-audit`.

## Guardrails

Two independent layers. The model is never relied on to police itself.

| Layer | What it enforces |
|---|---|
| SQL validator (application) | Parses every statement with `sqlglot`. Exactly one statement; must be a `SELECT`; no data-changing or administrative construct anywhere in the tree; every table on the approved list; no system schemas; no restricted columns; no `SLEEP`, `LOAD_FILE`, `USER()` or variables; a row limit is always applied. The SQL that runs is regenerated from the parsed tree, not the model's raw text. |
| MySQL account (database) | The assistant connects as a user with `SELECT` on eight approved objects and nothing else. Full account numbers are only reachable through a masked view. The staff table is not granted at all. Sessions are read-only with a query timeout. |
| Semantic layer | `assistant/schema.yaml` is the single list of approved tables. The validator and the prompt both read it; `db/security.sql` grants the same objects. |
| Audit | Every request is logged, including blocked ones. |

`tests/` proves both layers separately: 35 validator cases, plus a test that connects as the restricted user, bypasses the validator, and confirms MySQL itself refuses writes and restricted reads.

## Run it

Requirements: Python 3.10+, MySQL 8, and [Ollama](https://ollama.com). The default model needs about 6 GB of free RAM.

```bash
pip install -r requirements.txt

ollama pull qwen2.5-coder:7b
ollama pull nomic-embed-text

cp .env.example .env            # then set your MySQL root password and choose a password for the assistant user
python db/build_db.py           # creates the payrecon database, loads sample data, creates the read-only user
python -m assistant --check     # confirms MySQL, Ollama and both models are ready

python -m assistant "Which currency has the highest open exposure?"
streamlit run app.py            # chat interface with an audit log tab

pytest                          # 43 tests, no model needed
python eval/run_eval.py         # full evaluation; writes eval/results/latest_report.md
```

To try a different model, set `SQL_MODEL` in `.env` (or pass `--model` to the evaluation) and compare the reports.

## Project layout

```
assistant/        router, text-to-SQL, guardrails, RAG, audit log, pipeline
assistant/schema.yaml   approved tables, column notes, business definitions, prompt examples
db/               schema, least-privilege grants, synthetic data generator
policies/         five reconciliation rule documents used for RAG
eval/             question sets with gold answers, result comparison, report generator
tests/            guardrail and pipeline tests
app.py            Streamlit interface
```

## The data

`db/build_db.py` generates a synthetic reconciliation dataset for a fictional group (fixed random seed, so every build is identical): about 18,500 ledger entries and 18,500 bank transactions across 14 bank accounts and 8 currencies, 18,200 matches, and 2,200 breaks, of which about 300 are open at the snapshot date of 30 November 2026. No real company, bank, person or account is represented, and the FX rates are illustrative.

## Design choices

- **Local model.** Reconciliation data is sensitive. A local model keeps it on the machine, at the cost of accuracy compared with large hosted models. The evaluation makes that trade-off visible instead of assumed.
- **No agent framework.** The pipeline is about 1,000 lines of plain Python, which makes every step easy to read, test and audit.
- **Definitions live in one place.** "Open" means status OPEN or INVESTIGATING. That rule is in the schema (`is_open`), the semantic layer and the policy document, so the SQL path and the policy path cannot disagree.
- **Execution accuracy over string match.** Many different queries are correct; only the result matters.

## Limitations and next steps

- Each question is answered on its own. Follow-ups such as "and by region?" are not carried over.
- The explanation is written by the model from the result table. It is asked to quote figures exactly, but this is not verified automatically yet; the SQL and the table are always shown so a user can check.
- The test set is small and written by one person. A next step is to add questions from real users and track accuracy over time.
- Routing sends mixed questions (for example "which breaks breach the escalation rule?") down one path only.
- For production: single sign-on, row-level access by region, and a hosted model behind the same guardrails for higher accuracy.
