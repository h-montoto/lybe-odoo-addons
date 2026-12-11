import json
from unittest.mock import patch

import requests

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase

from ..services.ai_client import (
    MAX_ATTEMPTS,
    MAX_DETAIL_LENGTH,
    RETRY_DELAYS,
    AIInvoiceClient,
    AIProviderError,
)

_CLIENT_MODULE = "odoo.addons.ai_invoice_digitization.services.ai_client"
_CLIENT_LOGGER = _CLIENT_MODULE
_POST_TARGET = f"{_CLIENT_MODULE}.requests.post"
_SLEEP_TARGET = f"{_CLIENT_MODULE}.sleep"
_MONOTONIC_TARGET = f"{_CLIENT_MODULE}.monotonic"

GEMINI_OVERLOADED_BODY = {
    "error": {
        "code": 503,
        "message": "The model is overloaded. Please try again later.",
        "status": "UNAVAILABLE",
    }
}


def make_response(status_code=200, json_body=None, text=None, reason=None):
    """Construye un ``requests.Response`` real para que ``ok``, ``json()`` y
    ``text`` se comporten como en producción.
    """
    response = requests.Response()
    response.status_code = status_code
    response.reason = reason or ("OK" if status_code == 200 else "Error")
    response.url = "https://example.com/api"
    if json_body is not None:
        response._content = json.dumps(json_body).encode()
        response.headers["Content-Type"] = "application/json"
    else:
        response._content = (text or "").encode()
    return response


def openai_response(content, finish_reason="stop"):
    return make_response(
        json_body={
            "choices": [
                {"message": {"content": content}, "finish_reason": finish_reason}
            ]
        }
    )


def gemini_response(text, finish_reason="STOP"):
    return make_response(
        json_body={
            "candidates": [
                {
                    "content": {"parts": [{"text": text}]},
                    "finishReason": finish_reason,
                }
            ]
        }
    )


class AIClientCase(TransactionCase):
    def setUp(self):
        super().setUp()
        # Los reintentos no deben esperar de verdad durante los tests.
        sleep_patcher = patch(_SLEEP_TARGET)
        self.mock_sleep = sleep_patcher.start()
        self.addCleanup(sleep_patcher.stop)

    def _client(self, provider="gemini", api_key="test-key", model=None):
        return AIInvoiceClient(
            self.env, provider=provider, api_key=api_key, model=model
        )

    def _extract_expecting_error(self, client, log_level="ERROR"):
        """Ejecuta la extracción esperando un ``AIProviderError`` y devuelve la
        excepción y las líneas de log capturadas.
        """
        with self.assertLogs(_CLIENT_LOGGER, log_level) as logs:
            with self.assertRaises(AIProviderError) as ctx:
                client.extract_invoice_data("some invoice text")
        return ctx.exception, "\n".join(logs.output)


class TestAIInvoiceClient(AIClientCase):
    @patch(_POST_TARGET)
    def test_extract_invoice_data_parses_valid_json_response(self, mock_post):
        mock_post.return_value = openai_response(
            '{"confidence": 0.9, "invoice_number": "INV-001"}'
        )

        data = self._client("openai").extract_invoice_data("some invoice text")

        self.assertEqual(data["invoice_number"], "INV-001")
        self.assertEqual(data["confidence"], 0.9)

    @patch(_POST_TARGET)
    def test_extract_invoice_data_strips_markdown_code_fence(self, mock_post):
        mock_post.return_value = openai_response('```json\n{"confidence": 0.8}\n```')

        data = self._client("openai").extract_invoice_data("some invoice text")

        self.assertEqual(data, {"confidence": 0.8})

    @patch(_POST_TARGET)
    def test_gemini_joins_text_parts_and_skips_thoughts(self, mock_post):
        mock_post.return_value = make_response(
            json_body={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "thinking...", "thought": True},
                                {"text": '{"confidence": '},
                                {"text": "0.7}"},
                            ]
                        },
                        "finishReason": "STOP",
                    }
                ]
            }
        )

        data = self._client().extract_invoice_data("some invoice text")

        self.assertEqual(data, {"confidence": 0.7})

    @patch(_POST_TARGET)
    def test_anthropic_reads_text_blocks(self, mock_post):
        mock_post.return_value = make_response(
            json_body={
                "content": [{"type": "text", "text": '{"confidence": 0.6}'}],
                "stop_reason": "end_turn",
            }
        )

        data = self._client("anthropic").extract_invoice_data("some invoice text")

        self.assertEqual(data, {"confidence": 0.6})


