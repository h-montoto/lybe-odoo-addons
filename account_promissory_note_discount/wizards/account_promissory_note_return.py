# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import Command, api, fields, models
from odoo.exceptions import UserError


class AccountPromissoryNoteReturn(models.TransientModel):
    _name = "account.promissory.note.return"
    _description = "Return Unpaid Promissory Note"

    note_id = fields.Many2one(
        "account.promissory.note", string="Promissory Note", required=True
    )
    note_state = fields.Selection(related="note_id.state")
    company_id = fields.Many2one(related="note_id.company_id")
    currency_id = fields.Many2one(related="company_id.currency_id")
    partner_id = fields.Many2one(related="note_id.partner_id")
    amount = fields.Monetary(related="note_id.amount")
    date = fields.Date(required=True, default=fields.Date.context_today)
    bank_journal_id = fields.Many2one(
        "account.journal",
        string="Bank",
        domain="[('type', '=', 'bank'), ('is_promissory_note_journal', '=', False), "
        "('company_id', 'parent_of', company_id)]",
    )
    fee_amount = fields.Monetary(string="Return Fees")
    invoice_fees = fields.Boolean(
        string="Invoice the Fees to the Customer",
        help="Create a draft invoice for the return fees.",
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        note = self.env["account.promissory.note"].browse(
            self.env.context.get("active_ids", [])
        )[:1]
        if note:
            values["note_id"] = note.id
            values["bank_journal_id"] = note.bank_journal_id.id
        return values

    def action_confirm(self):
        self.ensure_one()
        if self.fee_amount < 0:
            raise UserError(self.env._("The return fees cannot be negative."))
        note = self.note_id
        if (
            note.discount_id or note.collection_move_id
        ) and self.bank_journal_id != note.bank_journal_id:
            raise UserError(
                self.env._(
                    "The note %(note)s must be returned by the bank %(bank)s.",
                    note=note.display_name,
                    bank=note.bank_journal_id.display_name,
                )
            )
        note._return_unpaid(self.date, self.bank_journal_id, self.fee_amount)
        if not self.invoice_fees or not self.fee_amount:
            return True
        note.fee_invoice_id = self._create_fee_invoice()
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "res_id": note.fee_invoice_id.id,
            "view_mode": "form",
        }

    def _create_fee_invoice(self):
        self.ensure_one()
        product = self.company_id._get_promissory_note_setting(
            "promissory_note_fee_product_id"
        )
        label = self.env._("Return fees of the promissory note %s", self.note_id.name)
        return (
            self.env["account.move"]
            .with_company(self.company_id)
            .create(
                {
                    "move_type": "out_invoice",
                    "partner_id": self.partner_id.id,
                    "invoice_date": self.date,
                    "invoice_origin": self.note_id.name,
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "product_id": product.id,
                                "name": label,
                                "quantity": 1,
                                "price_unit": self.fee_amount,
                            }
                        )
                    ],
                }
            )
        )
