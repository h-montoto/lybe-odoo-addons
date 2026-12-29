# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import api, fields, models
from odoo.exceptions import UserError


class AccountPayment(models.Model):
    _inherit = "account.payment"

    is_promissory_note = fields.Boolean(compute="_compute_is_promissory_note")
    promissory_note_type = fields.Selection(
        selection=lambda self: self.env["account.promissory.note"]._get_note_types(),
        compute="_compute_is_promissory_note",
    )
    promissory_note_number = fields.Char(copy=False)
    promissory_note_date_due = fields.Date(
        string="Promissory Note Due Date", copy=False
    )
    promissory_note_ids = fields.One2many("account.promissory.note", "payment_id")

    @api.depends(
        "journal_id.is_promissory_note_journal", "payment_type", "partner_type"
    )
    def _compute_is_promissory_note(self):
        for payment in self:
            note_type = payment._get_promissory_note_type()
            payment.promissory_note_type = note_type
            payment.is_promissory_note = bool(note_type)

    def _get_promissory_note_type(self):
        """Type of the note created by the payment, or False if it creates none."""
        self.ensure_one()
        if (
            self.journal_id.is_promissory_note_journal
            and self.payment_type == "inbound"
            and self.partner_type == "customer"
        ):
            return "promissory_note"
        return False

    def _prepare_promissory_note_vals(self):
        self.ensure_one()
        return {
            "payment_id": self.id,
            "company_id": self.company_id.id,
            "note_type": self.promissory_note_type,
        }

    def _check_promissory_note(self):
        for payment in self:
            if not payment.promissory_note_date_due:
                raise UserError(self.env._("Set the due date of the promissory note."))
            if not payment.partner_id:
                raise UserError(self.env._("Set the customer of the promissory note."))
            if payment.currency_id != payment.company_id.currency_id:
                raise UserError(
                    self.env._(
                        "Promissory notes must be in the currency of the company."
                    )
                )
            if not payment.outstanding_account_id.reconcile:
                raise UserError(
                    self.env._(
                        "The payment method of the journal %s needs an outstanding "
                        "receipts account that allows reconciliation: it is the "
                        "account of the notes in portfolio.",
                        payment.journal_id.display_name,
                    )
                )
            if payment.outstanding_account_id == payment.destination_account_id:
                raise UserError(
                    self.env._(
                        "The account %(account)s is the one of the invoices of the "
                        "customer. Set another outstanding receipts account in the "
                        "payment method of the journal %(journal)s: otherwise the "
                        "note would not be told apart from the unpaid invoices.",
                        account=payment.outstanding_account_id.display_name,
                        journal=payment.journal_id.display_name,
                    )
                )

    def action_post(self):
        notes = self.filtered("is_promissory_note")
        notes._check_promissory_note()
        result = super().action_post()
        vals_list = []
        for payment in notes:
            vals = payment._prepare_promissory_note_vals()
            if payment.promissory_note_ids:
                # The payment may have changed while it was back in draft
                payment.promissory_note_ids.write(vals)
            else:
                vals_list.append(vals)
        self.env["account.promissory.note"].create(vals_list)
        return result

    def write(self, vals):
        if "promissory_note_date_due" in vals:
            new_date = fields.Date.to_date(vals["promissory_note_date_due"])
            for payment in self.filtered("promissory_note_ids"):
                if payment.promissory_note_date_due == new_date:
                    continue
                if not new_date:
                    raise UserError(
                        self.env._("Set the due date of the promissory note.")
                    )
                note = payment.promissory_note_ids
                if note.state not in ("draft", "portfolio", "cancel"):
                    raise UserError(
                        self.env._(
                            "The due date of the note %s can only be changed while "
                            "it is in portfolio.",
                            note.display_name,
                        )
                    )
                payment._seek_for_lines()[0].date_maturity = new_date
        return super().write(vals)

    def _get_trigger_fields_to_synchronize(self):
        return (
            *super()._get_trigger_fields_to_synchronize(),
            "promissory_note_date_due",
        )

    def _prepare_move_liquidity_lines(self, default_values):
        vals_list = super()._prepare_move_liquidity_lines(default_values)
        if self.is_promissory_note and self.promissory_note_date_due:
            for vals in vals_list:
                vals["date_maturity"] = self.promissory_note_date_due
        return vals_list

    def action_open_promissory_note(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.promissory.note",
            "res_id": self.promissory_note_ids.id,
            "view_mode": "form",
        }
