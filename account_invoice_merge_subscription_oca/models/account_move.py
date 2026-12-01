# Copyright 2026 LyBe Creators
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo import api, models


class AccountMove(models.Model):
    _inherit = "account.move"

    @api.model
    def merge_callback(self, invoices_info, old_invoices):
        """Carry the subscription of the merged invoices over to the new one.

        ``subscription_oca`` links invoices to their subscription through a
        header field, which ``account_invoice_merge`` does not copy. The link
        is restored only when the original invoices point to a single
        subscription: an invoice can belong to one subscription at most.

        ``invoices_info`` maps every new invoice id to its original ids, while
        ``old_invoices`` only holds the last merged group, so the mapping is
        the reliable source here.
        """
        res = super().merge_callback(invoices_info, old_invoices)
        for new_invoice_id, old_invoice_ids in invoices_info.items():
            subscription = self.browse(old_invoice_ids).subscription_id
            if len(subscription) == 1:
                self.browse(new_invoice_id).subscription_id = subscription
        return res
