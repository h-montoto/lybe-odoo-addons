# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .common import PromissoryNoteCommon


@tagged("post_install", "-at_install")
class TestPromissoryNoteDiscount(PromissoryNoteCommon):
    def test_discount_entry(self):
        invoice = self._create_invoice_to_pay(10000)
        note = self._create_note()
        (
            invoice.line_ids.filtered(
                lambda line: line.account_type == "asset_receivable"
            )
            | note.payment_id.move_id.line_ids.filtered(lambda line: line.balance < 0)
        ).reconcile()
        discount = self._discount(note)
        self.assertBalances(
            discount.move_id,
            {
                self.bridge: 9820,
                self.interest: 150,
                self.commission: 30,
                self.debt: -10000,
                self.discounted: 10000,
                self.portfolio: -10000,
            },
        )
        self.assertEqual(discount.net_amount, 9820)
        self.assertEqual(note.state, "discounted")
        self.assertEqual(note.bank_journal_id, self.bank)
        self.assertAccountClosed(self.portfolio)
        self.assertEqual(note.payment_id.state, "paid")

    def test_bank_account_moves_only_once(self):
        """With statements in Odoo the bank gets the net amount a single time."""
        discount = self._discount(self._create_note())
        bridge_line = discount.move_id.line_ids.filtered(
            lambda line: line.account_id == self.bridge
        )
        self._reconcile_statement(
            self._bank_statement_line(9820, "2026-01-20"), bridge_line
        )
        self.assertAccountClosed(self.bridge)
        bank_lines = self.env["account.move.line"].search(
            [
                ("account_id", "=", self.bank.default_account_id.id),
                ("parent_state", "=", "posted"),
            ]
        )
        self.assertEqual(sum(bank_lines.mapped("balance")), 9820)

    def test_distribute_total_charges(self):
        notes = (
            self._create_note(1000, "2026-02-19", "P-1")
            | self._create_note(1000, "2026-03-21", "P-2")
            | self._create_note(1000, "2026-04-20", "P-3")
        )
        discount = self._discount(notes, interest=60, commission=10)
        # 30, 60 and 90 days
        self.assertEqual(
            discount.note_ids.sorted("name").mapped("interest_amount"), [10, 20, 30]
        )
        commissions = discount.note_ids.mapped("commission_amount")
        self.assertEqual(round(sum(commissions), 2), 10)
        self.assertEqual(sorted(commissions), [3.33, 3.33, 3.34])

    def test_charges_by_note(self):
        notes = self._create_note() | self._create_note(500, number="P-2")
        notes[0].write({"interest_amount": 100, "commission_amount": 5})
        notes[1].write({"interest_amount": 7})
        discount = self._discount(notes, 0, 0, charge_mode="note")
        self.assertRecordValues(
            discount,
            [
                {
                    "amount_total": 10500,
                    "interest_amount": 107,
                    "commission_amount": 5,
                    "net_amount": 10388,
                }
            ],
        )
        self.assertEqual(notes.mapped("interest_amount"), [100, 7])

    def test_settle_one_note_of_remittance(self):
        """Each note is matched with its own items, not with those of others."""
        paid = self._create_note(1000, number="P-1")
        unpaid = self._create_note(1000, number="P-2")
        self._discount(paid | unpaid)
        self._return(unpaid)
        self.assertEqual(paid.state, "discounted")
        open_lines = paid.move_line_ids.filtered(
            lambda line: line.account_id in (self.debt | self.discounted)
        )
        self.assertFalse(any(open_lines.mapped("reconciled")))
        paid._settle()
        self.assertAccountClosed(self.debt)

    def test_undo_discount(self):
        note = self._create_note()
        discount = self._discount(note)
        move = discount.move_id
        discount.action_undo()
        self.assertEqual(move.state, "cancel")
        self.assertEqual(discount.state, "draft")
        self.assertRecordValues(
            note, [{"state": "portfolio", "discount_id": False, "interest_amount": 0}]
        )
        discount.action_discount()
        self.assertEqual(note.state, "discounted")

    def test_undo_discount_with_settled_note(self):
        note = self._create_note()
        discount = self._discount(note)
        note._settle()
        with self.assertRaisesRegex(UserError, "not possible"):
            discount.action_undo()

    def test_discount_same_note_twice(self):
        note = self._create_note()
        self._discount(note)
        with self.assertRaisesRegex(UserError, "not possible"):
            self._discount(note)

    def test_invalid_discounts(self):
        note = self._create_note()
        with self.assertRaisesRegex(UserError, "already due"):
            self._discount(note, date="2026-03-15")
        with self.assertRaisesRegex(UserError, "cannot exceed"):
            self._discount(note, interest=10000)
        with self.assertRaisesRegex(UserError, "at least one"):
            self._discount(note.browse())
        with self.assertRaisesRegex(UserError, "Set the bank"):
            self._discount(note, bank_journal_id=False)

    def test_posted_remittance_is_protected(self):
        discount = self._discount(self._create_note())
        discount.name = "Bank reference"
        with self.assertRaisesRegex(UserError, "Undo the discount"):
            discount.interest_amount = 1
        with self.assertRaisesRegex(UserError, "Undo the discount"):
            discount.unlink()

    def test_create_from_notes(self):
        notes = self._create_note() | self._create_note(500, number="P-2")
        action = notes.action_create_discount()
        discount = self.env[action["res_model"]].browse(action["res_id"])
        self.assertEqual(discount.note_ids, notes)
        with Form(discount) as form:
            form.bank_journal_id = self.bank
            form.date = "2026-01-20"
            form.interest_amount = 40
            self.assertEqual(form.net_amount, 10460)
        discount.action_discount()
        self.assertEqual(discount.state, "posted")

    def test_copy_has_no_notes(self):
        discount = self._discount(self._create_note())
        copy = discount.copy()
        self.assertFalse(copy.note_ids)
        self.assertEqual(copy.state, "draft")

    def test_account_change_after_discount(self):
        """The maturity cancels the account used in the discount."""
        note = self._create_note()
        self._discount(note)
        self.bank.promissory_note_debt_account_id = self.debt.copy({"code": "X5209"})
        note._settle()
        self.assertAccountClosed(self.debt)

    def test_draft_remittance_can_change(self):
        note = self._create_note()
        discount = self.env["account.promissory.note.discount"].create(
            {"note_ids": [Command.set(note.ids)]}
        )
        discount.write({"note_ids": [Command.clear()], "interest_amount": 3})
        discount.unlink()
        self.assertEqual(note.state, "portfolio")