class TestAIClientForcesJsonOutput(AIClientCase):
    @patch(_POST_TARGET)
    def test_gemini_requests_json_mime_type(self, mock_post):
        mock_post.return_value = gemini_response('{"confidence": 0.9}')

        self._client().extract_invoice_data("some invoice text")

        generation_config = mock_post.call_args.kwargs["json"]["generationConfig"]
        self.assertEqual(generation_config["responseMimeType"], "application/json")
        self.assertEqual(generation_config["temperature"], 0)

    @patch(_POST_TARGET)
    def test_openai_compatible_providers_request_json_object(self, mock_post):
        for provider in ("openai", "deepseek"):
            with self.subTest(provider=provider):
                mock_post.return_value = openai_response('{"confidence": 0.9}')

                self._client(provider).extract_invoice_data("some invoice text")

                body = mock_post.call_args.kwargs["json"]
                self.assertEqual(body["response_format"], {"type": "json_object"})
                # El modo JSON de OpenAI exige mencionar «JSON» en los mensajes.
                self.assertIn("JSON", body["messages"][0]["content"])


class TestAIClientErrorDetails(AIClientCase):
    def test_provider_error_is_not_a_user_error(self):
        # Odoo muestra los UserError en un aviso simple sin detalles; el resto de
        # excepciones abren la ventana de error con el traceback copiable.
        self.assertFalse(issubclass(AIProviderError, UserError))

    @patch(_POST_TARGET)
    def test_http_error_shows_status_url_model_and_provider_body(self, mock_post):
        mock_post.return_value = make_response(
            400,
            json_body={"error": {"message": "API key not valid."}},
            reason="Bad Request",
        )

        error, _logs = self._extract_expecting_error(
            self._client(model="gemini-flash-lite-latest")
        )

        message = str(error)
        self.assertIn("error HTTP 400", message)
        self.assertIn("400 Bad Request", message)
        self.assertIn("API key not valid.", message)
        self.assertIn("gemini-flash-lite-latest:generateContent", message)
        self.assertIn("Modelo: gemini-flash-lite-latest", message)
        self.assertIn("Proveedor: gemini", message)

    @patch(_POST_TARGET)
    def test_non_json_http_body_is_shown_as_text(self, mock_post):
        mock_post.return_value = make_response(
            502, text="<html><body>Bad Gateway page</body></html>", reason="Bad Gateway"
        )

        error, _logs = self._extract_expecting_error(self._client(), "WARNING")

        self.assertIn("<html><body>Bad Gateway page</body></html>", str(error))

    @patch(_POST_TARGET)
    def test_invalid_json_content_shows_raw_content_and_finish_reason(self, mock_post):
        mock_post.return_value = gemini_response("Aquí tienes la factura: {roto")

        error, _logs = self._extract_expecting_error(self._client(), "WARNING")

        message = str(error)
        self.assertIn("no es JSON válido", message)
        self.assertIn("Aquí tienes la factura: {roto", message)
        self.assertIn("Motivo de fin de respuesta: STOP", message)
        self.assertIn("Error de análisis", message)

    @patch(_POST_TARGET)
    def test_json_that_is_not_an_object_is_rejected(self, mock_post):
        mock_post.return_value = openai_response('[{"confidence": 0.9}]')

        error, _logs = self._extract_expecting_error(self._client("openai"), "WARNING")

        self.assertIn("se esperaba un objeto JSON y se recibió list", str(error))

    @patch(_POST_TARGET)
    def test_missing_content_shows_the_whole_provider_response(self, mock_post):
        mock_post.return_value = make_response(
            json_body={
                "candidates": [],
                "promptFeedback": {"blockReason": "PROHIBITED_CONTENT"},
            }
        )

        error, _logs = self._extract_expecting_error(self._client())

        message = str(error)
        self.assertIn("no devolvió ningún contenido", message)
        self.assertIn("Motivo de fin de respuesta: PROHIBITED_CONTENT", message)
        self.assertIn('"blockReason": "PROHIBITED_CONTENT"', message)

    @patch(_POST_TARGET)
    def test_long_details_are_truncated(self, mock_post):
        huge_body = "x" * (MAX_DETAIL_LENGTH + 500)
        mock_post.return_value = make_response(400, text=huge_body)

        error, _logs = self._extract_expecting_error(self._client())

        message = str(error)
        self.assertNotIn(huge_body, message)
        self.assertIn("x" * MAX_DETAIL_LENGTH, message)
        self.assertIn("500 caracteres omitidos", message)

    @patch(_POST_TARGET)
    def test_final_error_is_logged_with_details(self, mock_post):
        mock_post.return_value = make_response(400, json_body={"error": "bad"})

        error, logs = self._extract_expecting_error(self._client())

        self.assertIn("ERROR", logs)
        self.assertIn('"error": "bad"', logs)
        self.assertIn(f"Intentos: 1/{MAX_ATTEMPTS}", str(error))


