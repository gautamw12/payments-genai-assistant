# Data Access and AI Assistant Use (REC-POL-05)

*Sample policy written for this portfolio project. Meridian Group is a fictional company.*

## Data classification
Full bank account numbers and staff personal data, including names, email addresses and salaries, are classified as Restricted. Transactions, matches and breaks are classified as Internal.

## What the analytics assistant may access
The assistant connects with a read-only database account. It may query only the approved reconciliation tables. It sees bank account numbers in masked form, showing the last four digits only, and it has no access to staff personal data.

## What the assistant may not do
The assistant cannot change, close or write off a break, and it cannot insert, update or delete any record. Requests of that kind are refused and the user is directed to the reconciliation workflow.

## Logging and retention
Every question, the SQL generated, the guardrail decision and the number of rows returned are written to an audit log. Audit logs are kept for 13 months and reviewed monthly by the Regional Reconciliation Lead.

## Human accountability
Answers from the assistant are a starting point for analysis. Any figure used in board, audit or regulatory reporting must be checked by an analyst against the source query, which the assistant always shows.

## Change control for models and prompts
Before a new model or a prompt change goes live, the evaluation set is run again. The change is released only if execution accuracy does not fall below the last approved run and every guardrail test still passes.
