import json
import logging
from time import monotonic, sleep

import requests

_logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a specialized data extraction engine for vendor invoices.
The text below was extracted from a PDF vendor bill (page breaks are marked with
"--- PAGE n ---"). Extract ALL visible data and respond with EXCLUSIVELY valid JSON
(no markdown code blocks, no explanations, no text before or after) matching EXACTLY
this structure:

{
  "confidence": 0.95,
  "vendor": {
    "name": "Empresa Ejemplo S.L.",
    "vat": "B12345678",
    "email": "facturas@empresa.com",
    "phone": "+34 912 345 678",
    "country_code": "ES"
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
      "is_service": true,
      "subtotal": 500.00
    }
  ],
  "notes": "Pago por transferencia bancaria. IBAN: ES76..."
}

Rules:
- If a field is not legible or not present, use null. Never invent data.
- "confidence" (0.0-1.0) indicates the overall reliability of the extraction.
- Dates must always be in ISO 8601 format (YYYY-MM-DD).
- Amounts must always be numbers (float), never strings.
- "country_code" is the vendor's country as an ISO 3166-1 alpha-2 code (e.g. "ES",
  "US", "IE"), taken from the vendor's address or VAT number. Use null if it cannot be
  determined.
- "is_service" is true for services (subscriptions, software/SaaS, licenses, consulting,
  hosting, fees), false for physical goods, null if unclear.
- "tax_percent" is the tax rate printed on the invoice for that line (0.0 if no tax is
  charged).