class TestAIClientRetries(AIClientCase):
    @patch(_POST_TARGET)
    def test_service_unavailable_is_retried_until_attempts_run_out(self, mock_post):
        mock_post.return_value = make_response(
            503, json_body=GEMINI_OVERLOADED_BODY, reason="Service Unavailable"
        )

        error, logs = self._extract_expecting_error(self._client(), "WARNING")

        self.assertEqual(mock_post.call_count, MAX_ATTEMPTS)
        self.assertEqual(
            [call.args[0] for call in self.mock_sleep.call_args_list],
            list(RETRY_DELAYS),
        )
        message = str(error)
        self.assertIn("503 Service Unavailable", message)
        self.assertIn("The model is overloaded", message)
        self.assertIn(f"Intentos: {MAX_ATTEMPTS}/{MAX_ATTEMPTS}", message)
        self.assertIn("se reintenta", logs)

    @patch(_POST_TARGET)
    def test_transient_error_followed_by_success_returns_data(self, mock_post):
        mock_post.side_effect = [
            make_response(503, json_body=GEMINI_OVERLOADED_BODY),
            gemini_response('{"confidence": 0.9}'),
        ]

        with self.assertLogs(_CLIENT_LOGGER, "WARNING") as logs:
            data = self._client().extract_invoice_data("some invoice text")

        self.assertEqual(data, {"confidence": 0.9})
        self.assertEqual(mock_post.call_count, 2)
        self.assertNotIn("ERROR", "\n".join(logs.output))

    @patch(_POST_TARGET)
    def test_invalid_json_content_is_retried(self, mock_post):
        mock_post.side_effect = [
            gemini_response("not valid json"),
            gemini_response('{"confidence": 0.9}'),
        ]

        with self.assertLogs(_CLIENT_LOGGER, "WARNING"):
            data = self._client().extract_invoice_data("some invoice text")

        self.assertEqual(data, {"confidence": 0.9})

    @patch(_POST_TARGET)
    def test_non_json_http_body_is_retried(self, mock_post):
        mock_post.side_effect = [
            make_response(200, text="<html>overloaded</html>"),
            gemini_response('{"confidence": 0.9}'),
        ]

        with self.assertLogs(_CLIENT_LOGGER, "WARNING"):
            data = self._client().extract_invoice_data("some invoice text")

        self.assertEqual(data, {"confidence": 0.9})

    @patch(_POST_TARGET)
    def test_client_errors_are_not_retried(self, mock_post):
        for status_code in (400, 401, 403, 404):
            with self.subTest(status_code=status_code):
                mock_post.reset_mock()
                mock_post.return_value = make_response(status_code, json_body={})

                self._extract_expecting_error(self._client())

                self.assertEqual(mock_post.call_count, 1)

    @patch(_POST_TARGET)
    def test_rate_limit_and_server_errors_are_retried(self, mock_post):
        for status_code in (429, 500, 502, 504):
            with self.subTest(status_code=status_code):
                mock_post.reset_mock()
                mock_post.return_value = make_response(status_code, json_body={})

                self._extract_expecting_error(self._client(), "WARNING")

                self.assertEqual(mock_post.call_count, MAX_ATTEMPTS)

    @patch(_POST_TARGET)
    def test_truncated_or_blocked_responses_are_not_retried(self, mock_post):
        cases = [
            ("gemini", gemini_response('{"confidence": 0.9, "lin', "MAX_TOKENS")),
            ("gemini", gemini_response("", "SAFETY")),
            ("openai", openai_response('{"confidence": 0.9, "lin', "length")),
        ]
        for provider, response in cases:
            with self.subTest(provider=provider, response=response.text):
                mock_post.reset_mock()
                mock_post.return_value = response

                self._extract_expecting_error(self._client(provider))

                self.assertEqual(mock_post.call_count, 1)

    @patch(_POST_TARGET)
    def test_connection_errors_are_retried(self, mock_post):
        mock_post.side_effect = [
            requests.exceptions.ConnectionError("connection reset"),
            gemini_response('{"confidence": 0.9}'),
        ]

        with self.assertLogs(_CLIENT_LOGGER, "WARNING"):
            data = self._client().extract_invoice_data("some invoice text")

        self.assertEqual(data, {"confidence": 0.9})

    @patch(_POST_TARGET)
    def test_timeouts_are_not_retried(self, mock_post):
        # Cada timeout ya consume REQUEST_TIMEOUT segundos del worker de Odoo.
        mock_post.side_effect = requests.exceptions.ConnectTimeout(
            "connection timed out"
        )

        error, _logs = self._extract_expecting_error(self._client())

        self.assertEqual(mock_post.call_count, 1)
        self.assertIn("connection timed out", str(error))
        self.assertIsInstance(error.__cause__, requests.exceptions.ConnectTimeout)

    @patch(_MONOTONIC_TARGET)
    @patch(_POST_TARGET)
    def test_no_retry_when_time_budget_is_exhausted(self, mock_post, mock_monotonic):
        # El primer intento tarda 55 s: un reintento podría superar limit_time_real.
        mock_monotonic.side_effect = [0, 55]
        mock_post.return_value = make_response(503, json_body=GEMINI_OVERLOADED_BODY)

        self._extract_expecting_error(self._client())

        self.assertEqual(mock_post.call_count, 1)
        self.mock_sleep.assert_not_called()


