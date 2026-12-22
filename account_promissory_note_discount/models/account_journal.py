# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import fields, models
from odoo.exceptions import UserError


class AccountJournal(models.Model):
    _inherit = "account.journal"

    is_promissory_note_journal = fields.Boolean(
        string="Promissory Notes Portfolio",
        help="The customer payments registered in this journal are promissory notes "
        "kept in portfolio until they are discounted or collected.",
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
