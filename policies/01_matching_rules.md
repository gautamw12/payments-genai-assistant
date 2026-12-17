# Reconciliation Matching Rules (REC-POL-01)

*Sample policy written for this portfolio project. Meridian Group is a fictional company.*

## Purpose and scope
This policy sets out how ledger entries are matched to bank statement lines for every bank account held by a Meridian Group entity. It applies to all operating, collections and payroll accounts in all currencies.

## Matching hierarchy
Matching is attempted in three steps, in this order.

1. **Exact match.** The ledger entry and the bank line share the same account, currency, direction and payment reference, the amounts are identical, and the value dates are no more than 2 calendar days apart.
2. **Tolerance match.** As above, but the amounts may differ by no more than 0.50 in the transaction currency and the value dates may be up to 3 calendar days apart. The difference is posted to bank charges.
3. **Manual match.** An analyst matches the items by hand and records the reason and supporting evidence. A manual match above USD 50,000 must be reviewed by a second analyst before it is accepted.

Exact and tolerance matches are automatic. Manual matches are not counted in the auto-match rate.

## Daily cut-off and matching runs
Bank statements are loaded by 07:00 local time each business day. The automatic matching run starts at 07:30. Items still unmatched after two consecutive daily runs are raised as breaks under the Break Management Standard (REC-POL-02).

## Items that must not be auto-matched
The following always go to an analyst: any item on an inactive bank account, cheques presented more than 180 days after issue, and any bank line whose narrative carries no payment reference.

## Evidence and retention
Match evidence, including the rule applied and the amount difference, is kept for 7 years.
