import logging
import re
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE_URL = "https://api.telegram.org"
TELEGRAM_MAX_MESSAGE_LENGTH = 4000

_OPEN_TAG_RE = re.compile(r"^<([a-zA-Z][a-zA-Z0-9-]*)(?:\s[^>]*)?>$")
_CLOSE_TAG_RE = re.compile(r"^</([a-zA-Z][a-zA-Z0-9-]*)\s*>$")
_ENTITY_RE = re.compile(r"&(?:#[0-9]+|#[xX][0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]*);")
_PLAIN_TOKEN_RE = re.compile(r"\n|[^\S\n]+|[^\s<&]+")
_VOID_TAGS: frozenset[str] = frozenset({"br", "hr", "img"})


@dataclass(frozen=True)
class _HtmlToken:
    kind: str
    raw: str
    tag_name: str = ""


class TelegramDeliveryError(Exception):
    """Safe outbound Telegram error that never exposes the bot token."""


def _sanitize_error_text(raw: str, token: str | None) -> str:
    if not token:
        return raw
    return raw.replace(token, "[REDACTED]")


def _split_plain_message(text: str, max_length: int) -> list[str]:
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


def _tokenize_html(text: str) -> list[_HtmlToken]:
    tokens: list[_HtmlToken] = []
    idx = 0
    length = len(text)

    while idx < length:
        ch = text[idx]
        if ch == "<":
            end = text.find(">", idx + 1)
            if end != -1:
                raw_tag = text[idx : end + 1]
                close_match = _CLOSE_TAG_RE.match(raw_tag)
                if close_match is not None:
                    tokens.append(
                        _HtmlToken("CLOSE_TAG", raw_tag, close_match.group(1).lower())
                    )
                    idx = end + 1
                    continue
                if raw_tag.endswith("/>"):
                    tokens.append(_HtmlToken("VOID_TAG", raw_tag))
                    idx = end + 1
                    continue
                open_match = _OPEN_TAG_RE.match(raw_tag)
                if open_match is not None:
                    tag_name = open_match.group(1).lower()
                    kind = "VOID_TAG" if tag_name in _VOID_TAGS else "OPEN_TAG"
                    tokens.append(_HtmlToken(kind, raw_tag, tag_name))
                    idx = end + 1
                    continue
            tokens.append(_HtmlToken("WORD", "<"))
            idx += 1
            continue

        if ch == "&":
            ent_match = _ENTITY_RE.match(text, idx)
            if ent_match is not None:
                tokens.append(_HtmlToken("ENTITY", ent_match.group(0)))
                idx = ent_match.end()
                continue
            tokens.append(_HtmlToken("WORD", "&"))
            idx += 1
            continue

        plain_match = _PLAIN_TOKEN_RE.match(text, idx)
        if plain_match is not None:
            piece = plain_match.group(0)
            if piece == "\n":
                tokens.append(_HtmlToken("NEWLINE", piece))
            elif piece[0].isspace():
                tokens.append(_HtmlToken("SPACE", piece))
            else:
                tokens.append(_HtmlToken("WORD", piece))
            idx = plain_match.end()
        else:
            tokens.append(_HtmlToken("WORD", ch))
            idx += 1

    return tokens


def _closing_cost(stack: list[tuple[str, str]]) -> int:
    return sum(len(name) + 3 for name, _raw in stack)


def _reopen_cost(stack: list[tuple[str, str]]) -> int:
    return sum(len(raw) for _name, raw in stack)


def _pop_matching_tag(stack: list[tuple[str, str]], tag_name: str) -> bool:
    for idx in range(len(stack) - 1, -1, -1):
        if stack[idx][0] == tag_name:
            stack.pop(idx)
            return True
    return False


