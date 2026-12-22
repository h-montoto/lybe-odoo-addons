# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import Command, fields

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


class PromissoryNoteCommon(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company

        def account(code, name, account_type, reconcile=False):
            return cls.env["account.account"].create(
                {
                    "code": code,
                    "name": name,
                    "account_type": account_type,
                    "reconcile": reconcile,
                }
            )

        cls.portfolio = account("X4310", "Portfolio", "asset_receivable", True)
        cls.discounted = account("X4311", "Discounted", "asset_receivable", True)
        cls.unpaid = account("X4315", "Unpaid", "asset_receivable", True)
        cls.debt = account("X5208", "Debt", "liability_current", True)
        cls.bridge = account("X5720", "Bridge", "asset_current", True)
        cls.interest = account("X6653", "Interest", "expense")
        cls.commission = account("X6260", "Commission", "expense")
        cls.fee_product = cls.env["product.product"].create(
            {"name": "Return fee", "type": "service", "taxes_id": False}
        )
        cls.company.write(
            {
                "promissory_note_journal_id": cls.company_data[
                    "default_journal_misc"
                ].id,
                "promissory_note_portfolio_account_id": cls.portfolio.id,
                "promissory_note_discounted_account_id": cls.discounted.id,
                "promissory_note_unpaid_account_id": cls.unpaid.id,
                "promissory_note_interest_account_id": cls.interest.id,
                "promissory_note_commission_account_id": cls.commission.id,
                "promissory_note_fee_product_id": cls.fee_product.id,
                "promissory_note_grace_days": 10,
            }
        )
        cls.bank = cls.company_data["default_journal_bank"]
        cls.bank.write(
            {
                "promissory_note_debt_account_id": cls.debt.id,
                "promissory_note_bridge_account_id": cls.bridge.id,
            }
        )
        cls.note_journal = cls.env["account.journal"].create(
            {
                "name": "Notes in portfolio",
                "code": "PAG",
                "type": "bank",
                "is_promissory_note_journal": True,
            }
        )
        cls.note_journal.inbound_payment_method_line_ids.payment_account_id = (
            cls.portfolio
        )

    @classmethod
    def _create_invoice_to_pay(cls, amount, date="2026-01-10"):
        invoice = cls.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": cls.partner_a.id,
                "invoice_date": date,
                "invoice_date_due": "2026-03-15",
                "invoice_payment_term_id": False,
                "invoice_line_ids": [
                    Command.create(
                        {"name": "Bags", "price_unit": amount, "tax_ids": False}
                    )
                ],
            }
        )
        invoice.action_post()
        return invoice

    @classmethod
    def _create_note(cls, amount=10000, due="2026-03-15", number="P-1"):
        payment = cls.env["account.payment"].create(
            {
                "payment_type": "inbound",
                "partner_type": "customer",
                "partner_id": cls.partner_a.id,
                "amount": amount,
                "date": "2026-01-10",
                "journal_id": cls.note_journal.id,
                "promissory_note_number": number,
                "promissory_note_date_due": due,
            }
        )
        payment.action_post()
        return payment.promissory_note_ids

    @classmethod
    def _discount(cls, notes, interest=150, commission=30, date="2026-01-20", **vals):
        discount = cls.env["account.promissory.note.discount"].create(
            {
                "bank_journal_id": cls.bank.id,
                "date": date,
                "note_ids": [Command.set(notes.ids)],
                "interest_amount": interest,
                "commission_amount": commission,
                **vals,
            }
        )
        discount.action_discount()
        return discount

    def _return(self, note, date="2026-03-18", fee=0.0, **vals):
        wizard = (
            self.env["account.promissory.note.return"]
            .with_context(active_ids=note.ids)
            .create({"date": date, "fee_amount": fee, **vals})
        )
        return wizard.action_confirm()

    def assertBalances(self, move, expected):
        """Compare the balance by account of a posted entry."""
        self.assertEqual(move.state, "posted")
        balances = {}
        for line in move.line_ids:
            balances[line.account_id] = balances.get(line.account_id, 0) + line.balance
        self.assertEqual(
            {account.code: round(total, 2) for account, total in balances.items()},
            {account.code: total for account, total in expected.items()},
        )

    def assertAccountClosed(self, account):
        """No balance and nothing left to reconcile in the account."""
        lines = self.env["account.move.line"].search(
            [("account_id", "=", account.id), ("parent_state", "=", "posted")]
        )
        self.assertTrue(lines)
        self.assertEqual(round(sum(lines.mapped("balance")), 2), 0)
        self.assertTrue(all(lines.mapped("reconciled")))

    def _bank_statement_line(self, amount, date="2026-03-16"):
        return self.env["account.bank.statement.line"].create(
            {
                "journal_id": self.bank.id,
                "date": fields.Date.to_date(date),
                "payment_ref": "Bank movement",
                "amount": amount,
            }
        )

    def _reconcile_statement(self, statement_line, lines):
        """Match a bank movement with open journal items, as the bank widget does."""
        suspense = statement_line._seek_for_lines()[1]
        statement_line.move_id.with_context(
            skip_account_move_synchronization=True, force_delete=True
        ).button_draft()
        suspense.with_context(skip_account_move_synchronization=True).write(
            {"account_id": lines.account_id.id, "partner_id": lines.partner_id.id}
        )
        statement_line.move_id.action_post()
        (suspense | lines).reconcile()
