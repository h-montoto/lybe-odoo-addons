# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date


class AccountPromissoryNoteDiscount(models.Model):
    _name = "account.promissory.note.discount"
    _description = "Promissory Note Discount Remittance"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(
        string="Reference",
        help="Reference of the discount given by the bank.",
        copy=False,
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(
        required=True, default=fields.Date.context_today, copy=False, tracking=True
    )
    bank_journal_id = fields.Many2one(
        "account.journal",
        string="Bank",
        domain="[('type', '=', 'bank'), ('is_promissory_note_journal', '=', False)]",
        check_company=True,
        tracking=True,
    )
    note_ids = fields.Many2many(
        "account.promissory.note",
        string="Promissory Notes",
        copy=False,
        check_company=True,
    )
    note_type = fields.Selection(
        selection=lambda self: self.env["account.promissory.note"]._get_note_types(),
        string="Type",
        compute="_compute_note_type",
        store=True,
    )
    charge_mode = fields.Selection(
        [
            ("total", "One total for the remittance"),
            ("note", "Detailed by note"),
        ],
        string="Bank Charges",
        default="total",
        required=True,
    )
    amount_total = fields.Monetary(
        string="Nominal", compute="_compute_amount_total", store=True
    )
    interest_amount = fields.Monetary(
        string="Interest",
        compute="_compute_charges",
        store=True,
        readonly=False,
        tracking=True,
        copy=False,
    )
    commission_amount = fields.Monetary(
        string="Commission",
        compute="_compute_charges",
        store=True,
        readonly=False,
        tracking=True,
        copy=False,
    )
    net_amount = fields.Monetary(
        string="Net Received", compute="_compute_net_amount", store=True
    )
    move_id = fields.Many2one(
        "account.move",
        string="Discount Entry",
        readonly=True,
        copy=False,
        index="btree_not_null",
        check_company=True,
    )
    debt_account_id = fields.Many2one("account.account", readonly=True, copy=False)
    discounted_account_id = fields.Many2one(
        "account.account", readonly=True, copy=False
    )
    state = fields.Selection(
        [("draft", "Draft"), ("posted", "Discounted")],
        string="Status",
        compute="_compute_state",
        store=True,
        tracking=True,
    )

    _charges_positive = models.Constraint(
        "CHECK(COALESCE(interest_amount, 0) >= 0 "
        "AND COALESCE(commission_amount, 0) >= 0)",
        "The interest and the commission cannot be negative.",
    )

    @api.depends("name", "date", "bank_journal_id")
    def _compute_display_name(self):
        for discount in self:
            discount.display_name = discount.name or " ".join(
                part
                for part in (
                    discount.bank_journal_id.name,
                    discount.date and format_date(self.env, discount.date),
                )
                if part
            )

    @api.depends("note_ids.note_type")
    def _compute_note_type(self):
        for discount in self:
            discount.note_type = discount.note_ids[:1].note_type

    @api.constrains("note_ids")
    def _check_note_type(self):
        for discount in self:
            if len(set(discount.note_ids.mapped("note_type"))) > 1:
                raise ValidationError(
                    self.env._(
                        "All the notes of a remittance must be of the same type."
                    )
                )

    @api.depends("note_ids.amount")
    def _compute_amount_total(self):
        for discount in self:
            discount.amount_total = sum(discount.note_ids.mapped("amount"))

    @api.depends(
        "charge_mode", "note_ids.interest_amount", "note_ids.commission_amount"
    )
    def _compute_charges(self):
        for discount in self:
            if discount.charge_mode == "note":
                notes = discount.note_ids
                discount.interest_amount = sum(notes.mapped("interest_amount"))
                discount.commission_amount = sum(notes.mapped("commission_amount"))
            else:
                discount.interest_amount = discount.interest_amount
                discount.commission_amount = discount.commission_amount

    @api.depends("amount_total", "interest_amount", "commission_amount")
    def _compute_net_amount(self):
        for discount in self:
            discount.net_amount = (
                discount.amount_total
                - discount.interest_amount
                - discount.commission_amount
            )

    @api.depends("move_id.state")
    def _compute_state(self):
        for discount in self:
            discount.state = "posted" if discount.move_id.state == "posted" else "draft"

    def write(self, vals):
        protected = {
            "company_id",
            "date",
            "bank_journal_id",
            "note_ids",
            "charge_mode",
            "interest_amount",
            "commission_amount",
        }
        if protected & set(vals) and any(d.state == "posted" for d in self):
            raise UserError(
                self.env._("Undo the discount before changing the remittance.")
            )
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_posted(self):
        if any(discount.state == "posted" for discount in self):
            raise UserError(
                self.env._("Undo the discount before deleting the remittance.")
            )

    def _distribute(self, total, weights):
        """Split a total among the notes; the last one takes the rounding."""
        self.ensure_one()
        total_weight = sum(weights)
        shares, pending = [], total
        for weight in weights[:-1]:
            share = self.currency_id.round(total * weight / total_weight)
            shares.append(share)
            pending -= share
        return shares + [self.currency_id.round(pending)]

    def _distribute_charges(self):
        """Interest grows with the amount and the days left; commission only
        with the amount.
        """
        self.ensure_one()
        amounts = self.note_ids.mapped("amount")
        days = [(note.date_due - self.date).days for note in self.note_ids]
        interests = self._distribute(
            self.interest_amount,
            [amount * day for amount, day in zip(amounts, days, strict=True)],
        )
        commissions = self._distribute(self.commission_amount, amounts)
        for note, interest, commission in zip(
            self.note_ids, interests, commissions, strict=True
        ):
            note.write({"interest_amount": interest, "commission_amount": commission})

    def _check_can_discount(self):
        self.ensure_one()
        if self.state != "draft":
            raise UserError(self.env._("This remittance is already discounted."))
        if not self.bank_journal_id:
            raise UserError(self.env._("Set the bank that discounts the notes."))
        if not self.note_ids:
            raise UserError(self.env._("Add at least one promissory note."))
        self.note_ids._check_operation(["portfolio"])
        due = self.note_ids.filtered(lambda note: note.date_due <= self.date)
        if due:
            raise UserError(
                self.env._(
                    "The note %s is already due on the date of the discount.",
                    due[0].display_name,
                )
            )
        if self.currency_id.compare_amounts(self.net_amount, 0) <= 0:
            raise UserError(
                self.env._("The bank charges cannot exceed the amount of the notes.")
            )

    def _get_charge_account(self, field_name):
        """Account of the interest or of the commission."""
        return self.company_id._get_promissory_note_type_account(
            field_name, self.note_type
        )

    def _prepare_charge_lines(self):
        self.ensure_one()
        vals_list = []
        for amount, field_name, label in (
            (
                self.interest_amount,
                "promissory_note_interest_account_id",
                self.env._("Discount interest"),
            ),
            (
                self.commission_amount,
                "promissory_note_commission_account_id",
                self.env._("Discount commission"),
            ),
        ):
            if not self.currency_id.is_zero(amount):
                account = self._get_charge_account(field_name)
                vals_list.append(
                    {
                        "name": f"{label}: {self.display_name}",
                        "account_id": account.id,
                        "balance": amount,
                    }
                )
        return vals_list

    def action_discount(self):
        for discount in self:
            discount._discount()

    def _discount(self):
        self.ensure_one()
        if self.charge_mode == "note":
            # The detail always prevails over any total written from outside
            self._compute_charges()
        self._check_can_discount()
        company = self.company_id
        debt = self.bank_journal_id._get_promissory_note_account(
            "promissory_note_debt_account_id"
        )
        bridge = self.bank_journal_id._get_promissory_note_account(
            "promissory_note_bridge_account_id"
        )
        discounted = company._get_promissory_note_type_account(
            "promissory_note_discounted_account_id", self.note_type
        )
        if self.charge_mode == "total":
            self._distribute_charges()
        label = self.env._("Notes discounted")
        lines = [
            {
                "name": f"{label}: {self.display_name}",
                "account_id": bridge.id,
                "balance": self.net_amount,
            },
            *self._prepare_charge_lines(),
        ]
        portfolio_accounts = {}
        for note in self.note_ids:
            portfolio = portfolio_accounts[note] = note._get_portfolio_account()
            lines += [
                note._prepare_line(debt, -note.amount, label, with_partner=False),
                note._prepare_line(discounted, note.amount, label),
                note._prepare_line(portfolio, -note.amount, label),
            ]
        move = self.env["account.move"]._create_promissory_note_move(
            company, self.date, f"{label}: {self.display_name}", lines
        )
        self.note_ids.with_context(promissory_note_operation=True).write(
            {"discount_id": self.id, "bank_journal_id": self.bank_journal_id.id}
        )
        self.write(
            {
                "move_id": move.id,
                "debt_account_id": debt.id,
                "discounted_account_id": discounted.id,
            }
        )
        for note, account in portfolio_accounts.items():
            note._reconcile_note_lines(move, account)

    def action_undo(self):
        """Return the notes to the portfolio."""
        for discount in self:
            discount.note_ids._check_operation(["discounted"])
            discount.move_id._cancel_promissory_note_moves()
            discount.note_ids.write({"discount_id": False})
            if discount.charge_mode == "total":
                # The shares were calculated when discounting, not typed in
                discount.note_ids.write({"interest_amount": 0, "commission_amount": 0})
            discount.write(
                {
                    "move_id": False,
                    "debt_account_id": False,
                    "discounted_account_id": False,
                }
            )

    def action_open_move(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "res_id": self.move_id.id,
            "view_mode": "form",
        }

    def copy_data(self, default=None):
        # The notes of a remittance cannot be discounted twice
        return super().copy_data({"note_ids": [Command.clear()], **(default or {})})