def _split_html_message(text: str, max_length: int) -> list[str]:
    tokens = _tokenize_html(text)
    lines: list[list[_HtmlToken]] = []
    current_line: list[_HtmlToken] = []
    for tok in tokens:
        current_line.append(tok)
        if tok.kind == "NEWLINE":
            lines.append(current_line)
            current_line = []
    if current_line:
        lines.append(current_line)

    chunks: list[str] = []
    open_stack: list[tuple[str, str]] = []
    buf: list[str] = []
    buf_len = 0
    materialized = False

    def _materialize() -> None:
        nonlocal buf, buf_len, materialized
        if not materialized:
            buf = [raw for _name, raw in open_stack]
            buf_len = sum(len(part) for part in buf)
            materialized = True

    def _flush_chunk() -> None:
        nonlocal buf, buf_len, materialized
        if not materialized:
            return
        in_pre = any(name == "pre" for name, _raw in open_stack)
        if not in_pre:
            while buf and buf[-1] == "\n":
                buf.pop()
                buf_len -= 1
        closing_suffix = "".join(f"</{name}>" for name, _raw in reversed(open_stack))
        chunks.append("".join(buf) + closing_suffix)
        buf = []
        buf_len = 0
        materialized = False

    def _line_fits(line_tokens: list[_HtmlToken]) -> bool:
        sim_len = buf_len if materialized else _reopen_cost(open_stack)
        sim_stack = list(open_stack)
        for tok in line_tokens:
            if tok.kind == "OPEN_TAG":
                sim_len += len(tok.raw)
                sim_stack.append((tok.tag_name, tok.raw))
            elif tok.kind == "CLOSE_TAG":
                sim_len += len(tok.raw)
                _pop_matching_tag(sim_stack, tok.tag_name)
            else:
                sim_len += len(tok.raw)
            if sim_len + _closing_cost(sim_stack) > max_length:
                return False
        return True

    def _append_text_piece(raw: str, *, sliceable: bool) -> None:
        nonlocal buf_len
        remaining = raw
        while remaining:
            eff_len = buf_len if materialized else _reopen_cost(open_stack)
            avail = max_length - eff_len - _closing_cost(open_stack)
            if len(remaining) <= avail:
                _materialize()
                buf.append(remaining)
                buf_len += len(remaining)
                return
            if materialized:
                _flush_chunk()
                continue
            if not sliceable or avail <= 0:
                step = max(1, avail) if sliceable else len(remaining)
            else:
                step = avail
            piece = remaining[:step]
            _materialize()
            buf.append(piece)
            buf_len += len(piece)
            remaining = remaining[step:]
            if remaining:
                _flush_chunk()

    def _append_token(tok: _HtmlToken) -> None:
        nonlocal buf_len, open_stack
        if tok.kind == "OPEN_TAG":
            if not materialized:
                open_stack.append((tok.tag_name, tok.raw))
                return
            projected_close = _closing_cost(open_stack) + len(tok.tag_name) + 3
            if buf_len + len(tok.raw) + projected_close + 1 > max_length:
                _flush_chunk()
                open_stack.append((tok.tag_name, tok.raw))
                return
            buf.append(tok.raw)
            buf_len += len(tok.raw)
            open_stack.append((tok.tag_name, tok.raw))
            return

        if tok.kind == "CLOSE_TAG":
            if not materialized:
                _pop_matching_tag(open_stack, tok.tag_name)
                return
            after_stack = list(open_stack)
            matched = _pop_matching_tag(after_stack, tok.tag_name)
            if not matched:
                return
            if buf_len + len(tok.raw) + _closing_cost(after_stack) <= max_length:
                buf.append(tok.raw)
                buf_len += len(tok.raw)
                open_stack = after_stack
            else:
                _flush_chunk()
                open_stack = after_stack
            return

        if tok.kind == "NEWLINE":
            in_pre = any(name == "pre" for name, _raw in open_stack)
            if not materialized and not in_pre:
                return
            _append_text_piece(tok.raw, sliceable=False)
            return

        if tok.kind in {"ENTITY", "VOID_TAG"}:
            _append_text_piece(tok.raw, sliceable=False)
            return

        _append_text_piece(tok.raw, sliceable=True)

    for line_tokens in lines:
        if materialized and not _line_fits(line_tokens):
            _flush_chunk()
        for tok in line_tokens:
            _append_token(tok)

    _flush_chunk()
    return chunks or [text]


def _split_message(
    text: str,
    max_length: int = TELEGRAM_MAX_MESSAGE_LENGTH,
    *,
    parse_mode: str = "HTML",
) -> list[str]:
    if len(text) <= max_length:
        return [text]
    if (parse_mode or "").strip().upper() == "HTML":
        return _split_html_message(text, max_length)
    return _split_plain_message(text, max_length)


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
        chunks = _split_message(text, parse_mode=parse_mode)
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
