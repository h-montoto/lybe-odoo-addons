# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import api, fields, models
from odoo.exceptions import UserError


class AccountPromissoryNoteCollect(models.TransientModel):
    _name = "account.promissory.note.collect"
    _description = "Collect Promissory Notes"

    note_ids = fields.Many2many(
        "account.promissory.note", string="Promissory Notes", required=True
    )
    company_id = fields.Many2one("res.company", compute="_compute_company_id")
    date = fields.Date(required=True, default=fields.Date.context_today)
    bank_journal_id = fields.Many2one(
        "account.journal",
        string="Bank",
        required=True,
        domain="[('type', '=', 'bank'), ('is_promissory_note_journal', '=', False), "
        "('company_id', 'parent_of', company_id)]",
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        notes = self.env["account.promissory.note"].browse(
            self.env.context.get("active_ids", [])
        )
        if len(notes.company_id) > 1:
            raise UserError(self.env._("Select notes of a single company."))
        values["note_ids"] = [fields.Command.set(notes.ids)]
        if len(notes.bank_journal_id) == 1:
            values["bank_journal_id"] = notes.bank_journal_id.id
        return values

    @api.depends("note_ids")
    def _compute_company_id(self):
        for wizard in self:
            wizard.company_id = wizard.note_ids.company_id[:1]

    def action_confirm(self):
        self.ensure_one()
        self.note_ids._collect(self.date, self.bank_journal_id)
