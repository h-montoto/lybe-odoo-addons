# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from freezegun import freeze_time
from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools import mute_logger

from ..hooks import post_init_hook
from .common import PromissoryNoteCommon

NOTE_LOGGER = (
    "odoo.addons.account_promissory_note_discount.models.account_promissory_note"
)


@tagged("post_install", "-at_install")
class TestPromissoryNote(PromissoryNoteCommon):
    def _register_payment(self, invoice, **vals):
        wizard_form = Form(
            self.env["account.payment.register"].with_context(
                active_model="account.move", active_ids=invoice.ids
            )
        )
        wizard_form.journal_id = self.note_journal
        for field_name, value in vals.items():
            setattr(wizard_form, field_name, value)
        return wizard_form.save()._create_payments()

    # Reception ---------------------------------------------------------

    def test_reception_from_invoice(self):
        invoice = self._create_invoice_to_pay(10000)
        payment = self._register_payment(invoice, promissory_note_number="P-77")
        note = payment.promissory_note_ids
        self.assertRecordValues(
            note,
            [
                {
                    "name": "P-77",
                    "partner_id": self.partner_a.id,
                    "amount": 10000,
                    "state": "portfolio",
                }
            ],
        )
        # The due date of the invoice is proposed
        self.assertEqual(str(note.date_due), "2026-03-15")
        self.assertBalances(
            payment.move_id,
            {
                self.portfolio: 10000,
                self.company_data["default_account_receivable"]: -10000,
            },
        )
        portfolio_line = note._get_portfolio_line()
        self.assertEqual(str(portfolio_line.date_maturity), "2026-03-15")
        self.assertEqual(invoice.amount_residual, 0)

    def test_several_invoices_ungrouped(self):
        invoices = self._create_invoice_to_pay(100) | self._create_invoice_to_pay(200)
        payments = self._register_payment(invoices, group_payment=False)
        self.assertEqual(len(payments.promissory_note_ids), 2)
        self.assertEqual(
            sorted(payments.promissory_note_ids.mapped("amount")), [100, 200]
        )

    def test_invoices_of_several_customers(self):
        invoices = self._create_invoice_to_pay(100) | self._create_invoice_to_pay(200)
        other = self._create_invoice_to_pay(300).copy({"partner_id": self.partner_b.id})
        other.write({"invoice_date": "2026-01-10", "invoice_date_due": "2026-03-15"})
        other.action_post()
        notes = self._register_payment(invoices | other).promissory_note_ids
        self.assertEqual(notes.partner_id, self.partner_a | self.partner_b)
        self.assertEqual(sorted(notes.mapped("amount")), [100, 200, 300])

    def test_reception_requires_due_date(self):
        with self.assertRaisesRegex(UserError, "due date"):
            self._create_note(due=False)

    def test_reception_requires_company_currency(self):
        note_currency = self.setup_other_currency("CHF")
        payment = self._create_note().payment_id.copy(
            {
                "currency_id": note_currency.id,
                "promissory_note_date_due": "2026-03-15",
            }
        )
        with self.assertRaisesRegex(UserError, "currency"):
            payment.action_post()

    def test_reception_requires_reconcilable_account(self):
        self.note_journal.inbound_payment_method_line_ids.payment_account_id = (
            self.note_journal.default_account_id
        )
        with self.assertRaisesRegex(UserError, "outstanding"):
            self._create_note()

    def test_reception_rejects_the_account_of_the_invoices(self):
        """The debt would leave the account and come back to it."""
        self.note_journal.inbound_payment_method_line_ids.payment_account_id = (
            self.partner_a.property_account_receivable_id
        )
        with self.assertRaisesRegex(UserError, "invoices of the customer"):
            self._create_note()

    def test_portfolio_journal_takes_the_portfolio_account(self):
        journal = self.env["account.journal"].create(
            {"name": "New bank", "code": "NEWB", "type": "bank"}
        )
        lines = journal.inbound_payment_method_line_ids
        outbound = journal.outbound_payment_method_line_ids
        self.assertFalse(lines.payment_account_id)
        self.assertFalse(any(lines.mapped("is_portfolio_line")))
        journal.is_promissory_note_journal = True
        self.assertEqual(lines.payment_account_id, self.portfolio)
        self.assertTrue(all(lines.mapped("is_portfolio_line")))
        self.assertFalse(any(outbound.mapped("is_portfolio_line")))
        self.assertFalse(outbound.payment_account_id)

    def test_portfolio_journal_keeps_its_account(self):
        account = self.portfolio.copy({"name": "Other portfolio"})
        lines = self.note_journal.inbound_payment_method_line_ids
        self.note_journal.is_promissory_note_journal = False
        lines.payment_account_id = account
        self.note_journal.is_promissory_note_journal = True
        self.assertEqual(lines.payment_account_id, account)

    def test_portfolio_journal_created_through_the_form(self):
        """Only the portfolio journals offer the receivable accounts."""
        with Form(self.env["account.journal"]) as form:
            form.name = "Notes"
            form.type = "bank"
            form.is_promissory_note_journal = True
        lines = form.record.inbound_payment_method_line_ids
        self.assertEqual(lines.payment_account_id, self.portfolio)

    def test_ordinary_payment_has_no_note(self):
        payment = self.env["account.payment"].create(
            {
                "payment_type": "inbound",
                "partner_type": "customer",
                "partner_id": self.partner_a.id,
                "amount": 50,
                "journal_id": self.bank.id,
            }
        )
        payment.action_post()
        self.assertFalse(payment.promissory_note_ids)

    def test_payment_back_to_draft_and_repost(self):
        note = self._create_note()
        payment = note.payment_id
        payment.action_draft()
        self.assertEqual(note.state, "draft")
        payment.amount = 9000
        payment.promissory_note_date_due = "2026-04-15"
        payment.action_post()
        self.assertEqual(payment.promissory_note_ids, note)
        self.assertRecordValues(note, [{"state": "portfolio", "amount": 9000}])
        self.assertEqual(str(note.date_due), "2026-04-15")

    def test_payment_cancelled(self):
        note = self._create_note()
        note.payment_id.action_cancel()
        self.assertEqual(note.state, "cancel")

    def test_postpone_due_date_in_portfolio(self):
        note = self._create_note()
        note.payment_id.promissory_note_date_due = "2026-05-01"
        self.assertEqual(str(note.date_due), "2026-05-01")
        self.assertEqual(str(note._get_portfolio_line().date_maturity), "2026-05-01")
        self._discount(note)
        with self.assertRaisesRegex(UserError, "in portfolio"):
            note.payment_id.promissory_note_date_due = "2026-06-01"

    # Collection without discount ---------------------------------------

    def _collect(self, notes):
        self.env["account.promissory.note.collect"].with_context(
            active_ids=notes.ids
        ).create(
            {"date": "2026-03-16", "bank_journal_id": self.bank.id}
        ).action_confirm()

    def test_collect_without_discount(self):
        notes = self._create_note() | self._create_note(500, number="P-2")
        self._collect(notes)
        self.assertEqual(set(notes.mapped("state")), {"collected"})
        self.assertBalances(
            notes[0].collection_move_id, {self.bridge: 10000, self.portfolio: -10000}
        )
        self.assertAccountClosed(self.portfolio)
        self.assertEqual(notes[0].payment_id.state, "paid")

    def test_collect_twice(self):
        note = self._create_note()
        self._collect(note)
        with self.assertRaisesRegex(UserError, "not possible"):
            note._collect("2026-03-17", self.bank)

    def test_collect_from_bank_statement(self):
        """Reconciling the bank movement with the note is enough to collect it."""
        note = self._create_note()
        statement_line = self._bank_statement_line(10000)
        self._reconcile_statement(statement_line, note._get_portfolio_line())
        self.assertEqual(note.state, "collected")
        self.assertFalse(note.collection_move_id)
        statement_line.move_id.line_ids.remove_move_reconcile()
        self.assertEqual(note.state, "portfolio")

    def test_undo_collection(self):
        note = self._create_note()
        self._collect(note)
        move = note.collection_move_id
        note.action_undo()
        self.assertEqual(note.state, "portfolio")
        self.assertEqual(move.state, "cancel")
        self._collect(note)
        self.assertEqual(note.state, "collected")

    def test_undo_nothing(self):
        with self.assertRaisesRegex(UserError, "nothing to undo"):
            self._create_note().action_undo()

    # Unpaid ------------------------------------------------------------

    def test_unpaid_in_portfolio(self):
        note = self._create_note()
        self._return(note)
        self.assertEqual(note.state, "unpaid")
        self.assertBalances(
            note.return_move_id, {self.unpaid: 10000, self.portfolio: -10000}
        )
        self.assertAccountClosed(self.portfolio)

    def test_unpaid_discounted(self):
        note = self._create_note()
        self._discount(note)
        self._return(note, fee=25)
        self.assertBalances(
            note.return_move_id,
            {
                self.unpaid: 10000,
                self.commission: 25,
                self.bridge: -10025,
                self.debt: 10000,
                self.discounted: -10000,
            },
        )
        self.assertEqual(note.state, "unpaid")
        self.assertEqual(note.unpaid_residual, 10000)
        self.assertAccountClosed(self.debt)
        self.assertAccountClosed(self.discounted)

    def test_unpaid_after_settlement(self):
        """A late return: the debt with the bank was already cancelled."""
        note = self._create_note()
        self._discount(note)
        note._settle()
        self._return(note, date="2026-04-02")
        self.assertBalances(
            note.return_move_id, {self.unpaid: 10000, self.bridge: -10000}
        )
        self.assertEqual(note.state, "unpaid")
        self.assertAccountClosed(self.debt)

    def test_unpaid_recovered(self):
        note = self._create_note()
        self._discount(note)
        self._return(note)
        statement_line = self._bank_statement_line(10000, "2026-05-01")
        unpaid_line = note.return_move_id.line_ids.filtered(
            lambda line: line.account_id == self.unpaid
        )
        self._reconcile_statement(statement_line, unpaid_line)
        self.assertEqual(note.state, "unpaid")
        self.assertEqual(note.unpaid_residual, 0)

    def test_unpaid_fee_invoice(self):
        note = self._create_note()
        self._discount(note)
        action = self._return(note, fee=25, invoice_fees=True)
        invoice = note.fee_invoice_id
        self.assertEqual(action["res_id"], invoice.id)
        self.assertRecordValues(
            invoice,
            [
                {
                    "move_type": "out_invoice",
                    "state": "draft",
                    "partner_id": self.partner_a.id,
                    "amount_untaxed": 25,
                }
            ],
        )
        self.assertEqual(invoice.invoice_line_ids.product_id, self.fee_product)

    def test_undo_unpaid(self):
        note = self._create_note()
        self._discount(note)
        self._return(note, fee=25, invoice_fees=True)
        invoice, move = note.fee_invoice_id, note.return_move_id
        note.action_undo()
        self.assertEqual(note.state, "discounted")
        self.assertEqual((move | invoice).mapped("state"), ["cancel", "cancel"])
        note._settle()
        self.assertAccountClosed(self.debt)

    def test_undo_unpaid_with_posted_invoice(self):
        note = self._create_note()
        self._return(note, fee=25, invoice_fees=True, bank_journal_id=self.bank.id)
        note.fee_invoice_id.action_post()
        with self.assertRaisesRegex(UserError, "already invoiced"):
            note.action_undo()

    def test_unpaid_by_another_bank(self):
        note = self._create_note()
        self._discount(note)
        other_bank = self.bank.copy(
            {
                "promissory_note_debt_account_id": self.debt.id,
                "promissory_note_bridge_account_id": self.bridge.id,
            }
        )
        with self.assertRaisesRegex(UserError, "must be returned by"):
            self._return(note, bank_journal_id=other_bank.id)

    def test_unpaid_negative_fee(self):
        with self.assertRaisesRegex(UserError, "negative"):
            self._return(self._create_note(), fee=-5)

    # Scheduled action --------------------------------------------------

    def test_cron_waits_grace_days(self):
        note = self._create_note()
        self._discount(note)
        self.assertEqual(str(note.date_settlement), "2026-03-25")
        with freeze_time("2026-03-24"):
            self.env["account.promissory.note"]._cron_settle_due_notes()
        self.assertEqual(note.state, "discounted")
        with freeze_time("2026-03-25"):
            self.env["account.promissory.note"]._cron_settle_due_notes()
        self.assertEqual(note.state, "collected")
        move = note.settlement_move_id
        self.assertBalances(move, {self.debt: 10000, self.discounted: -10000})
        self.assertEqual(str(move.date), "2026-03-15")
        self.assertAccountClosed(self.debt)
        self.assertAccountClosed(self.discounted)
        with freeze_time("2026-03-26"):
            self.env["account.promissory.note"]._cron_settle_due_notes()
        self.assertEqual(note.settlement_move_id, move)

    def test_cron_configurable_grace_days(self):
        self.company.promissory_note_grace_days = 0
        note = self._create_note()
        self._discount(note)
        with freeze_time("2026-03-15"):
            self.env["account.promissory.note"]._cron_settle_due_notes()
        self.assertEqual(note.state, "collected")

    def test_cron_ignores_other_states(self):
        portfolio = self._create_note()
        unpaid = self._create_note(number="P-2")
        self._discount(unpaid)
        self._return(unpaid)
        with freeze_time("2026-06-01"):
            self.env["account.promissory.note"]._cron_settle_due_notes()
        self.assertEqual(portfolio.state, "portfolio")
        self.assertEqual(unpaid.state, "unpaid")

    def test_cron_error_does_not_stop_others(self):
        failing = self._create_note()
        self._discount(failing)
        opening = self._create_opening("discounted")
        self.company.promissory_note_discounted_account_id = False
        with freeze_time("2026-06-01"), mute_logger(NOTE_LOGGER):
            self.env["account.promissory.note"]._cron_settle_due_notes()
        # The remittance remembers its accounts; the opening note needs the setting
        self.assertEqual(failing.state, "collected")
        self.assertEqual(opening.state, "discounted")
        self.assertIn("Discounted Notes Account", opening.settlement_error)
        self.company.promissory_note_discounted_account_id = self.discounted
        with freeze_time("2026-06-02"):
            self.env["account.promissory.note"]._cron_settle_due_notes()
        self.assertEqual(opening.state, "collected")
        self.assertFalse(opening.settlement_error)

    def test_settlement_in_locked_period(self):
        note = self._create_note()
        self._discount(note)
        self.company.fiscalyear_lock_date = "2026-03-31"
        with freeze_time("2026-04-02"):
            self.env["account.promissory.note"]._cron_settle_due_notes()
        self.assertEqual(note.state, "collected")
        self.assertEqual(str(note.settlement_move_id.date), "2026-04-01")

    def test_settle_by_hand(self):
        note = self._create_note()
        self._discount(note)
        with freeze_time("2026-03-10"), self.assertRaisesRegex(UserError, "not due"):
            note.action_settle()
        with freeze_time("2026-03-16"):
            note.action_settle()
        self.assertEqual(note.state, "collected")
        note.action_undo()
        self.assertEqual(note.state, "discounted")

    def test_negative_grace_days(self):
        with self.assertRaises(ValidationError):
            self.company.promissory_note_grace_days = -1

    # Notes entered by hand ----------------------------------------------

    def _create_opening(self, state, **vals):
        return self.env["account.promissory.note"].create(
            {
                "name": "OLD-1",
                "partner_id": self.partner_a.id,
                "amount": 700,
                "date_due": "2026-03-15",
                "opening_state": state,
                "bank_journal_id": self.bank.id,
                **vals,
            }
        )

    def test_opening_discounted(self):
        note = self._create_opening("discounted")
        self.assertEqual(note.state, "discounted")
        self.assertFalse(note.move_line_ids)
        with freeze_time("2026-03-25"):
            self.env["account.promissory.note"]._cron_settle_due_notes()
        self.assertBalances(
            note.settlement_move_id, {self.debt: 700, self.discounted: -700}
        )

    def test_opening_portfolio(self):
        note = self._create_opening("portfolio")
        self.assertEqual(note.state, "portfolio")
        discount = self._discount(note, interest=0, commission=0)
        self.assertBalances(
            discount.move_id,
            {
                self.bridge: 700,
                self.debt: -700,
                self.discounted: 700,
                self.portfolio: -700,
            },
        )

    def test_opening_discounted_requires_bank(self):
        with self.assertRaisesRegex(ValidationError, "bank"):
            self._create_opening("discounted", bank_journal_id=False)

    def test_protect_note_with_entries(self):
        note = self._create_opening("portfolio")
        note.amount = 800
        self._discount(note, interest=0, commission=0)
        with self.assertRaisesRegex(UserError, "already has entries"):
            note.amount = 900
        note.write({"amount": 800, "partner_id": self.partner_a.id})
        with self.assertRaisesRegex(UserError, "already has entries"):
            note.unlink()
        self._create_opening("portfolio").unlink()

    def test_note_of_payment_cannot_be_deleted(self):
        with self.assertRaisesRegex(UserError, "comes from a payment"):
            self._create_note().unlink()

    # Protection and access ---------------------------------------------

    def test_entries_cannot_be_reset_to_draft(self):
        note = self._create_note()
        discount = self._discount(note)
        note._settle()
        for move in (
            note.payment_id.move_id,
            discount.move_id,
            note.settlement_move_id,
        ):
            with self.assertRaisesRegex(UserError, "belongs to the promissory note"):
                move.button_draft()
            with self.assertRaisesRegex(UserError, "belongs to the promissory note"):
                move._reverse_moves(cancel=True)
        with self.assertRaisesRegex(UserError, "belongs to the promissory note"):
            note.payment_id.action_draft()

    def test_missing_configuration(self):
        note = self._create_note()
        self.bank.promissory_note_bridge_account_id = False
        with self.assertRaisesRegex(UserError, "Bridge Account"):
            note._collect("2026-03-16", self.bank)
        self.company.promissory_note_unpaid_account_id = False
        with self.assertRaisesRegex(UserError, "Unpaid Notes Account"):
            self._return(note)

    def test_invoicing_user_full_flow(self):
        user = new_test_user(
            self.env,
            login="note_billing",
            groups="account.group_account_invoice",
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)],
        )
        note = self._create_note().with_user(user)
        discount = (
            self.env["account.promissory.note.discount"]
            .with_user(user)
            .browse(self._discount(note.sudo().copy({"name": "X"}), 1, 1).ids)
        )
        discount.action_undo()
        discount.action_discount()
        with freeze_time("2026-03-16"):
            discount.note_ids.action_settle()
        self.env["account.promissory.note.return"].with_user(user).with_context(
            active_ids=note.ids
        ).create({"date": "2026-03-18"}).action_confirm()
        self.assertEqual(note.state, "unpaid")

    def test_default_spanish_accounts(self):
        """The accounts of the Spanish chart are proposed, keeping those set."""
        self.company.promissory_note_portfolio_account_id = False
        self.company.promissory_note_journal_id = False
        for name in ("4310", "4311"):
            self.env["account.chart.template"]._load_data(
                {
                    "account.account": {
                        f"account_common_{name}": {
                            "name": name,
                            "code": f"{name}00",
                            "account_type": "asset_receivable",
                            "reconcile": True,
                        }
                    }
                }
            )
        post_init_hook(self.env(su=True))
        self.assertEqual(
            self.company.promissory_note_portfolio_account_id.code, "431000"
        )
        self.assertEqual(
            self.company.promissory_note_discounted_account_id, self.discounted
        )
        self.assertEqual(self.company.promissory_note_journal_id.type, "general")

    def test_multi_company_isolation(self):
        note = self._create_note()
        other = self.setup_other_company()["company"]
        user = new_test_user(
            self.env,
            login="note_other_company",
            groups="account.group_account_invoice",
            company_id=other.id,
            company_ids=[Command.set(other.ids)],
        )
        self.assertFalse(self.env["account.promissory.note"].with_user(user).search([]))
        with self.assertRaises(AccessError):
            note.with_user(user).read(["amount"])

    def test_views(self):
        """The forms open and save through the interface."""
        note = self._create_note()
        self.assertEqual(Form(note).state, "portfolio")
        with Form(self.env["account.promissory.note"]) as form:
            form.name = "OLD-9"
            form.partner_id = self.partner_a
            form.amount = 10
            form.date_due = "2026-04-01"
        self.assertEqual(form.record.state, "portfolio")
        action = note.action_open_moves()
        self.assertEqual(
            self.env["account.move"].search(action["domain"]), note.payment_id.move_id
        )

    def test_due_date_filter_offers_the_future(self):
        """By default Odoo only offers the current period and the previous ones."""
        view = self.env["account.promissory.note"].get_view(view_type="search")
        date_filter = etree.fromstring(view["arch"]).find(
            ".//filter[@name='filter_date_due']"
        )
        self.assertGreaterEqual(int(date_filter.get("end_month", 0)), 6)
        self.assertGreaterEqual(int(date_filter.get("end_year", 0)), 1)

    # Types of note -----------------------------------------------------

    def test_type_of_the_notes(self):
        note = self._create_note()
        self.assertEqual(note.note_type, "promissory_note")
        self.assertEqual(note.payment_id.promissory_note_type, "promissory_note")
        self.assertEqual(self._discount(note).note_type, "promissory_note")

    def test_type_protected_with_entries(self):
        note = self._create_note()
        self._discount(note)
        with self.assertRaisesRegex(UserError, "already has entries"):
            note.note_type = False
