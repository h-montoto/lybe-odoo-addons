The module installs automatically when both `account_invoice_merge` and
`subscription_oca` are installed, and adds no menus or views.

1. Go to *Invoicing > Customers > Invoices* and select the draft invoices to
   merge.
2. Run *Action > Merge Partner Invoice*.
3. The merged invoice keeps the subscription of the original invoices and
   shows up in the subscription's invoice list.

The subscription is only carried over when all the original invoices that
have one share the same subscription. If they belong to different
subscriptions, the merged invoice is left without any, because an invoice can
only be linked to one subscription.

Keep in mind that `account_invoice_merge` only merges invoices that share
customer, salesperson, journal, currency, company and recipient bank account.
If any of these differs, even when it is empty on one invoice, the wizard
returns the list of the selected invoices without merging them. Invoices
created by `subscription_oca` take the salesperson from the subscription and
the first bank account of the company, so check those two fields first.
