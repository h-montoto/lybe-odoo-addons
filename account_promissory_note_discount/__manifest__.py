# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
{
    "name": "Account Promissory Note Discount",
    "summary": "Customer promissory notes: portfolio, bank discount, maturity and "
    "unpaid notes",
    "version": "19.0.1.1.0",
    "author": "LyBe Creators, Odoo Community Association (OCA)",
    "website": "https://github.com/h-montoto/lybe-odoo-addons",
    "category": "Accounting/Accounting",
    "license": "AGPL-3",
    "development_status": "Alpha",
    "maintainers": [],
    "depends": ["account"],
    "data": [
        "security/ir.model.access.csv",
        "security/ir_rule.xml",
        "data/ir_cron.xml",
        "wizards/account_promissory_note_collect_views.xml",
        "wizards/account_promissory_note_return_views.xml",
        "wizards/account_payment_register_views.xml",
        "views/account_promissory_note_views.xml",
        "views/account_promissory_note_discount_views.xml",
        "views/account_payment_views.xml",
        "views/account_journal_views.xml",
        "views/res_config_settings_views.xml",
        "views/menus.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
}