class TestAIClientDoesNotLeakApiKey(AIClientCase):
    API_KEY = "AQ.secret-gemini-key-123"

    @patch(_POST_TARGET)
    def test_gemini_sends_api_key_in_header_not_in_url(self, mock_post):
        mock_post.return_value = gemini_response('{"confidence": 0.9}')
        client = self._client(api_key=self.API_KEY)

        client.extract_invoice_data("some invoice text")

        args, kwargs = mock_post.call_args
        self.assertEqual(kwargs["headers"]["x-goog-api-key"], self.API_KEY)
        self.assertNotIn("params", kwargs)
        self.assertNotIn(self.API_KEY, args[0])

    @patch(_POST_TARGET)
    def test_transport_error_message_never_contains_api_key(self, mock_post):
        # Un error que incluya la URL con la key (como hacía Gemini) no debe exponerla.
        mock_post.side_effect = requests.exceptions.HTTPError(
            f"402 Client Error: Payment Required for url: https://example.com/?key={self.API_KEY}"
        )

        error, logs = self._extract_expecting_error(self._client(api_key=self.API_KEY))

        self.assertNotIn(self.API_KEY, str(error))
        self.assertIn("402 Client Error", str(error))
        self.assertNotIn(self.API_KEY, logs)

    @patch(_POST_TARGET)
    def test_provider_response_body_never_contains_api_key(self, mock_post):
        mock_post.return_value = make_response(
            400, json_body={"error": {"message": f"API key {self.API_KEY} not valid"}}
        )

        error, logs = self._extract_expecting_error(self._client(api_key=self.API_KEY))

        self.assertNotIn(self.API_KEY, str(error))
        self.assertIn("API key *** not valid", str(error))
        self.assertNotIn(self.API_KEY, logs)

    @patch(_POST_TARGET)
    def test_error_redaction_tolerates_missing_api_key(self, mock_post):
        mock_post.side_effect = requests.exceptions.Timeout("connection timed out")

        error, _logs = self._extract_expecting_error(self._client(api_key=None))

        self.assertIn("connection timed out", str(error))
