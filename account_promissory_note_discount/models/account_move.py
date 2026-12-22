# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import Command, models
from odoo.exceptions import UserError
from odoo.fields import Domain


class AccountMove(models.Model):
    _inherit = "account.move"

    def _create_promissory_note_move(self, company, date, ref, line_vals_list):
        """Create and post an entry of the promissory notes journal."""
        journal = company._get_promissory_note_setting("promissory_note_journal_id")
        move = self.with_company(company).create(
            {
                "move_type": "entry",
                "journal_id": journal.id,
                "date": date,
                "ref": ref,
                "line_ids": [Command.create(vals) for vals in line_vals_list],
            }
        )
        move._post(soft=False)
        return move

    def _cancel_promissory_note_moves(self):
        """Cancel entries created by this module, keeping their trace."""
        moves = self.filtered(lambda move: move.state != "cancel")
        moves.with_context(allow_promissory_note_draft=True).button_cancel()

    def button_draft(self):
        if not self.env.context.get("allow_promissory_note_draft"):
            self._check_promissory_note_undo()
        return super().button_draft()

    def _reverse_moves(self, default_values_list=None, cancel=False):
        self._check_promissory_note_undo()
        return super()._reverse_moves(default_values_list, cancel)

    def _check_promissory_note_undo(self):
        """Undoing an entry behind the back of its note would leave the later
        entries of the note without support.
        """
        own_moves = Domain.OR(
            Domain(field_name, "in", self.ids)
            for field_name in (
                "discount_id.move_id",
                "collection_move_id",
                "settlement_move_id",
                "return_move_id",
            )
        )
        started = Domain("payment_id.move_id", "in", self.ids) & Domain.OR(
            Domain(field_name, "!=", False)
            for field_name in ("discount_id", "collection_move_id", "return_move_id")
        )
        notes = self.env["account.promissory.note"].sudo()
        note = notes.search(own_moves | started, limit=1)
        if note:
            raise UserError(
                self.env._(
                    "This entry belongs to the promissory note %(note)s. Undo the "
                    "operation from the note or from its discount remittance.",
                    note=note.display_name,
                )
            )
