# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import api, fields, models


class AccountPaymentRegister(models.TransientModel):
    _inherit = "account.payment.register"

    is_promissory_note = fields.Boolean(compute="_compute_is_promissory_note")
    promissory_note_type = fields.Selection(
        selection=lambda self: self.env["account.promissory.note"]._get_note_types(),
        compute="_compute_is_promissory_note",
    )
    promissory_note_number = fields.Char()
    promissory_note_date_due = fields.Date(
        string="Promissory Note Due Date",
        compute="_compute_promissory_note_date_due",
        store=True,
        readonly=False,
    )

    @api.depends("journal_id.is_promissory_note_journal", "line_ids", "payment_type")
    def _compute_is_promissory_note(self):
        for wizard in self:
            note_type = wizard._get_promissory_note_type()
            wizard.promissory_note_type = note_type
            wizard.is_promissory_note = bool(note_type)

    def _get_promissory_note_type(self):
        """Type of the notes created by the wizard, or False if it creates none."""
        self.ensure_one()
        if (
            self.journal_id.is_promissory_note_journal
            and self._is_customer_collection()
        ):
            return "promissory_note"
        return False

    def _is_customer_collection(self):
        """The wizard has no partner type of its own when it pays the invoices of
        several customers: look at each group of invoices.
        """
        self.ensure_one()
        values = [batch["payment_values"] for batch in self.batches or []]
        return bool(values) and all(
            group["payment_type"] == "inbound" and group["partner_type"] == "customer"
            for group in values
        )

    @api.depends("is_promissory_note", "line_ids")
    def _compute_promissory_note_date_due(self):
        """Propose the last due date of the invoices being paid."""
        for wizard in self:
            if not wizard.is_promissory_note:
                wizard.promissory_note_date_due = False
            elif not wizard.promissory_note_date_due:
                wizard.promissory_note_date_due = max(
                    filter(None, wizard.line_ids.mapped("date_maturity")),
                    default=False,
                )

    def _get_promissory_note_vals(self):
        self.ensure_one()
        if not self.is_promissory_note:
            return {}
        return {
            "promissory_note_number": self.promissory_note_number,
            "promissory_note_date_due": self.promissory_note_date_due,
        }

    def _create_payment_vals_from_wizard(self, batch_result):
        return {
            **super()._create_payment_vals_from_wizard(batch_result),
            **self._get_promissory_note_vals(),
        }

    def _create_payment_vals_from_batch(self, batch_result):
        return {
            **super()._create_payment_vals_from_batch(batch_result),
            **self._get_promissory_note_vals(),
        }
