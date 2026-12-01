Glue module between `account_invoice_merge` and `subscription_oca`.

`subscription_oca` links each invoice to its subscription through the
*Subscription* field on the invoice header. When draft invoices are merged
with `account_invoice_merge`, the new invoice is built without that field, so
it disappears from the subscription's invoice list and only the cancelled
originals stay linked.

This module restores the link on the merged invoice whenever the original
invoices belong to a single subscription. The usual case is merging the
recurring invoice of a subscription with an invoice coming from a sale order
for the same customer.

The links to sale orders are not affected: `account_invoice_merge` already
keeps them at line level.
