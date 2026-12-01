# Copyright 2026 LyBe Creators
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestMergeSubscription(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.template = cls.env["sale.subscription.template"].create(
            {"name": "Monthly maintenance"}
        )
        cls.pricelist = cls.env["product.pricelist"].create(
            {"name": "Subscription pricelist"}
        )
        cls.subscription = cls._create_subscription()
        cls.other_subscription = cls._create_subscription()

    @classmethod
    def _create_subscription(cls):
        return cls.env["sale.subscription"].create(
            {
                "partner_id": cls.partner_a.id,
                "template_id": cls.template.id,
                "pricelist_id": cls.pricelist.id,
            }
        )

    def _create_invoice(self, subscription=None):
        invoice = self.init_invoice(
            "out_invoice", partner=self.partner_a, products=self.product_a
        )
        if subscription:
            invoice.subscription_id = subscription
        return invoice

    def _merge(self, invoices):
        invoices_info = invoices.do_merge()
        self.assertEqual(len(invoices_info), 1, "The invoices should be merged")
        return self.env["account.move"].browse(list(invoices_info))

    def test_subscription_kept_when_one_invoice_has_it(self):
        """Typical case: subscription invoice merged with a sale order one."""
        invoices = self._create_invoice(self.subscription) | self._create_invoice()
        merged = self._merge(invoices)
        self.assertEqual(merged.subscription_id, self.subscription)
        self.assertIn(merged, self.subscription.invoice_ids)
        self.assertEqual(set(invoices.mapped("state")), {"cancel"})

    def test_subscription_kept_when_all_invoices_share_it(self):
        invoices = self._create_invoice(self.subscription) | self._create_invoice(
            self.subscription
        )
        merged = self._merge(invoices)
        self.assertEqual(merged.subscription_id, self.subscription)

    def test_no_subscription_when_invoices_have_different_ones(self):
        invoices = self._create_invoice(self.subscription) | self._create_invoice(
            self.other_subscription
        )
        merged = self._merge(invoices)
        self.assertFalse(merged.subscription_id)

    def test_no_subscription_when_none_of_the_invoices_has_one(self):
        invoices = self._create_invoice() | self._create_invoice()
        merged = self._merge(invoices)
        self.assertFalse(merged.subscription_id)
