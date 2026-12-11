import base64
from unittest.mock import patch

import requests

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from ..services.ai_client import AIProviderError


@tagged("post_install", "-at_install")
class TestAccountMoveAIDigitization(TransactionCase):
    def setUp(self):
        super().setUp()
        self.partner = self.env["res.partner"].create(
            {
                "name": "Empresa Ejemplo S.L.",
                "vat": "ESB12345678",
                "supplier_rank": 1,
            }
        )
        self.move = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.partner.id,
            }
        )

    def _sample_ai_data(self, vat=None):
        return {
            "confidence": 0.95,
            "vendor": {
                "name": "Empresa Ejemplo S.L.",
                "vat": vat,
                "email": "facturas@empresa.com",
                "phone": "+34 912 345 678",
            },
            "invoice_number": "2024-001234",
            "invoice_date": "2024-11-15",
            "due_date": "2024-12-15",
            "currency": "EUR",
            "subtotal": 1000.00,
            "tax_amount": 210.00,
            "total": 1210.00,
            "lines": [
                {
                    "description": "Servicio de desarrollo web - Noviembre 2024",
                    "quantity": 1.0,
                    "unit_price": 500.00,
                    "tax_percent": 21.0,
                    "subtotal": 500.00,
                },
                {
                    "description": "Licencia software anual",
                    "quantity": 2.0,
                    "unit_price": 250.00,
                    "tax_percent": 21.0,
                    "subtotal": 500.00,
                },
            ],
            "notes": "Pago por transferencia bancaria. IBAN: ES76...",
        }

    def test_apply_ai_data_fills_partner_date_and_lines(self):
        data = self._sample_ai_data(vat="ESB12345678")
        self.move._apply_ai_data(data)

        self.assertEqual(self.move.partner_id, self.partner)
        self.assertEqual(str(self.move.invoice_date), "2024-11-15")
        self.assertEqual(self.move.ai_digitization_state, "done")
        self.assertEqual(len(self.move.invoice_line_ids), 2)

    def test_find_partner_matches_by_vat(self):
        vendor_data = {"vat": "ESB12345678", "name": "Nombre Distinto S.L."}
        found = self.move._find_partner_from_ai_data(vendor_data)
        self.assertEqual(found, self.partner)

    def test_apply_ai_data_creates_generic_line_when_product_not_found(self):
        data = self._sample_ai_data(vat="ESB12345678")
        self.move._apply_ai_data(data)

        line = self.move.invoice_line_ids.filtered(
            lambda line: "Servicio de desarrollo" in line.name
        )
        self.assertTrue(line)
        self.assertFalse(line.product_id)

    def test_find_product_matches_despite_extra_billing_period_text(self):
        product = self.env["product.product"].create(
            {"name": "Claude Pro", "purchase_ok": True}
        )
        found = self.move._find_product_from_description(
            "Claude Pro\nJul 25Aug 25, 2026"
        )
        self.assertEqual(found, product)

    def test_find_product_returns_empty_when_no_good_match(self):
        self.env["product.product"].create({"name": "Claude Pro", "purchase_ok": True})
        found = self.move._find_product_from_description("Servicio totalmente distinto")
        self.assertFalse(found)

    def test_message_new_does_not_crash_on_three_element_attachment_tuples(self):
        """Odoo produce msg_dict['attachments'] como namedtuples (fname, content, info):
        3 elementos, no 2. message_new no debe romper el fetch de correo por esto."""
        purchase_journal = self.env["account.journal"].search(
            [("type", "=", "purchase")], limit=1
        )
        msg_dict = {
            "message_id": "<test-attachment-tuple@example.com>",
            "from": "proveedor@example.com",
            "attachments": [("invoice.pdf", b"%PDF-1.4 fake", {"encoding": None})],
        }
        move = self.env["account.move"].message_new(
            msg_dict,
            custom_values={
                "move_type": "in_invoice",
                "journal_id": purchase_journal.id,
            },
        )
        self.assertEqual(move.move_type, "in_invoice")

    def test_action_ai_digitize_propagates_provider_error_with_details(self):
        """El fallo del proveedor llega al usuario como AIProviderError: Odoo lo
        muestra en la ventana de error con el detalle completo y copiable."""
        self.env["ir.config_parameter"].sudo().set_param(
            "ai_invoice.provider", "gemini"
        )
        self.env["ir.config_parameter"].sudo().set_param(
            "ai_invoice.api_key", "test-api-key-123"
        )
        self.env["ir.config_parameter"].sudo().set_param(
            "ai_invoice.model", "gemini-flash-lite-latest"
        )
        self.env["ir.attachment"].create(
            {
                "name": "invoice.pdf",
                "res_model": "account.move",
                "res_id": self.move.id,
                "mimetype": "application/pdf",
                "datas": base64.b64encode(b"%PDF-1.4 fake"),
            }
        )
        response = requests.Response()
        response.status_code = 400
        response.reason = "Bad Request"
        response._content = b'{"error": {"message": "API key not valid."}}'
        ai_client_module = "odoo.addons.ai_invoice_digitization.services.ai_client"
        extractor = (
            "odoo.addons.ai_invoice_digitization.models.account_move."
            "PdfTextExtractor.extract"
        )

        with (
            patch(extractor, return_value="invoice text"),
            patch(f"{ai_client_module}.requests.post", return_value=response),
            self.assertLogs(ai_client_module, "ERROR"),
            self.assertLogs(
                "odoo.addons.ai_invoice_digitization.models.account_move", "ERROR"
            ),
            self.assertRaises(AIProviderError) as ctx,
        ):
            self.move.action_ai_digitize()

        self.assertIn("API key not valid.", str(ctx.exception))
        self.assertIn("400 Bad Request", str(ctx.exception))
