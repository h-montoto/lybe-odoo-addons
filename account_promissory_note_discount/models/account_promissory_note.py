# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain

_logger = logging.getLogger(__name__)


class AccountPromissoryNote(models.Model):
    _name = "account.promissory.note"
    _description = "Promissory Note"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date_due, id"
    _check_company_auto = True

    name = fields.Char(
        string="Number",
        compute="_compute_from_payment",
        store=True,
        readonly=False,
        required=True,
        precompute=True,
    )
    note_type = fields.Selection(
        [("promissory_note", "Promissory Note")],
        string="Type",
        default="promissory_note",
        required=True,
        index=True,
    )
    company_id = fields.Many2one(
        "res.company",
        required=True,
        index=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    payment_id = fields.Many2one(
        "account.payment",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="cascade",
        check_company=True,
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Customer",
        compute="_compute_from_payment",
        store=True,
        readonly=False,
        required=True,
        precompute=True,
        index=True,
        tracking=True,
    )
    amount = fields.Monetary(
        compute="_compute_from_payment",
        store=True,
        readonly=False,
        precompute=True,
        tracking=True,
    )
    date_received = fields.Date(
        string="Received On",
        compute="_compute_from_payment",
        store=True,
        readonly=False,
        precompute=True,
    )
    date_due = fields.Date(
        string="Due Date",
        compute="_compute_from_payment",
        store=True,
        readonly=False,
        required=True,
        precompute=True,
        index=True,
        tracking=True,
    )
    date_settlement = fields.Date(
        string="Considered Collected On",
        compute="_compute_date_settlement",
        help="Due date plus the grace days of the company.",
    )
    opening_state = fields.Selection(
        [("portfolio", "In Portfolio"), ("discounted", "Discounted")],
        string="Initial Status",
        default="portfolio",
        help="Status of a note that was already alive when it was entered by hand. "
        "No entry is created: its balance must be in the opening entries.",
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("portfolio", "In Portfolio"),
            ("discounted", "Discounted"),
            ("collected", "Collected"),
            ("unpaid", "Unpaid"),
            ("cancel", "Cancelled"),
        ],
        string="Status",
        compute="_compute_state",
        store=True,
        index=True,
        tracking=True,
    )
    bank_journal_id = fields.Many2one(
        "account.journal",
        string="Bank",
        domain="[('type', '=', 'bank'), ('is_promissory_note_journal', '=', False)]",
        check_company=True,
        index="btree_not_null",
        tracking=True,
        copy=False,
        help="Bank where the note has been discounted or presented for collection.",
    )
    discount_id = fields.Many2one(
        "account.promissory.note.discount",
        string="Discount Remittance",
        readonly=True,
        copy=False,
        index="btree_not_null",
        ondelete="restrict",
        check_company=True,
    )
    interest_amount = fields.Monetary(string="Interest", copy=False)
    commission_amount = fields.Monetary(string="Commission", copy=False)
    collection_move_id = fields.Many2one(
        "account.move",
        string="Collection Entry",
        readonly=True,
        copy=False,
        index="btree_not_null",
    )
    settlement_move_id = fields.Many2one(
        "account.move",
        string="Maturity Entry",
        readonly=True,
        copy=False,
        index="btree_not_null",
        help="Entry that cancels the debt with the bank.",
    )
    return_move_id = fields.Many2one(
        "account.move",
        string="Unpaid Entry",
        readonly=True,
        copy=False,
        index="btree_not_null",
    )
    fee_invoice_id = fields.Many2one(
        "account.move",
        string="Fee Invoice",
        readonly=True,
        copy=False,
        index="btree_not_null",
    )
    unpaid_residual = fields.Monetary(
        string="Pending from Customer",
        compute="_compute_unpaid_residual",
        store=True,
        help="Part of an unpaid note that the customer still owes.",
    )
    settlement_error = fields.Text(readonly=True, copy=False)
    move_line_ids = fields.One2many(
        "account.move.line", "promissory_note_id", string="Journal Items"
    )

    _payment_uniq = models.UniqueIndex(
        "(payment_id) WHERE payment_id IS NOT NULL",
        "A payment can only have one promissory note.",
    )
    _amount_positive = models.Constraint(
        "CHECK(amount > 0)", "The amount of a promissory note must be positive."
    )
    _charges_positive = models.Constraint(
        "CHECK(COALESCE(interest_amount, 0) >= 0 "
        "AND COALESCE(commission_amount, 0) >= 0)",
        "The interest and the commission cannot be negative.",
    )

    # ------------------------------------------------------------------
    # Computes and constraints
    # ------------------------------------------------------------------

    @api.depends(
        "payment_id.name",
        "payment_id.promissory_note_number",
        "payment_id.promissory_note_date_due",
        "payment_id.partner_id",
        "payment_id.amount",
        "payment_id.date",
    )
    def _compute_from_payment(self):
        for note in self:
            payment = note.payment_id
            if not payment:
                # Notes entered by hand keep their own values
                note.name = note.name
                note.partner_id = note.partner_id
                note.amount = note.amount
                note.date_received = note.date_received
                note.date_due = note.date_due
                continue
            note.name = payment.promissory_note_number or payment.name or "/"
            note.partner_id = payment.partner_id
            note.amount = payment.amount
            note.date_received = payment.date
            note.date_due = payment.promissory_note_date_due

    @api.depends("date_due", "note_type", "company_id.promissory_note_grace_days")
    def _compute_date_settlement(self):
        for note in self:
            note.date_settlement = note.date_due and note.date_due + timedelta(
                days=note.company_id._get_promissory_note_grace_days(note.note_type)
            )

    @api.depends(
        "opening_state",
        "payment_id.state",
        "payment_id.move_id.line_ids.amount_residual",
        "discount_id.move_id.state",
        "collection_move_id.state",
        "settlement_move_id.state",
        "return_move_id.state",
    )
    def _compute_state(self):
        """The status is deduced from the entries, so that undoing an entry or
        reconciling the note directly with the bank statement keeps it right.
        """
        for note in self:
            payment = note.payment_id
            if note.return_move_id.state == "posted":
                note.state = "unpaid"
            elif payment and payment.state not in ("in_process", "paid"):
                note.state = "draft" if payment.state == "draft" else "cancel"
            elif (
                note.settlement_move_id.state == "posted"
                or note.collection_move_id.state == "posted"
            ):
                note.state = "collected"
            elif note._is_discounted():
                note.state = "discounted"
            elif payment and note._is_portfolio_reconciled():
                note.state = "collected"
            else:
                note.state = "portfolio"

    @api.depends("state", "return_move_id.line_ids.amount_residual")
    def _compute_unpaid_residual(self):
        for note in self:
            lines = self.env["account.move.line"]
            if note.state == "unpaid":
                lines = note.return_move_id.line_ids.filtered(
                    lambda line: line.account_type == "asset_receivable"
                    and line.balance > 0
                )
            note.unpaid_residual = sum(lines.mapped("amount_residual"))

    @api.constrains("payment_id", "opening_state", "bank_journal_id")
    def _check_opening_bank(self):
        for note in self:
            if (
                not note.payment_id
                and note.opening_state == "discounted"
                and not note.bank_journal_id
            ):
                raise ValidationError(
                    self.env._("Set the bank that discounted the note %s.", note.name)
                )

    def write(self, vals):
        protected = {
            "amount",
            "partner_id",
            "date_due",
            "company_id",
            "opening_state",
            "bank_journal_id",
            "note_type",
        }
        if protected & set(vals) and not self.env.context.get(
            "promissory_note_operation"
        ):
            for note in self:
                changed = any(
                    note._is_value_changed(name, vals[name])
                    for name in protected & set(vals)
                )
                if changed and note._has_operations():
                    raise UserError(
                        self.env._(
                            "The note %s already has entries. Undo them before "
                            "changing it.",
                            note.display_name,
                        )
                    )
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_started(self):
        for note in self:
            if note.payment_id:
                raise UserError(
                    self.env._(
                        "The note %s comes from a payment. Cancel the payment instead.",
                        note.display_name,
                    )
                )
            if note._has_operations():
                raise UserError(
                    self.env._(
                        "The note %s already has entries. Undo them before "
                        "deleting it.",
                        note.display_name,
                    )
                )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @api.model
    def _get_note_types(self):
        return self._fields["note_type"]._description_selection(self.env)

    def _is_value_changed(self, field_name, value):
        self.ensure_one()
        field = self._fields[field_name]
        return field.convert_to_cache(value, self) != field.convert_to_cache(
            self[field_name], self
        )

    def _has_operations(self):
        self.ensure_one()
        return bool(
            self.discount_id
            or self.collection_move_id
            or self.settlement_move_id
            or self.return_move_id
        )

    def _is_discounted(self):
        self.ensure_one()
        if self.discount_id:
            return self.discount_id.move_id.state == "posted"
        return not self.payment_id and self.opening_state == "discounted"

    def _get_portfolio_line(self):
        """Journal item of the payment that keeps the note in portfolio."""
        self.ensure_one()
        if not self.payment_id.move_id:
            return self.env["account.move.line"]
        return self.payment_id._seek_for_lines()[0]

    def _is_portfolio_reconciled(self):
        self.ensure_one()
        lines = self._get_portfolio_line()
        return bool(lines) and self.currency_id.is_zero(
            sum(lines.mapped("amount_residual"))
        )

    def _get_portfolio_account(self):
        self.ensure_one()
        return self._get_portfolio_line().account_id[
            :1
        ] or self.company_id._get_promissory_note_setting(
            "promissory_note_portfolio_account_id"
        )

    def _check_operation(self, allowed_states):
        for note in self:
            if note.state not in allowed_states:
                raise UserError(
                    self.env._(
                        "This operation is not possible on the note %(note)s: its "
                        "status is '%(state)s'.",
                        note=note.display_name,
                        state=dict(
                            note._fields["state"]._description_selection(self.env)
                        )[note.state],
                    )
                )

    def _prepare_line(self, account, balance, label, with_partner=True, **extra):
        self.ensure_one()
        return {
            "name": f"{label}: {self.name}",
            "account_id": account.id,
            "partner_id": self.partner_id.id if with_partner else False,
            "balance": balance,
            "date_maturity": self.date_due,
            "promissory_note_id": self.id,
            **extra,
        }

    def _reconcile_note_lines(self, move, account):
        """Reconcile the items of the note in the account: those of the new move
        with the ones left open by the previous step.
        """
        self.ensure_one()
        if not account.reconcile:
            return
        lines = self.move_line_ids | self._get_portfolio_line()
        lines = lines.filtered(
            lambda line: line.account_id == account
            and line.parent_state == "posted"
            and not line.reconciled
        )
        if move & lines.move_id and len(lines.move_id) > 1:
            lines.reconcile()

    # ------------------------------------------------------------------
    # Accounting operations
    # ------------------------------------------------------------------

    def _collect(self, date, bank_journal):
        """Collect notes that were not discounted: bank against portfolio."""
        self._check_operation(["portfolio"])
        bridge = bank_journal._get_promissory_note_account(
            "promissory_note_bridge_account_id"
        )
        for note in self:
            account = note._get_portfolio_account()
            label = self.env._("Note collected")
            move = self.env["account.move"]._create_promissory_note_move(
                note.company_id,
                date,
                f"{label}: {note.name}",
                [
                    note._prepare_line(bridge, note.amount, label),
                    note._prepare_line(account, -note.amount, label),
                ],
            )
            note.with_context(promissory_note_operation=True).write(
                {"collection_move_id": move.id, "bank_journal_id": bank_journal.id}
            )
            note._reconcile_note_lines(move, account)

    def _prepare_settlement_lines(self, label):
        """Cancel the debt with the bank against the discounted note."""
        self.ensure_one()
        # The configuration may have changed since the note was discounted
        debt = (
            self.discount_id.debt_account_id
            or self.bank_journal_id._get_promissory_note_account(
                "promissory_note_debt_account_id"
            )
        )
        discounted = (
            self.discount_id.discounted_account_id
            or self.company_id._get_promissory_note_type_account(
                "promissory_note_discounted_account_id", self.note_type
            )
        )
        return debt | discounted, [
            self._prepare_line(debt, self.amount, label, with_partner=False),
            self._prepare_line(discounted, -self.amount, label),
        ]

    def _settle(self, date=None):
        """Book the maturity of discounted notes that the customer has paid."""
        self._check_operation(["discounted"])
        for note in self:
            label = self.env._("Discounted note collected by the bank")
            accounts, lines = note._prepare_settlement_lines(label)
            move = self.env["account.move"]._create_promissory_note_move(
                note.company_id,
                date or note._get_settlement_accounting_date(),
                f"{label}: {note.name}",
                lines,
            )
            note.write({"settlement_move_id": move.id, "settlement_error": False})
            for account in accounts:
                note._reconcile_note_lines(move, account)

    def _get_settlement_accounting_date(self):
        """Due date, moved to the first open day if its period is locked."""
        self.ensure_one()
        date = max(self.date_due, self.discount_id.date or self.date_due)
        locks = self.company_id._get_violated_lock_dates(
            date, False, self.company_id.promissory_note_journal_id
        )
        return locks[-1][0] + timedelta(days=1) if locks else date

    def _return_unpaid(self, date, bank_journal, fee_amount=0.0):
        """Book a note returned unpaid, whatever its previous status."""
        self.ensure_one()
        self._check_operation(["portfolio", "discounted", "collected"])
        company = self.company_id
        label = self.env._("Unpaid note")
        unpaid = company._get_promissory_note_setting(
            "promissory_note_unpaid_account_id"
        )
        to_reconcile = self.env["account.account"]
        lines = [self._prepare_line(unpaid, self.amount, label, date_maturity=date)]
        bridge = self.env["account.account"]
        if self.state != "portfolio" or fee_amount:
            if not bank_journal:
                raise UserError(self.env._("Set the bank that returns the note."))
            bridge = bank_journal._get_promissory_note_account(
                "promissory_note_bridge_account_id"
            )
        if self.state == "portfolio":
            # The bank never paid it: it only leaves the portfolio
            to_reconcile = self._get_portfolio_account()
            lines.append(self._prepare_line(to_reconcile, -self.amount, label))
        else:
            lines.append(self._prepare_line(bridge, -self.amount, label))
        if self.state == "discounted":
            to_reconcile, settlement_lines = self._prepare_settlement_lines(label)
            lines += settlement_lines
        if fee_amount:
            fee_label = self.env._("Return fees")
            commission = company._get_promissory_note_setting(
                "promissory_note_commission_account_id"
            )
            lines += [
                self._prepare_line(commission, fee_amount, fee_label),
                self._prepare_line(bridge, -fee_amount, fee_label),
            ]
        move = self.env["account.move"]._create_promissory_note_move(
            company, date, f"{label}: {self.name}", lines
        )
        self.write({"return_move_id": move.id, "settlement_error": False})
        for account in to_reconcile:
            self._reconcile_note_lines(move, account)

    # ------------------------------------------------------------------
    # Scheduled action
    # ------------------------------------------------------------------

    @api.model
    def _get_notes_to_settle(self):
        today = fields.Date.context_today(self)
        notes = self.browse()
        groups = self._read_group(
            [("state", "=", "discounted")], ["company_id", "note_type"]
        )
        for company, note_type in groups:
            limit = today - timedelta(
                days=company._get_promissory_note_grace_days(note_type)
            )
            notes |= self.search(
                Domain("company_id", "=", company.id)
                & Domain("note_type", "=", note_type)
                & Domain("state", "=", "discounted")
                & Domain("date_due", "<=", limit)
            )
        return notes

    @api.model
    def _cron_settle_due_notes(self):
        """Settle the notes whose grace days are over. A note that fails keeps its
        error and does not stop the others.
        """
        notes = self._get_notes_to_settle()
        in_cron = bool(self.env.context.get("ir_cron_progress_id"))
        if in_cron:
            self.env["ir.cron"]._commit_progress(remaining=len(notes))
        for note in notes:
            try:
                with self.env.cr.savepoint():
                    note.with_company(note.company_id)._settle()
            except (UserError, ValidationError) as error:
                _logger.warning("Promissory note %s not settled: %s", note.id, error)
                note.settlement_error = str(error)
            if in_cron:
                self.env["ir.cron"]._commit_progress(1)

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------

    def action_settle(self):
        """Book the maturity now, without waiting for the grace days."""
        today = fields.Date.context_today(self)
        early = self.filtered(lambda note: note.date_due > today)
        if early:
            raise UserError(
                self.env._("The note %s is not due yet.", early[0].display_name)
            )
        self._settle()

    def action_undo(self):
        """Undo the last step of the note, except the discount itself, which is
        undone from its remittance.
        """
        for note in self:
            if note.return_move_id:
                note._undo_return()
            elif note.settlement_move_id:
                note.settlement_move_id._cancel_promissory_note_moves()
                note.settlement_move_id = False
            elif note.collection_move_id:
                note.collection_move_id._cancel_promissory_note_moves()
                note.collection_move_id = False
            else:
                raise UserError(
                    self.env._("The note %s has nothing to undo.", note.display_name)
                )

    def _undo_return(self):
        self.ensure_one()
        if self.fee_invoice_id.state == "posted":
            raise UserError(
                self.env._(
                    "The return fees are already invoiced in %s. Refund or cancel "
                    "that invoice first.",
                    self.fee_invoice_id.display_name,
                )
            )
        if self.fee_invoice_id.state == "draft":
            self.fee_invoice_id.button_cancel()
        self.return_move_id._cancel_promissory_note_moves()
        self.write({"return_move_id": False, "fee_invoice_id": False})

    def action_create_discount(self):
        self._check_operation(["portfolio"])
        if len(self.company_id) > 1:
            raise UserError(self.env._("Select notes of a single company."))
        discount = self.env["account.promissory.note.discount"].create(
            {
                "company_id": self.company_id.id,
                "bank_journal_id": self.bank_journal_id.id
                if len(self.bank_journal_id) == 1
                else False,
                "note_ids": [fields.Command.set(self.ids)],
            }
        )
        return {
            "type": "ir.actions.act_window",
            "res_model": discount._name,
            "res_id": discount.id,
            "view_mode": "form",
        }

    def _action_open_wizard(self, model, name):
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": model,
            "view_mode": "form",
            "target": "new",
            "context": {"active_model": self._name, "active_ids": self.ids},
        }

    def action_open_collect(self):
        self._check_operation(["portfolio"])
        return self._action_open_wizard(
            "account.promissory.note.collect", self.env._("Register Collection")
        )

    def action_open_return(self):
        self.ensure_one()
        self._check_operation(["portfolio", "discounted", "collected"])
        return self._action_open_wizard(
            "account.promissory.note.return", self.env._("Register Unpaid Note")
        )

    def action_open_moves(self):
        self.ensure_one()
        moves = (
            self.payment_id.move_id
            | self.discount_id.move_id
            | self.collection_move_id
            | self.settlement_move_id
            | self.return_move_id
        )
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Journal Entries"),
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", moves.ids)],
        }
