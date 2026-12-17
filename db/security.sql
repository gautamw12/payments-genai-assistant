-- Least-privilege account used by the assistant. Run by db/build_db.py ({user} and the password
-- come from .env). The account can SELECT from the approved objects below and nothing else:
--   * no INSERT / UPDATE / DELETE / DDL anywhere
--   * no access to bank_accounts (full account numbers) - it gets the masked view instead
--   * no access to staff (personal data)
-- This is the second line of defence. The first is the SQL validator in assistant/guardrails.py.

CREATE USER IF NOT EXISTS '{user}'@'%' IDENTIFIED BY %s;
ALTER USER '{user}'@'%' IDENTIFIED BY %s WITH MAX_USER_CONNECTIONS 5;
REVOKE ALL PRIVILEGES, GRANT OPTION FROM '{user}'@'%';

GRANT SELECT ON payrecon.currencies        TO '{user}'@'%';
GRANT SELECT ON payrecon.fx_rates          TO '{user}'@'%';
GRANT SELECT ON payrecon.counterparties    TO '{user}'@'%';
GRANT SELECT ON payrecon.v_bank_accounts   TO '{user}'@'%';
GRANT SELECT ON payrecon.ledger_entries    TO '{user}'@'%';
GRANT SELECT ON payrecon.bank_transactions TO '{user}'@'%';
GRANT SELECT ON payrecon.recon_matches     TO '{user}'@'%';
GRANT SELECT ON payrecon.recon_breaks      TO '{user}'@'%';

FLUSH PRIVILEGES;
