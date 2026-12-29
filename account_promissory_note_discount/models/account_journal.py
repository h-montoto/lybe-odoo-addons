# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import api, fields, models
from odoo.exceptions import UserError


class AccountJournal(models.Model):
    _inherit = "account.journal"

    is_promissory_note_journal = fields.Boolean(
        string="Promissory Notes Portfolio",
        help="The customer payments registered in this journal are promissory notes "
        "kept in portfolio until they are discounted or collected. If its payment "
        "methods have no outstanding receipts account, they take the portfolio "
        "account of the company.",
    )
    promissory_note_debt_account_id = fields.Many2one(
        "account.account",
        string="Discounted Notes Debt Account",
        check_company=True,
        help="Debt with this bank for the notes it has discounted.",
    )
    promissory_note_bridge_account_id = fields.Many2one(
        "account.account",
        string="Promissory Notes Bridge Account",
        check_company=True,
        help="Account of the amounts the bank pays or charges, until they are "
        "reconciled with the bank statement. Set the account of the bank itself "
        "only if its statements are not recorded in Odoo: otherwise every amount "
        "would be counted twice.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        journals = super().create(vals_list)
        journals._fill_portfolio_accounts()
        return journals

    def write(self, vals):
        result = super().write(vals)
        if self._get_portfolio_fields() & set(vals):
            self._fill_portfolio_accounts()
        return result

    @api.model
    def _get_portfolio_fields(self):
        """Fields that decide which payment methods create notes."""
        return {"is_promissory_note_journal", "inbound_payment_method_line_ids"}

    def _fill_portfolio_accounts(self):
        """Without an outstanding account the payment has no entry, so there would be
        no note in portfolio. An account already set is kept.
        """
        for journal in self:
            portfolio = journal.company_id.promissory_note_portfolio_account_id
            lines = journal.inbound_payment_method_line_ids.filtered(
                lambda line: line._creates_portfolio_notes()
                and not line.payment_account_id
            )
            if portfolio and lines:
                lines.payment_account_id = portfolio

    def _get_promissory_note_account(self, field_name):
        """Return an account of the bank, or explain which one is missing."""
        self.ensure_one()
        account = self[field_name]
        if not account:
            raise UserError(
                self.env._(
                    "Set the field '%(field)s' in the journal %(journal)s.",
                    field=self._fields[field_name]._description_string(self.env),
                    journal=self.display_name,
                )
            )
        return account
