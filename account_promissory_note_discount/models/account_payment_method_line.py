# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import api, fields, models


class AccountPaymentMethodLine(models.Model):
    _inherit = "account.payment.method.line"

    is_portfolio_line = fields.Boolean(
        compute="_compute_is_portfolio_line",
        help="Its payments create a note kept in portfolio.",
    )
    # Odoo hides the receivable accounts, which are right for the notes in portfolio:
    # the customer has not paid yet.
    payment_account_id = fields.Many2one(
        domain="['|', '|',"
        " ('account_type', 'in', ('asset_current', 'liability_current')),"
        " ('id', '=', default_account_id),"
        " '&', ('reconcile', '=', True),"
        " ('account_type', '=', 'asset_receivable' if is_portfolio_line else False)]"
    )

    @api.depends("journal_id.is_promissory_note_journal", "payment_type")
    def _compute_is_portfolio_line(self):
        for line in self:
            line.is_portfolio_line = line._creates_portfolio_notes()

    def _creates_portfolio_notes(self):
        self.ensure_one()
        return (
            self.payment_type == "inbound"
            and self.journal_id.is_promissory_note_journal
        )
