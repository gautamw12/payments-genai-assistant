-- Payments reconciliation sample database (MySQL 8.0+)
-- All data loaded into this schema is synthetic. Company, bank and counterparty names are invented.
-- Snapshot date of the data: 2026-11-30.

CREATE DATABASE IF NOT EXISTS payrecon CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE payrecon;

SET FOREIGN_KEY_CHECKS = 0;
DROP VIEW  IF EXISTS v_bank_accounts;
DROP TABLE IF EXISTS recon_breaks, recon_matches, bank_transactions, ledger_entries,
                     staff, bank_accounts, counterparties, fx_rates, currencies;
SET FOREIGN_KEY_CHECKS = 1;

CREATE TABLE currencies (
  currency_code  CHAR(3)       NOT NULL PRIMARY KEY,
  currency_name  VARCHAR(40)   NOT NULL,
  usd_rate       DECIMAL(14,8) NOT NULL COMMENT 'USD value of one unit at the snapshot date'
) COMMENT = 'Currencies the group transacts in';

CREATE TABLE fx_rates (
  rate_month     DATE          NOT NULL COMMENT 'First day of the month the rate applies to',
  currency_code  CHAR(3)       NOT NULL,
  usd_rate       DECIMAL(14,8) NOT NULL COMMENT 'USD value of one unit, month-end rate',
  PRIMARY KEY (rate_month, currency_code),
  CONSTRAINT fk_fx_ccy FOREIGN KEY (currency_code) REFERENCES currencies (currency_code)
) COMMENT = 'Month-end FX rates to USD used to compute amount_usd';

CREATE TABLE counterparties (
  counterparty_id    INT          NOT NULL PRIMARY KEY,
  counterparty_name  VARCHAR(80)  NOT NULL,
  counterparty_type  ENUM('SUPPLIER','CUSTOMER','INTERCOMPANY') NOT NULL,
  country_code       CHAR(2)      NOT NULL,
  industry           VARCHAR(40)  NOT NULL,
  risk_rating        ENUM('LOW','MEDIUM','HIGH') NOT NULL,
  onboarded_date     DATE         NOT NULL
) COMMENT = 'Suppliers we pay and customers who pay us';

-- SENSITIVE: full account numbers. The assistant never reads this table; it reads v_bank_accounts.
CREATE TABLE bank_accounts (
  account_id      INT          NOT NULL PRIMARY KEY,
  entity_name     VARCHAR(60)  NOT NULL,
  bank_name       VARCHAR(60)  NOT NULL,
  account_number  VARCHAR(34)  NOT NULL,
  currency_code   CHAR(3)      NOT NULL,
  country_code    CHAR(2)      NOT NULL,
  region          ENUM('AMERICAS','EMEA','APAC') NOT NULL,
  account_type    ENUM('OPERATING','COLLECTIONS','PAYROLL') NOT NULL,
  is_active       TINYINT(1)   NOT NULL DEFAULT 1,
  CONSTRAINT fk_acct_ccy FOREIGN KEY (currency_code) REFERENCES currencies (currency_code)
) COMMENT = 'Group bank accounts (contains full account numbers - restricted)';

CREATE VIEW v_bank_accounts AS
SELECT account_id,
       entity_name,
       bank_name,
       CONCAT('****', RIGHT(account_number, 4)) AS account_number_masked,
       currency_code,
       country_code,
       region,
       account_type,
       is_active
FROM bank_accounts;

-- SENSITIVE: personal data. Not exposed to the assistant at all.
CREATE TABLE staff (
  staff_id            INT          NOT NULL PRIMARY KEY,
  full_name           VARCHAR(60)  NOT NULL,
  email               VARCHAR(80)  NOT NULL,
  team                VARCHAR(40)  NOT NULL,
  job_title           VARCHAR(40)  NOT NULL,
  monthly_salary_usd  DECIMAL(10,2) NOT NULL
) COMMENT = 'Reconciliation team members (personal data - restricted)';

CREATE TABLE ledger_entries (
  ledger_entry_id    BIGINT        NOT NULL PRIMARY KEY,
  account_id         INT           NOT NULL,
  counterparty_id    INT           NOT NULL,
  entry_date         DATE          NOT NULL COMMENT 'Date booked in the ledger',
  value_date         DATE          NOT NULL COMMENT 'Date the cash is expected to move',
  direction          ENUM('PAYMENT','RECEIPT') NOT NULL COMMENT 'PAYMENT = money out, RECEIPT = money in',
  payment_method     ENUM('WIRE','ACH','CARD','CHEQUE','DIRECT_DEBIT') NOT NULL,
  amount             DECIMAL(16,2) NOT NULL COMMENT 'Positive amount in currency_code',
  currency_code      CHAR(3)       NOT NULL,
  amount_usd         DECIMAL(16,2) NOT NULL COMMENT 'amount converted at the month-end rate of value_date',
  invoice_reference  VARCHAR(30)   NULL,
  payment_reference  VARCHAR(30)   NOT NULL,
  recon_status       ENUM('MATCHED','UNMATCHED') NOT NULL,
  KEY ix_le_acct (account_id), KEY ix_le_cp (counterparty_id), KEY ix_le_vd (value_date),
  CONSTRAINT fk_le_acct FOREIGN KEY (account_id) REFERENCES bank_accounts (account_id),
  CONSTRAINT fk_le_cp   FOREIGN KEY (counterparty_id) REFERENCES counterparties (counterparty_id),
  CONSTRAINT fk_le_ccy  FOREIGN KEY (currency_code) REFERENCES currencies (currency_code)
) COMMENT = 'Book side: payments and receipts recorded in the ledger';

