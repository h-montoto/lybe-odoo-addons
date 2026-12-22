# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    promissory_note_journal_id = fields.Many2one(
        related="company_id.promissory_note_journal_id", readonly=False
    )
    promissory_note_portfolio_account_id = fields.Many2one(
        related="company_id.promissory_note_portfolio_account_id", readonly=False
    )
    promissory_note_discounted_account_id = fields.Many2one(
        related="company_id.promissory_note_discounted_account_id", readonly=False
    )
    promissory_note_unpaid_account_id = fields.Many2one(
        related="company_id.promissory_note_unpaid_account_id", readonly=False
    )
    promissory_note_interest_account_id = fields.Many2one(
        related="company_id.promissory_note_interest_account_id", readonly=False
    )
    promissory_note_commission_account_id = fields.Many2one(
        related="company_id.promissory_note_commission_account_id", readonly=False
    )
    promissory_note_grace_days = fields.Integer(
        related="company_id.promissory_note_grace_days", readonly=False
    )
    promissory_note_fee_product_id = fields.Many2one(
        related="company_id.promissory_note_fee_product_id", readonly=False
    )