- Respond ONLY with the JSON object, nothing else.
"""

PROVIDER_DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-haiku-20241022",
    "gemini": "gemini-flash-lite-latest",
    "deepseek": "deepseek-chat",
}

PROVIDER_ENDPOINTS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "anthropic": "https://api.anthropic.com/v1/messages",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
    "deepseek": "https://api.deepseek.com/v1/chat/completions",
}

REQUEST_TIMEOUT = 60

# Esperas, en segundos, antes de cada reintento: hay tantos reintentos como esperas.
RETRY_DELAYS = (2, 4)
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1

# Odoo mata el worker HTTP al superar limit_time_real (120 s por defecto). Solo se
# reintenta si queda margen para una petición completa (REQUEST_TIMEOUT) sin
# superar esta duración total.
MAX_TOTAL_DURATION = 110

# Errores HTTP transitorios: el proveedor está saturado o limitando peticiones.
RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})

# Motivos de fin de respuesta que se repetirían igual al reintentar: la respuesta
# se cortó por límite de tokens o el proveedor la bloqueó.
DETERMINISTIC_FINISH_REASONS = frozenset(
    {
        # Gemini (finishReason y promptFeedback.blockReason)
        "MAX_TOKENS",
        "SAFETY",
        "RECITATION",
        "LANGUAGE",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "IMAGE_SAFETY",
        # OpenAI y DeepSeek
        "length",
        "content_filter",
        # Anthropic
        "max_tokens",
        "refusal",
    }
)

# Límite de caracteres de cada detalle del error, para que una respuesta enorme
# no se lleve por delante la ventana de error ni el campo ai_error_message.
MAX_DETAIL_LENGTH = 10000


class AIProviderError(Exception):
    """Fallo al obtener los datos de la factura del proveedor de IA.

    No hereda de ``UserError`` a propósito: Odoo muestra los ``UserError`` en un
    aviso simple, sin detalles, mientras que cualquier otra excepción abre la
    ventana de error con el traceback completo y el botón para copiarlo, y queda
    registrada con su traceback en el log del servidor. Es lo que hace falta para
    auditar los fallos del proveedor.

    El mensaje incluye un resumen y los detalles técnicos (estado HTTP, respuesta
    del proveedor, contenido devuelto...). ``retryable`` indica si el fallo es
    transitorio y tiene sentido reintentar.
    """

    def __init__(self, summary, details=(), retryable=False):
        self.summary = summary
        self.details = list(details)
        self.retryable = retryable
        super().__init__(self._format_message())

    def add_detail(self, label, value):
        self.details.append((label, value))
        self.args = (self._format_message(),)

    def _format_message(self):
        lines = []
        for label, value in self.details:
            if value is None or value == "":
                continue
            value = str(value)
            if "\n" in value:
                lines.append(f"{label}:\n{value}")
            else:
                lines.append(f"{label}: {value}")
        if not lines:
            return self.summary
        return self.summary + "\n\n" + "\n".join(lines)


class AIInvoiceClient:
    """Cliente que envía el texto de una factura a un proveedor de IA y devuelve
    datos estructurados.
    """

    def __init__(self, env, provider: str, api_key: str, model: str = None):
        if provider not in PROVIDER_ENDPOINTS:
            raise ValueError(f"Proveedor de IA no soportado: {provider}")
        # Needed to translate error messages into the user's language.
        self.env = env
        self.provider = provider
        self.api_key = api_key
        self.model = model or PROVIDER_DEFAULT_MODELS[provider]

    def extract_invoice_data(self, pdf_text: str) -> dict:
        """Envía el texto del PDF a la IA y devuelve un dict estructurado con
        los datos de la factura.

        Los fallos transitorios (proveedor saturado, error de conexión, respuesta
        ilegible) se reintentan hasta ``MAX_ATTEMPTS`` veces. Si no se resuelven,
        lanza ``AIProviderError`` con todos los detalles del último intento.
        """
        started_at = monotonic()
        attempt = 1
        while True:
            try:
                return self._extract_invoice_data_once(pdf_text)
            except AIProviderError as error:
                delay = self._get_retry_delay(error, attempt, started_at)
                if delay is None:
                    error.add_detail(
                        self.env._("Intentos"), f"{attempt}/{MAX_ATTEMPTS}"
                    )
                    _logger.error(
                        "Error del proveedor de IA %s:\n%s", self.provider, error
                    )
                    raise
                _logger.warning(
                    "Intento %s/%s con el proveedor de IA %s fallido, "
                    "se reintenta en %s s: %s",
                    attempt,
                    MAX_ATTEMPTS,
                    self.provider,
                    delay,
                    error.summary,
                )
                sleep(delay)
                attempt += 1

    def _get_retry_delay(self, error, attempt, started_at):
        """Devuelve los segundos que esperar antes de reintentar, o ``None`` si
        no se debe reintentar.
        """
        if not error.retryable or attempt >= MAX_ATTEMPTS:
            return None
        delay = RETRY_DELAYS[attempt - 1]
        elapsed = monotonic() - started_at
        if elapsed + delay + REQUEST_TIMEOUT > MAX_TOTAL_DURATION:
            return None
        return delay

    def _extract_invoice_data_once(self, pdf_text: str) -> dict:
        """Hace un único intento de extracción."""
        payload = self._call_provider(pdf_text)
        content, finish_reason = self._extract_content(payload)
        retryable = finish_reason not in DETERMINISTIC_FINISH_REASONS
        finish_detail = (self.env._("Motivo de fin de respuesta"), finish_reason)
        if not content:
            raise self._build_error(
                self.env._(
                    "El proveedor de IA (%(provider)s) no devolvió ningún contenido.",
                    provider=self.provider,
                ),
                [
                    finish_detail,
                    (
                        self.env._("Respuesta del proveedor"),
                        json.dumps(payload, indent=2, ensure_ascii=False),
                    ),
                ],
                retryable=retryable,
            )
        return self._parse_response(content, finish_detail, retryable)

    def _redact_api_key(self, text: str) -> str:
        """Oculta la API key en ``text``.

        Los errores incluyen la URL de la petición y la respuesta del proveedor, y
        acaban en la pantalla del usuario, en ``ai_error_message`` (base de datos)
        y en el log. Aunque ningún proveedor envía ya la key en la URL, se filtra
        igualmente por si algún proveedor la devuelve en el error.
        """
        if not self.api_key:
            return text
        return text.replace(self.api_key, "***")

    def _build_error(self, summary, details=(), retryable=False) -> AIProviderError:
        """Construye un ``AIProviderError`` con el proveedor y el modelo, y con la
        API key oculta y los detalles demasiado largos recortados.
        """
        all_details = [
            (self.env._("Proveedor"), self.provider),
            (self.env._("Modelo"), self.model),
            *details,
        ]
        return AIProviderError(
            self._redact_api_key(summary),
            [(label, self._sanitize_detail(value)) for label, value in all_details],
            retryable=retryable,
        )

    def _sanitize_detail(self, value):
        if value is None:
            return None
        text = self._redact_api_key(str(value))
        if len(text) > MAX_DETAIL_LENGTH:
            omitted = len(text) - MAX_DETAIL_LENGTH
            text = (
                text[:MAX_DETAIL_LENGTH]
                + "\n"
                + self.env._("[… %(count)s caracteres omitidos]", count=omitted)
            )
        return text

    def _call_provider(self, pdf_text: str) -> dict:
        """Despacha la llamada HTTP al proveedor de IA configurado y devuelve su
        respuesta decodificada.
        """
        handlers = {
            "openai": self._call_openai_compatible,
            "deepseek": self._call_openai_compatible,
            "anthropic": self._call_anthropic,
            "gemini": self._call_gemini,
        }
        return handlers[self.provider](pdf_text)

    def _post_json(self, url: str, headers: dict, body: dict) -> dict:
        """Hace la petición POST y devuelve el JSON de la respuesta, lanzando
        ``AIProviderError`` con el estado HTTP y el cuerpo de la respuesta si falla.
        """
        url_detail = ("URL", url)
        try:
            response = requests.post(
                url, headers=headers, json=body, timeout=REQUEST_TIMEOUT
            )
        except requests.exceptions.RequestException as exc:
            raise self._build_error(
                self.env._(
                    "No se pudo contactar con el proveedor de IA (%(provider)s): "
                    "%(error)s",
                    provider=self.provider,
                    error=exc,
                ),
                [url_detail],
                retryable=self._is_retryable_transport_error(exc),
            ) from exc

        status_detail = (
            self.env._("Estado HTTP"),
            f"{response.status_code} {response.reason or ''}".strip(),
        )
        if not response.ok:
            raise self._build_error(
                self.env._(
                    "El proveedor de IA (%(provider)s) respondió con el error HTTP "
                    "%(status)s.",
                    provider=self.provider,
                    status=response.status_code,
                ),
                [
                    url_detail,
                    status_detail,
                    (
                        self.env._("Respuesta del proveedor"),
                        self._format_response_body(response),
                    ),
                ],
                retryable=response.status_code in RETRYABLE_STATUS_CODES,
            )

        try:
            return response.json()
        except ValueError as exc:
            # Con el proveedor saturado, a veces responde con una página HTML de
            # error en lugar del JSON de su API.
            raise self._build_error(
                self.env._(
                    "El proveedor de IA (%(provider)s) devolvió una respuesta HTTP "
                    "que no es JSON.",
                    provider=self.provider,
                ),
                [
                    url_detail,
                    status_detail,
                    (self.env._("Respuesta del proveedor"), response.text),
                ],
                retryable=True,
            ) from exc

    @staticmethod
    def _is_retryable_transport_error(exc) -> bool:
        """Los errores de conexión se reintentan; los timeouts no, porque cada
        uno ya consume REQUEST_TIMEOUT segundos del tiempo del worker.
        """
        return isinstance(exc, requests.exceptions.ConnectionError) and not isinstance(
            exc, requests.exceptions.Timeout
        )

    @staticmethod
    def _format_response_body(response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text
        return json.dumps(payload, indent=2, ensure_ascii=False)

    def _call_openai_compatible(self, pdf_text: str) -> dict:
        """Llama a la API de OpenAI o DeepSeek (comparten el mismo formato de
        petición).
        """
        return self._post_json(
            PROVIDER_ENDPOINTS[self.provider],
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            body={
                "model": self.model,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": pdf_text},
                ],
                "temperature": 0,
                # El modo JSON exige que los mensajes mencionen «JSON», cosa que
                # hace SYSTEM_PROMPT.
                "response_format": {"type": "json_object"},
            },
        )

    def _call_anthropic(self, pdf_text: str) -> dict:
        """Llama a la API de Anthropic (Messages API)."""
        return self._post_json(
            PROVIDER_ENDPOINTS["anthropic"],
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            body={
                "model": self.model,
                "max_tokens": 4096,
                "system": SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": pdf_text}],
            },
        )

    def _call_gemini(self, pdf_text: str) -> dict:
        """Llama a la API de Google Gemini."""
        return self._post_json(
            PROVIDER_ENDPOINTS["gemini"].format(model=self.model),
            headers={
                "x-goog-api-key": self.api_key,
                "Content-Type": "application/json",
            },
            body={
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": pdf_text}]}],
                "generationConfig": {
                    "temperature": 0,
                    "responseMimeType": "application/json",
                },
            },
        )

    def _extract_content(self, payload) -> tuple:
        """Devuelve ``(texto, motivo de fin)`` de la respuesta del proveedor. El
        texto es ``None`` si la respuesta no trae contenido.
        """
        if not isinstance(payload, dict):
            return None, None
        extractors = {
            "openai": self._extract_openai_content,
            "deepseek": self._extract_openai_content,
            "anthropic": self._extract_anthropic_content,
            "gemini": self._extract_gemini_content,
        }
        return extractors[self.provider](payload)

    @staticmethod
    def _extract_openai_content(payload: dict) -> tuple:
        choices = payload.get("choices") or []
        if not choices:
            return None, None
        choice = choices[0]
        return (choice.get("message") or {}).get("content"), choice.get("finish_reason")

    @staticmethod
    def _extract_anthropic_content(payload: dict) -> tuple:
        blocks = payload.get("content") or []
        text = "".join(
            block.get("text", "") for block in blocks if block.get("type") == "text"
        )
        return text or None, payload.get("stop_reason")

    @staticmethod
    def _extract_gemini_content(payload: dict) -> tuple:
        candidates = payload.get("candidates") or []
        if not candidates:
            # Gemini no genera candidatos cuando bloquea la petición.
            return None, (payload.get("promptFeedback") or {}).get("blockReason")
        candidate = candidates[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        # Los modelos con razonamiento pueden devolver partes de pensamiento
        # además de la respuesta.
        text = "".join(
            part.get("text", "") for part in parts if not part.get("thought")
        )
        return text or None, candidate.get("finishReason")

    def _parse_response(self, raw_content: str, finish_detail, retryable) -> dict:
        """Parsea el contenido devuelto por la IA como un objeto JSON, lanzando
        ``AIProviderError`` con el contenido original si no lo es.
        """
        cleaned = raw_content.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:]
            cleaned = cleaned.strip()

        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise self._build_invalid_json_error(
                raw_content, str(exc), finish_detail, retryable
            ) from exc
        if not isinstance(data, dict):
            raise self._build_invalid_json_error(
                raw_content,
                self.env._(
                    "se esperaba un objeto JSON y se recibió %(type)s",
                    type=type(data).__name__,
                ),
                finish_detail,
                retryable,
            )
        return data

    def _build_invalid_json_error(
        self, raw_content, parse_error, finish_detail, retryable
    ) -> AIProviderError:
        return self._build_error(
            self.env._(
                "El proveedor de IA (%(provider)s) devolvió una respuesta que no es "
                "JSON válido.",
                provider=self.provider,
            ),
            [
                finish_detail,
                (self.env._("Error de análisis"), parse_error),
                (self.env._("Contenido devuelto"), raw_content),
            ],
            retryable=retryable,
        )


def get_ai_client(
    env, provider: str, api_key: str, model: str = None
) -> AIInvoiceClient:
    """Factoría que devuelve un AIInvoiceClient configurado para el proveedor
    indicado.
    """
    return AIInvoiceClient(env=env, provider=provider, api_key=api_key, model=model)