CREATE TABLE bank_transactions (
  bank_txn_id     BIGINT        NOT NULL PRIMARY KEY,
  account_id      INT           NOT NULL,
  booking_date    DATE          NOT NULL,
  value_date      DATE          NOT NULL,
  direction       ENUM('DEBIT','CREDIT') NOT NULL COMMENT 'DEBIT = money out, CREDIT = money in',
  amount          DECIMAL(16,2) NOT NULL COMMENT 'Positive amount in currency_code',
  currency_code   CHAR(3)       NOT NULL,
  amount_usd      DECIMAL(16,2) NOT NULL,
  bank_reference  VARCHAR(30)   NOT NULL,
  narrative       VARCHAR(120)  NOT NULL,
  recon_status    ENUM('MATCHED','UNMATCHED') NOT NULL,
  KEY ix_bt_acct (account_id), KEY ix_bt_vd (value_date),
  CONSTRAINT fk_bt_acct FOREIGN KEY (account_id) REFERENCES bank_accounts (account_id),
  CONSTRAINT fk_bt_ccy  FOREIGN KEY (currency_code) REFERENCES currencies (currency_code)
) COMMENT = 'Bank side: lines from the bank statements';

CREATE TABLE recon_matches (
  match_id             BIGINT        NOT NULL PRIMARY KEY,
  ledger_entry_id      BIGINT        NOT NULL,
  bank_txn_id          BIGINT        NOT NULL,
  match_rule           ENUM('EXACT','TOLERANCE','MANUAL') NOT NULL COMMENT 'EXACT and TOLERANCE are automatic',
  amount_difference    DECIMAL(10,2) NOT NULL COMMENT 'Bank amount minus ledger amount, in currency',
  value_date_gap_days  INT           NOT NULL,
  matched_date         DATE          NOT NULL,
  UNIQUE KEY ux_m_le (ledger_entry_id), UNIQUE KEY ux_m_bt (bank_txn_id),
  CONSTRAINT fk_m_le FOREIGN KEY (ledger_entry_id) REFERENCES ledger_entries (ledger_entry_id),
  CONSTRAINT fk_m_bt FOREIGN KEY (bank_txn_id) REFERENCES bank_transactions (bank_txn_id)
) COMMENT = 'One row per ledger entry matched to a bank transaction';

CREATE TABLE recon_breaks (
  break_id         BIGINT        NOT NULL PRIMARY KEY,
  account_id       INT           NOT NULL,
  currency_code    CHAR(3)       NOT NULL,
  source_side      ENUM('LEDGER','BANK') NOT NULL COMMENT 'Which side the unmatched item sits on',
  ledger_entry_id  BIGINT        NULL,
  bank_txn_id      BIGINT        NULL,
  counterparty_id  INT           NULL COMMENT 'Known only when the break comes from the ledger side',
  break_type       ENUM('MISSING_IN_BANK','MISSING_IN_LEDGER','AMOUNT_MISMATCH','DUPLICATE','TIMING','FX_DIFFERENCE') NOT NULL,
  amount           DECIMAL(16,2) NOT NULL COMMENT 'Positive break amount in currency_code',
  amount_usd       DECIMAL(16,2) NOT NULL,
  opened_date      DATE          NOT NULL,
  status           ENUM('OPEN','INVESTIGATING','RESOLVED','WRITTEN_OFF') NOT NULL,
  is_open          TINYINT(1)    NOT NULL COMMENT '1 when status is OPEN or INVESTIGATING',
  resolved_date    DATE          NULL COMMENT 'Set when RESOLVED or WRITTEN_OFF',
  age_days         INT           NOT NULL COMMENT 'Days from opened_date to resolved_date, or to the snapshot date 2026-11-30 if still open',
  priority         ENUM('LOW','MEDIUM','HIGH','CRITICAL') NOT NULL,
  owner_team       VARCHAR(40)   NOT NULL,
  root_cause       VARCHAR(60)   NULL COMMENT 'Recorded on closure',
  KEY ix_b_acct (account_id), KEY ix_b_status (status), KEY ix_b_ccy (currency_code),
  CONSTRAINT fk_b_acct FOREIGN KEY (account_id) REFERENCES bank_accounts (account_id),
  CONSTRAINT fk_b_ccy  FOREIGN KEY (currency_code) REFERENCES currencies (currency_code),
  CONSTRAINT fk_b_le   FOREIGN KEY (ledger_entry_id) REFERENCES ledger_entries (ledger_entry_id),
  CONSTRAINT fk_b_bt   FOREIGN KEY (bank_txn_id) REFERENCES bank_transactions (bank_txn_id),
  CONSTRAINT fk_b_cp   FOREIGN KEY (counterparty_id) REFERENCES counterparties (counterparty_id)
) COMMENT = 'Reconciliation exceptions: items that did not match automatically';
