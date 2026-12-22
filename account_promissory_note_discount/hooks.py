# Copyright 2026 LyBe Creators - Hugo Montoto <hugo.montoto@gmail.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

# Accounts of the Spanish chart of accounts used as defaults when available.
DEFAULT_ACCOUNT_REFS = {
    "promissory_note_portfolio_account_id": "account_common_4310",
    "promissory_note_discounted_account_id": "account_common_4311",
    "promissory_note_unpaid_account_id": "account_common_4315",
    "promissory_note_interest_account_id": "account_common_6653",
    "promissory_note_commission_account_id": "account_common_626",
}


def post_init_hook(env):
    """Propose the accounts of the Spanish chart where that chart is installed."""
    for company in env["res.company"].search([]):
        chart = env["account.chart.template"].with_company(company)
        for field_name, xmlid in DEFAULT_ACCOUNT_REFS.items():
            if company[field_name]:
                continue
            account = chart.ref(xmlid, raise_if_not_found=False)
            if account:
                company[field_name] = account
        if not company.promissory_note_journal_id:
            company.promissory_note_journal_id = env["account.journal"].search(
                [
                    *env["account.journal"]._check_company_domain(company),
                    ("type", "=", "general"),
                ],
                limit=1,
            )
