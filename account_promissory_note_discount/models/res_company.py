# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class ResCompany(models.Model):
    _inherit = "res.company"

    promissory_note_journal_id = fields.Many2one(
        "account.journal",
        string="Promissory Notes Journal",
        domain="[('type', '=', 'general')]",
        help="Journal of the discount, collection, maturity and unpaid entries.",
    )
    promissory_note_portfolio_account_id = fields.Many2one(
        "account.account",
        string="Notes in Portfolio Account",
        help="Used only for the notes entered by hand. The notes received with a "
        "payment use the outstanding account of that payment.",
    )
    promissory_note_discounted_account_id = fields.Many2one(
        "account.account", string="Discounted Notes Account"
    )
    promissory_note_unpaid_account_id = fields.Many2one(
        "account.account", string="Unpaid Notes Account"
    )
    promissory_note_interest_account_id = fields.Many2one(
        "account.account", string="Discount Interest Account"
    )
    promissory_note_commission_account_id = fields.Many2one(
        "account.account",
        string="Bank Commission Account",
        help="Used for the discount commissions and for the return fees.",
    )
    promissory_note_grace_days = fields.Integer(
        default=10,
        help="Days to wait after the due date before a discounted note is "
        "considered collected.",
    )
    promissory_note_fee_product_id = fields.Many2one(
        "product.product",
        string="Return Fee Product",
        help="Product used to invoice the return fees to the customer. It defines "
        "the income account and the taxes.",
    )

    @api.constrains("promissory_note_grace_days")
    def _check_promissory_note_grace_days(self):
        if any(company.promissory_note_grace_days < 0 for company in self):
            raise ValidationError(self.env._("The grace days cannot be negative."))

    def _get_promissory_note_grace_days(self, note_type):
        """Grace days of a type of note, for modules that add their own types."""
        self.ensure_one()
        return self.promissory_note_grace_days

    def _get_promissory_note_type_account(self, field_name, note_type):
        """Account of a type of note, for modules that add their own types."""
        return self._get_promissory_note_setting(field_name)

    def _get_promissory_note_setting(self, field_name):
        """Return a setting of the company, or explain which one is missing."""
        self.ensure_one()
        value = self[field_name]
        if not value:
            raise UserError(
                self.env._(
                    "Set the field '%(field)s' of the company %(company)s in the "
                    "accounting settings.",
                    field=self._fields[field_name]._description_string(self.env),
                    company=self.display_name,
                )
            )
        return value
