1. Go to *Invoicing > Configuration > Settings > Promissory Notes* and review the
   journal, the accounts, the grace days and the product used to invoice the
   return fees. With the Spanish chart, the accounts 4310, 4311, 4315, 6653 and
   626 are proposed when the module is installed.
2. In the journal of the notes, check *Promissory Notes Portfolio*. Its incoming
   payment methods take the portfolio account of the settings as their outstanding
   receipts account. If they already had one it is kept, and another one can be
   chosen: it must allow reconciliation and be different from the account of the
   invoices.
3. In the journal of each bank set:
   - *Discounted Notes Debt Account*: debt with that bank (5208 in Spain).
   - *Promissory Notes Bridge Account*: where the amounts paid or charged by the
     bank wait for the bank statement. A reconcilable account, such as the one of
     outstanding receipts, is needed if the statements are recorded in Odoo. The
     account of the bank itself is only suitable when they are not: otherwise
     every amount would be counted twice.
