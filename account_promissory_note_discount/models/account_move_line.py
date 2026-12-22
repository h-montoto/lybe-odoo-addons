# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import fields, models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    promissory_note_id = fields.Many2one(
        "account.promissory.note",
        string="Promissory Note",
        index="btree_not_null",
        copy=False,
        readonly=True,
        ondelete="set null",
    )
