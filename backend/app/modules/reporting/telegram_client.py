import logging

import httpx

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE_URL = "https://api.telegram.org"
TELEGRAM_MAX_MESSAGE_LENGTH = 4000


class TelegramDeliveryError(Exception):
    """Safe outbound Telegram error that never exposes the bot token."""


def _sanitize_error_text(raw: str, token: str | None) -> str:
    if not token:
        return raw
    return raw.replace(token, "[REDACTED]")


def _split_message(text: str, max_length: int = TELEGRAM_MAX_MESSAGE_LENGTH) -> list[str]:
    if len(text) <= max_length:
        return [text]

    chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in text.splitlines(keepends=True):
        if len(line) > max_length:
            if current_lines:
                chunks.append("".join(current_lines).rstrip())
                current_lines = []
                current_len = 0
            for start in range(0, len(line), max_length):
                chunks.append(line[start : start + max_length])
            continue

        if current_len + len(line) > max_length and current_lines:
            chunks.append("".join(current_lines).rstrip())
            current_lines = [line]
            current_len = len(line)
        else:
            current_lines.append(line)
            current_len += len(line)

    if current_lines:
        chunks.append("".join(current_lines).rstrip())

    return chunks


class TelegramClient:
    """Strictly outbound HTTP client for Telegram Bot API sendMessage (no webhooks/polling)."""

    def __init__(
        self,
        *,
        bot_token: str | None,
        chat_id: str | None,
        timeout_seconds: float = 10.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._bot_token = (bot_token or "").strip() or None
        self._chat_id = (chat_id or "").strip() or None
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    @property
    def is_configured(self) -> bool:
        return bool(self._bot_token and self._chat_id)

    async def send_message(self, text: str, *, parse_mode: str = "HTML") -> str:
        """Send one or more outbound HTML messages and return the Telegram message_id."""
        if not self.is_configured:
            raise TelegramDeliveryError(
                "Telegram no está configurado (faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID)."
            )

        assert self._bot_token is not None
        assert self._chat_id is not None

        url = f"{TELEGRAM_API_BASE_URL}/bot{self._bot_token}/sendMessage"
        chunks = _split_message(text)
        last_message_id = ""

        async def _post_chunks(client: httpx.AsyncClient) -> str:
            msg_id = ""
            for chunk in chunks:
                payload = {
                    "chat_id": self._chat_id,
                    "text": chunk,
                    "parse_mode": parse_mode,
                    "disable_web_page_preview": True,
                }
                try:
                    response = await client.post(url, json=payload)
                except httpx.TimeoutException as exc:
                    logger.warning("Outbound Telegram sendMessage timed out.")
                    raise TelegramDeliveryError(
                        "Tiempo de espera agotado al conectar con Telegram."
                    ) from exc
                except httpx.HTTPError as exc:
                    safe_detail = _sanitize_error_text(str(exc), self._bot_token)
                    logger.warning(
                        "Outbound Telegram HTTP error (%s): %s",
                        type(exc).__name__,
                        safe_detail,
                    )
                    raise TelegramDeliveryError(
                        f"Error de red al enviar mensaje a Telegram ({type(exc).__name__})."
                    ) from exc

                if response.status_code != 200:
                    safe_body = _sanitize_error_text(response.text[:300], self._bot_token)
                    logger.warning(
                        "Telegram sendMessage returned HTTP %s: %s",
                        response.status_code,
                        safe_body,
                    )
                    raise TelegramDeliveryError(
                        f"Telegram respondió con código HTTP {response.status_code}."
                    )

                try:
                    body = response.json()
                except ValueError as exc:
                    raise TelegramDeliveryError(
                        "Respuesta JSON inválida de la API de Telegram."
                    ) from exc

                if not body.get("ok"):
                    description = _sanitize_error_text(
                        str(body.get("description") or "error desconocido"),
                        self._bot_token,
                    )
                    raise TelegramDeliveryError(f"Telegram rechazó el envío: {description}")

                result_obj = body.get("result") or {}
                raw_id = result_obj.get("message_id")
                msg_id = str(raw_id) if raw_id is not None else msg_id
            return msg_id

        if self._http_client is not None:
            last_message_id = await _post_chunks(self._http_client)
        else:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                last_message_id = await _post_chunks(client)

        return last_message_id
