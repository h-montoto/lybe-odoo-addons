
[![Pre-commit Status](https://github.com/h-montoto/lybe-odoo-addons/actions/workflows/pre-commit.yml/badge.svg?branch=19.0)](https://github.com/h-montoto/lybe-odoo-addons/actions/workflows/pre-commit.yml?query=branch%3A19.0)
[![Build Status](https://github.com/h-montoto/lybe-odoo-addons/actions/workflows/test.yml/badge.svg?branch=19.0)](https://github.com/h-montoto/lybe-odoo-addons/actions/workflows/test.yml?query=branch%3A19.0)

<!-- /!\ do not modify above this line -->

# lybe-odoo-addons

Odoo addons maintained by LyBe Creators.

This repository follows the OCA layout: each Odoo series lives in its own
branch (`19.0` for Odoo 19.0), and every branch holds the addons
available for that series.

<!-- /!\ do not modify below this line -->

<!-- prettier-ignore-start -->

[//]: # (addons)

Available addons
----------------
addon | version | maintainers | summary
--- | --- | --- | ---
[account_promissory_note_discount](account_promissory_note_discount/) | 19.0.1.0.0 |  | Customer promissory notes: portfolio, bank discount, maturity and unpaid notes
[product_name_multi_company](product_name_multi_company/) | 19.0.1.0.1 |  | Show a different product name per company on documents
[sale_commission_partner](sale_commission_partner/) | 19.0.1.1.4 |  | Define specific commission plans per agent-customer pair
[sale_commission_partner_pricelist](sale_commission_partner_pricelist/) | 19.0.1.0.1 |  | Keep the agent-customer commission plans when the pricelist changes

[//]: # (end addons)

<!-- prettier-ignore-end -->

## Licenses

This repository is licensed under [AGPL-3.0](LICENSE).

However, each module can have a totally different license, as long as they
adhere to Odoo Community Association (OCA) policy. Consult each module's
`__manifest__.py` file, which contains a `license` key that explains its
license.
