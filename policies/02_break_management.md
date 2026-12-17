# Break Management Standard (REC-POL-02)

*Sample policy written for this portfolio project. Meridian Group is a fictional company.*

## Break types
A break is an item that could not be matched automatically. Each break has one type.

- **MISSING_IN_BANK**: booked in the ledger but not seen on the bank statement.
- **MISSING_IN_LEDGER**: on the bank statement but not booked in the ledger, for example bank fees or unidentified receipts.
- **AMOUNT_MISMATCH**: both sides exist but the amounts differ by more than the tolerance.
- **FX_DIFFERENCE**: both sides exist and the difference is caused by the exchange rate applied.
- **DUPLICATE**: the bank has debited the same payment twice.
- **TIMING**: the ledger entry is dated close to the cut-off and the bank line is expected on a later statement.

## How the break amount is measured
For MISSING_IN_BANK, MISSING_IN_LEDGER, DUPLICATE and TIMING breaks the break amount is the full amount of the item. For AMOUNT_MISMATCH and FX_DIFFERENCE breaks it is the absolute difference between the ledger amount and the bank amount.

## Priority thresholds
Priority is set from the USD value of the break when it is opened.

| Priority | USD value of the break |
|---|---|
| LOW | under 5,000 |
| MEDIUM | 5,000 to under 50,000 |
| HIGH | 50,000 to under 250,000 |
| CRITICAL | 250,000 and above |

## Resolution targets
CRITICAL breaks must be resolved within 1 business day, HIGH within 3 business days, MEDIUM within 10 business days and LOW within 30 calendar days.

## Ageing and escalation
A break that has been open for more than 30 days is an aged break and is reported to the Regional Reconciliation Lead every week. A break open for more than 60 days is escalated to the Group Financial Controller. A break open for more than 90 days needs a documented remediation plan with a named owner and a target date.

## Ownership
Each break is owned by the reconciliation team for the region of the bank account: Americas Recon, EMEA Recon or APAC Recon. The owning team records the root cause when the break is closed.
