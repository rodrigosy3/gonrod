from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from fastmcp import Context, FastMCP
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    ConflictError,
    NotFoundError,
    ValidationAppError,
)
from app.mcp_server.confirmation import (
    confirm_pending_action,
    discard_pending_action,
    register_action_handler,
    request_or_execute_confirmed_action,
)
from app.mcp_server.server import (
    ALL_STAFF_ROLES,
    CASH_OPERATOR_ROLES,
    MANAGER_ROLES,
    get_mcp_clock,
    get_mcp_ws_manager,
    mcp_tool_guard,
    open_mcp_session,
    require_mcp_roles,
)
from app.mcp_server.tools_read import parse_optional_business_date, parse_positive_money
from app.modules.auth.schemas import CurrentUserDTO
from app.modules.billing_reminders.schemas import InvoiceReminderCreateRequest
from app.modules.billing_reminders.service import BillingReminderService
from app.modules.cash.repository import CashRepository
from app.modules.cash.schemas import ExpenseCreateRequest
from app.modules.cash.service import CashService
from app.modules.catalog.schemas import (
    TWO_PLACES,
    CatalogResponse,
    IngredientResponse,
    ProductResponse,
    VariantResponse,
)
from app.modules.catalog.service import CatalogService
from app.modules.inventory.schemas import (
    BoxMovementCreateRequest,
    DoughBatchCreateRequest,
    IngredientMoldsRequest,
    IngredientReconcileRequest,
    WasteLogCreateRequest,
)
from app.modules.inventory.service import CHEESE_INGREDIENT_NAME, InventoryService
from app.modules.lookup.service import LookupService
from app.modules.orders.schemas import (
    CustomBaseIngredientInput,
    ExtraIngredientInput,
    OrderCancelRequest,
    OrderCreateRequest,
    OrderItemCreateInput,
    OrderOperationalStatusUpdateRequest,
    OrderSummaryResponse,
    PaymentCreateInput,
    PizzaUnitDispositionInput,
)
from app.modules.orders.service import PIZZA_CATEGORIES, OrderService
from app.modules.store.service import StoreService

ZERO = Decimal("0.00")

ACTION_CREATE_ORDER = "CREATE_ORDER"
ACTION_CANCEL_ORDER = "CANCEL_ORDER"
ACTION_RECONCILE_YAPE = "RECONCILE_YAPE_PAYMENT"
ACTION_REGISTER_EXPENSE = "REGISTER_EXPENSE"
ACTION_REGISTER_DOUGH_BATCH = "REGISTER_DOUGH_BATCH"
ACTION_REGISTER_CHEESE_MOLDS = "REGISTER_CHEESE_MOLDS"
ACTION_RECONCILE_INGREDIENT = "RECONCILE_INGREDIENT_WEIGHT"
ACTION_REGISTER_BOX_MOVEMENT = "REGISTER_BOX_MOVEMENT"
ACTION_REGISTER_WASTE_LOG = "REGISTER_WASTE_LOG"
ACTION_SCHEDULE_REMINDER = "SCHEDULE_INVOICE_REMINDER"
ACTION_UPDATE_OPERATIONAL_STATUS = "UPDATE_ORDER_OPERATIONAL_STATUS"

SIZE_ALIASES: dict[str, str] = {
    "PERSONAL": "PERSONAL",
    "MEDIUM": "MEDIUM",
    "MEDIANA": "MEDIUM",
    "MEDIANO": "MEDIUM",
    "FAMILIAR": "FAMILIAR",
}
SIZE_SPANISH: dict[str, str] = {
    "PERSONAL": "Personal",
    "MEDIUM": "Mediana",
    "FAMILIAR": "Familiar",
}
ORDER_TYPE_ALIASES: dict[str, str] = {
    "DINE_IN": "DINE_IN",
    "MESA": "DINE_IN",
    "TAKEOUT": "TAKEOUT",
    "LLEVAR": "TAKEOUT",
    "PARA_LLEVAR": "TAKEOUT",
    "PICKUP": "PICKUP",
    "RECOJO": "PICKUP",
    "INTERNAL_CONSUMPTION": "INTERNAL_CONSUMPTION",
    "CONSUMO_INTERNO": "INTERNAL_CONSUMPTION",
}
ORDER_TYPE_SPANISH: dict[str, str] = {
    "DINE_IN": "En mesa",
    "TAKEOUT": "Para llevar",
    "PICKUP": "Recojo",
    "INTERNAL_CONSUMPTION": "Consumo interno",
}
STOP_WORDS: frozenset[str] = frozenset(
    {
        "pizza",
        "pizzas",
        "de",
        "del",
        "la",
        "el",
        "las",
        "los",
        "un",
        "una",
        "con",
        "sin",
        "y",
        "para",
        "por",
        "x",
    }
)


def _normalize_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value)
    without_accents = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^a-zA-Z0-9]+", " ", without_accents).lower()
    return " ".join(cleaned.split())


def _normalize_size_code(raw_size: str) -> str:
    key = _normalize_text(raw_size).upper().replace(" ", "_")
    resolved = SIZE_ALIASES.get(key)
    if resolved is None:
        raise ValidationAppError(
            f"Tamaño '{raw_size}' no válido. Use PERSONAL, MEDIUM o FAMILIAR."
        )
    return resolved


def _normalize_order_type(raw_order_type: str) -> str:
    key = _normalize_text(raw_order_type).upper().replace(" ", "_")
    resolved = ORDER_TYPE_ALIASES.get(key)
    if resolved is None:
        raise ValidationAppError(
            f"Tipo de pedido '{raw_order_type}' no válido. "
            "Use DINE_IN, TAKEOUT, PICKUP o INTERNAL_CONSUMPTION."
        )
    return resolved


def _parse_uuid(raw_id: str, *, field_name: str) -> UUID:
    try:
        return UUID(str(raw_id).strip())
    except (ValueError, TypeError) as exc:
        raise ValidationAppError(f"{field_name} debe ser un UUID válido.") from exc


def _parse_non_negative_money(raw_amount: str | None, *, field_name: str) -> Decimal:
    if raw_amount is None or not str(raw_amount).strip():
        return ZERO
    cleaned = str(raw_amount).strip()
    try:
        val = Decimal(cleaned)
    except (InvalidOperation, ValueError) as exc:
        raise ValidationAppError(f"{field_name} debe ser un monto decimal válido.") from exc
    if not val.is_finite() or val < ZERO:
        raise ValidationAppError(f"{field_name} no puede ser negativo.")
    quantized = val.quantize(TWO_PLACES)
    if quantized != val and (val * 100) % 1 != 0:
        raise ValidationAppError(f"{field_name} admite como máximo 2 decimales.")
    return quantized


# ---------------------------------------------------------------------------
# Section 3.2: Exact-unique vs partial/ambiguous matching for READY/DELIVERED
# ---------------------------------------------------------------------------


def _item_search_tokens(item: Any) -> set[str]:
    tokens = set(_normalize_text(item.item_name_snapshot).split())
    if item.size_code == "PERSONAL":
        tokens.add("personal")
    elif item.size_code == "MEDIUM":
        tokens.update({"medium", "mediana", "mediano"})
    elif item.size_code == "FAMILIAR":
        tokens.add("familiar")
    for ing in item.ingredients:
        tokens.update(_normalize_text(ing.ingredient_name).split())
    if item.extra_cheese_qty > 0:
        tokens.update({"extra", "queso"})
    return tokens


def _parse_mention(raw_mention: str) -> tuple[int | None, list[str]]:
    norm = _normalize_text(raw_mention)
    raw_tokens = norm.split()
    qty: int | None = None
    words: list[str] = []
    for idx, tok in enumerate(raw_tokens):
        if idx == 0 and tok.isdigit():
            qty = int(tok)
            continue
        if idx == 0 and len(tok) > 1 and tok.endswith("x") and tok[:-1].isdigit():
            qty = int(tok[:-1])
            continue
        if tok in STOP_WORDS:
            continue
        words.append(tok)
    return qty, words


def _find_exact_item_assignment(
    mentions: list[tuple[int | None, list[str]]],
    order_items: list[Any],
    *,
    has_explicit_order_number: bool,
) -> bool:
    if len(mentions) != len(order_items):
        return False

    used = [False] * len(order_items)

    def _backtrack(m_idx: int) -> bool:
        if m_idx == len(mentions):
            return True
        m_qty, m_words = mentions[m_idx]
        if not m_words:
            return False
        for i_idx, oi in enumerate(order_items):
            if used[i_idx]:
                continue
            oi_tokens = _item_search_tokens(oi)
            if not all(w in oi_tokens for w in m_words):
                continue
            qty_ok = (
                m_qty == oi.quantity
                if m_qty is not None
                else (oi.quantity == 1 or has_explicit_order_number)
            )
            if not qty_ok:
                continue
            used[i_idx] = True
            if _backtrack(m_idx + 1):
                return True
            used[i_idx] = False
        return False

    return _backtrack(0)


def _has_partial_item_match(
    mentions: list[tuple[int | None, list[str]]],
    order_items: list[Any],
) -> bool:
    for _m_qty, m_words in mentions:
        if not m_words:
            continue
        for oi in order_items:
            oi_tokens = _item_search_tokens(oi)
            if all(w in oi_tokens for w in m_words):
                return True
    return False


def classify_active_order_match(
    order: OrderSummaryResponse,
    *,
    order_number: int | None,
    customer_name: str | None,
    order_type: str | None,
    parsed_mentions: list[tuple[int | None, list[str]]],
) -> str:
    """Classify an active order as 'EXACT', 'PARTIAL', or 'NONE'."""
    if order_number is not None and order.order_number != order_number:
        return "NONE"

    type_exact = True
    if order_type is not None:
        type_exact = order.order_type == order_type

    name_exact = True
    name_partial = False
    if customer_name is not None:
        q_norm = _normalize_text(customer_name)
        q_tokens = q_norm.split()
        o_norm = _normalize_text(order.customer_name or "")
        o_tokens = set(o_norm.split())
        name_exact = bool(q_tokens) and bool(o_tokens) and all(t in o_tokens for t in q_tokens)
        name_partial = bool(q_tokens) and bool(o_norm) and (
            q_norm in o_norm or any(t in o_tokens for t in q_tokens)
        )

    items_exact = True
    items_partial = False
    if parsed_mentions:
        items_exact = _find_exact_item_assignment(
            parsed_mentions,
            order.items,
            has_explicit_order_number=order_number is not None,
        )
        items_partial = items_exact or _has_partial_item_match(parsed_mentions, order.items)

    if type_exact and name_exact and items_exact:
        return "EXACT"

    if order_number is not None and order.order_number == order_number:
        return "PARTIAL"

    if order_type is not None and not type_exact and not (name_exact or items_partial):
        return "NONE"

    if (customer_name is not None and name_partial) or (parsed_mentions and items_partial):
        return "PARTIAL"

    return "NONE"


def _format_candidate_order(idx: int, order: OrderSummaryResponse) -> dict[str, Any]:
    items_desc = ", ".join(f"{oi.quantity}x {oi.item_name_snapshot}" for oi in order.items)
    customer_label = order.customer_name or "Sin nombre"
    type_label = ORDER_TYPE_SPANISH.get(order.order_type, order.order_type)
    line = (
        f"{idx}. Pedido #{order.order_number} ({type_label} - {customer_label}) "
        f"[{order.operational_status}] -> {items_desc}"
    )
    return {
        "index": idx,
        "order_id": str(order.id),
        "order_number": order.order_number,
        "order_type": order.order_type,
        "operational_status": order.operational_status,
        "payment_status": order.payment_status,
        "customer_name": order.customer_name,
        "items": [f"{oi.quantity}x {oi.item_name_snapshot}" for oi in order.items],
        "display_line": line,
    }


@mcp_tool_guard
async def update_order_operational_status(
    target_status: str,
    order_number: int | None = None,
    customer_name: str | None = None,
    order_type: str | None = None,
    mentioned_items: list[str] | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Avanza un pedido activo a READY o DELIVERED con regla de coincidencia exacta única."""
    auth_ctx = require_mcp_roles(*ALL_STAFF_ROLES)

    normalized_target = (target_status or "").strip().upper()
    if normalized_target not in {"READY", "DELIVERED"}:
        raise ValidationAppError("target_status debe ser 'READY' o 'DELIVERED'.")

    if order_number is not None and order_number <= 0:
        raise ValidationAppError("order_number debe ser un entero positivo.")

    cleaned_customer = (customer_name or "").strip() or None
    normalized_type = (
        _normalize_order_type(order_type)
        if order_type is not None and order_type.strip()
        else None
    )
    cleaned_mentions = [m.strip() for m in (mentioned_items or []) if m and m.strip()]
    if (
        order_number is None
        and cleaned_customer is None
        and normalized_type is None
        and not cleaned_mentions
    ):
        raise ValidationAppError(
            "Debe indicar al menos un dato identificatorio del pedido "
            "(order_number, customer_name, order_type o mentioned_items)."
        )

    parsed_mentions = [_parse_mention(m) for m in cleaned_mentions]
    if any(not words for _qty, words in parsed_mentions):
        raise ValidationAppError(
            "Uno de los elementos en mentioned_items no contiene términos descriptivos válidos."
        )

    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()

    async with open_mcp_session() as session:
        store_service = StoreService(session, websocket_manager=ws_mgr, clock=clock)
        order_service = OrderService(session, websocket_manager=ws_mgr, clock=clock)
        bdate = (await store_service.get_status()).business_date
        today_orders = await order_service.list_orders(business_date=bdate)
        active_orders = [
            o for o in today_orders if o.operational_status in {"PREPARING", "READY"}
        ]
        active_orders.sort(key=lambda o: o.order_number)

        exact_matches: list[OrderSummaryResponse] = []
        partial_matches: list[OrderSummaryResponse] = []
        for candidate in active_orders:
            verdict = classify_active_order_match(
                candidate,
                order_number=order_number,
                customer_name=cleaned_customer,
                order_type=normalized_type,
                parsed_mentions=parsed_mentions,
            )
            if verdict == "EXACT":
                exact_matches.append(candidate)
            elif verdict == "PARTIAL":
                partial_matches.append(candidate)

        if len(exact_matches) == 1:
            matched = exact_matches[0]
            updated_detail = await order_service.update_operational_status(
                matched.id,
                OrderOperationalStatusUpdateRequest(
                    operational_status=normalized_target,  # type: ignore[arg-type]
                ),
                auth_ctx.user,
                source_channel="MCP",
            )
            return {
                "status": "UPDATED",
                "updated": True,
                "match_type": "EXACT_UNIQUE",
                "order": updated_detail.model_dump(mode="json"),
            }

    if len(exact_matches) >= 2:
        formatted = [
            _format_candidate_order(idx, o) for idx, o in enumerate(exact_matches, start=1)
        ]
        lines_text = "\n".join(item["display_line"] for item in formatted)
        return {
            "status": "CLARIFICATION_REQUIRED",
            "updated": False,
            "reason": "AMBIGUOUS_MULTIPLE_CANDIDATES",
            "business_date": bdate.isoformat(),
            "message": (
                f"Se encontraron {len(exact_matches)} pedidos activos que coinciden con la "
                f"descripción. Solicita al usuario especificar el número de ticket (#order_number) "
                f"antes de cambiar a {normalized_target}:\n{lines_text}"
            ),
            "numbered_candidates": [item["display_line"] for item in formatted],
            "candidates": formatted,
        }

    if len(partial_matches) == 1:
        candidate = partial_matches[0]
        candidate_info = _format_candidate_order(1, candidate)
        items_desc = ", ".join(candidate_info["items"])
        customer_label = candidate.customer_name or "Sin nombre"
        preview = (
            f"Coincidencia parcial detectada (discrepancia u omisión en datos mencionados). "
            f"¿Confirmar cambio del Pedido #{candidate.order_number} "
            f"({ORDER_TYPE_SPANISH.get(candidate.order_type, candidate.order_type)} - "
            f"{customer_label}: {items_desc}) de {candidate.operational_status} "
            f"a {normalized_target}?"
        )
        return await request_or_execute_confirmed_action(
            action_type=ACTION_UPDATE_OPERATIONAL_STATUS,
            payload={
                "order_id": str(candidate.id),
                "target_status": normalized_target,
            },
            preview_summary=preview,
            ctx=ctx,
            extra_confirmation_fields={
                "updated": False,
                "reason": "PARTIAL_MATCH_DISCREPANCY",
                "candidates": [candidate_info],
            },
        )

    if len(partial_matches) >= 2:
        formatted = [
            _format_candidate_order(idx, o) for idx, o in enumerate(partial_matches, start=1)
        ]
        lines_text = "\n".join(item["display_line"] for item in formatted)
        return {
            "status": "CLARIFICATION_REQUIRED",
            "updated": False,
            "reason": "PARTIAL_MULTIPLE_CANDIDATES",
            "business_date": bdate.isoformat(),
            "message": (
                f"Existen {len(partial_matches)} pedidos activos con coincidencia parcial. "
                f"Solicita al usuario confirmar el #order_number exacto:\n{lines_text}"
            ),
            "numbered_candidates": [item["display_line"] for item in formatted],
            "candidates": formatted,
        }

    return {
        "status": "NO_MATCH",
        "updated": False,
        "business_date": bdate.isoformat(),
        "message": (
            f"No se encontró ningún pedido activo (PREPARING o READY) en la fecha operativa "
            f"{bdate.isoformat()} con los datos indicados."
        ),
        "candidates": [],
    }


# ---------------------------------------------------------------------------
# Catalog name/variant resolution helpers for create_order, cheese & waste
# ---------------------------------------------------------------------------


def _resolve_product_by_name(
    catalog: CatalogResponse,
    raw_name: str,
) -> ProductResponse:
    target = _normalize_text(raw_name)
    if target.startswith("pizza "):
        target_no_prefix = target[len("pizza ") :].strip()
    else:
        target_no_prefix = target

    active_products = [p for p in catalog.products if p.is_active]
    exact = [
        p
        for p in active_products
        if _normalize_text(p.name) in {target, target_no_prefix}
    ]
    if len(exact) == 1:
        return exact[0]

    partial = [
        p
        for p in active_products
        if target_no_prefix and target_no_prefix in _normalize_text(p.name)
    ]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        names = ", ".join(p.name for p in partial)
        raise ValidationAppError(
            f"El nombre de producto '{raw_name}' es ambiguo entre: {names}."
        )
    raise NotFoundError(f"No se encontró ningún producto activo con el nombre '{raw_name}'.")


def _resolve_variant_from_catalog(
    catalog: CatalogResponse,
    *,
    variant_id_raw: str | None,
    product_name_raw: str | None,
    size_code_raw: str | None,
) -> tuple[ProductResponse, VariantResponse]:
    if variant_id_raw:
        target_uuid = _parse_uuid(variant_id_raw, field_name="product_variant_id")
        for prod in catalog.products:
            for var in prod.variants:
                if var.id == target_uuid:
                    return prod, var
        raise NotFoundError(f"La variante de producto '{variant_id_raw}' no existe.")

    if not product_name_raw or not str(product_name_raw).strip():
        raise ValidationAppError(
            "Cada ítem debe incluir 'product_variant_id' o 'product_name'."
        )

    product = _resolve_product_by_name(catalog, str(product_name_raw))
    active_variants = [v for v in product.variants if v.is_active]
    if not active_variants:
        raise ValidationAppError(
            f"El producto '{product.name}' no tiene variantes activas."
        )

    if size_code_raw is not None and str(size_code_raw).strip():
        norm_size = _normalize_size_code(str(size_code_raw))
        for var in active_variants:
            if var.size_code == norm_size:
                return product, var
        raise NotFoundError(
            f"El producto '{product.name}' no tiene variante activa en tamaño {norm_size}."
        )

    if len(active_variants) == 1:
        return product, active_variants[0]

    raise ValidationAppError(
        f"Debe especificar 'size_code' (PERSONAL, MEDIUM o FAMILIAR) para '{product.name}'."
    )


def _resolve_ingredient_from_list(
    ingredients: list[IngredientResponse],
    *,
    ingredient_id_raw: str | None = None,
    ingredient_name_raw: str | None = None,
) -> IngredientResponse:
    if ingredient_id_raw:
        target_uuid = _parse_uuid(ingredient_id_raw, field_name="ingredient_id")
        for ing in ingredients:
            if ing.id == target_uuid:
                return ing
        raise NotFoundError(f"El ingrediente '{ingredient_id_raw}' no existe.")

    if not ingredient_name_raw or not str(ingredient_name_raw).strip():
        raise ValidationAppError(
            "Cada ingrediente debe indicar 'ingredient_id' o 'ingredient_name'."
        )

    target = _normalize_text(str(ingredient_name_raw))
    exact = [ing for ing in ingredients if _normalize_text(ing.name) == target]
    if len(exact) == 1:
        return exact[0]

    partial = [ing for ing in ingredients if target and target in _normalize_text(ing.name)]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        names = ", ".join(ing.name for ing in partial)
        raise ValidationAppError(
            f"El ingrediente '{ingredient_name_raw}' es ambiguo entre: {names}."
        )
    raise NotFoundError(f"No se encontró el ingrediente '{ingredient_name_raw}'.")


def _build_order_item_input(
    raw_item: dict[str, Any],
    catalog: CatalogResponse,
    resellables_by_id: dict[UUID, Any],
) -> OrderItemCreateInput:
    if not isinstance(raw_item, dict):
        raise ValidationAppError("Cada elemento de 'items' debe ser un objeto JSON.")

    resellable_uuid: UUID | None = None
    if raw_item.get("resellable_item_id"):
        resellable_uuid = _parse_uuid(
            str(raw_item["resellable_item_id"]),
            field_name="resellable_item_id",
        )

    variant_id_str = (
        str(raw_item["product_variant_id"])
        if raw_item.get("product_variant_id")
        else None
    )
    second_variant_id_str = (
        str(raw_item["second_product_variant_id"])
        if raw_item.get("second_product_variant_id")
        else None
    )

    if (
        resellable_uuid is not None
        and variant_id_str is None
        and not raw_item.get("product_name")
    ):
        resellable_dto = resellables_by_id.get(resellable_uuid)
        if resellable_dto is not None and resellable_dto.product_variant_id is not None:
            variant_id_str = str(resellable_dto.product_variant_id)
            if (
                second_variant_id_str is None
                and resellable_dto.second_product_variant_id is not None
            ):
                second_variant_id_str = str(resellable_dto.second_product_variant_id)

    _prod1, var1 = _resolve_variant_from_catalog(
        catalog,
        variant_id_raw=variant_id_str,
        product_name_raw=raw_item.get("product_name"),
        size_code_raw=raw_item.get("size_code"),
    )

    second_variant_uuid: UUID | None = None
    if second_variant_id_str or raw_item.get("second_product_name"):
        _prod2, var2 = _resolve_variant_from_catalog(
            catalog,
            variant_id_raw=second_variant_id_str,
            product_name_raw=raw_item.get("second_product_name"),
            size_code_raw=raw_item.get("second_size_code") or var1.size_code or "FAMILIAR",
        )
        second_variant_uuid = var2.id

    custom_inputs: list[CustomBaseIngredientInput] = []
    for raw_custom in raw_item.get("custom_base_ingredients") or []:
        if isinstance(raw_custom, str):
            ing = _resolve_ingredient_from_list(
                catalog.ingredients,
                ingredient_name_raw=raw_custom,
            )
            custom_inputs.append(CustomBaseIngredientInput(ingredient_id=ing.id))
        elif isinstance(raw_custom, dict):
            ing = _resolve_ingredient_from_list(
                catalog.ingredients,
                ingredient_id_raw=(
                    str(raw_custom["ingredient_id"])
                    if raw_custom.get("ingredient_id")
                    else None
                ),
                ingredient_name_raw=raw_custom.get("ingredient_name"),
            )
            half_side = str(raw_custom.get("half_side", "FULL")).strip().upper()
            custom_inputs.append(
                CustomBaseIngredientInput(
                    ingredient_id=ing.id,
                    half_side=half_side,  # type: ignore[arg-type]
                )
            )
        else:
            raise ValidationAppError("Formato inválido en custom_base_ingredients.")

    extra_inputs: list[ExtraIngredientInput] = []
    for raw_extra in raw_item.get("extra_ingredients") or []:
        if isinstance(raw_extra, str):
            ing = _resolve_ingredient_from_list(
                catalog.ingredients,
                ingredient_name_raw=raw_extra,
            )
            extra_inputs.append(ExtraIngredientInput(ingredient_id=ing.id))
        elif isinstance(raw_extra, dict):
            ing = _resolve_ingredient_from_list(
                catalog.ingredients,
                ingredient_id_raw=(
                    str(raw_extra["ingredient_id"])
                    if raw_extra.get("ingredient_id")
                    else None
                ),
                ingredient_name_raw=raw_extra.get("ingredient_name"),
            )
            half_side = str(raw_extra.get("half_side", "FULL")).strip().upper()
            extra_inputs.append(
                ExtraIngredientInput(
                    ingredient_id=ing.id,
                    half_side=half_side,  # type: ignore[arg-type]
                    quantity=int(raw_extra.get("quantity", 1)),
                )
            )
        else:
            raise ValidationAppError("Formato inválido en extra_ingredients.")

    raw_extra_cheese = raw_item.get("extra_cheese_qty", 0)
    if isinstance(raw_extra_cheese, bool):
        raise ValidationAppError(
            "extra_cheese_qty debe ser 0 o 1 (máximo 1 queso extra por pizza)."
        )
    try:
        extra_cheese_qty = int(raw_extra_cheese)
    except (ValueError, TypeError) as exc:
        raise ValidationAppError(
            "extra_cheese_qty debe ser 0 o 1 (máximo 1 queso extra por pizza)."
        ) from exc
    if extra_cheese_qty < 0 or extra_cheese_qty > 1:
        raise ValidationAppError(
            "extra_cheese_qty debe ser 0 o 1 (máximo 1 queso extra por pizza)."
        )

    return OrderItemCreateInput(
        product_variant_id=var1.id,
        second_product_variant_id=second_variant_uuid,
        resellable_item_id=resellable_uuid,
        quantity=int(raw_item.get("quantity", 1)),
        extra_cheese_qty=extra_cheese_qty,
        deduct_box_override=raw_item.get("deduct_box_override"),
        custom_base_ingredients=custom_inputs,
        extra_ingredients=extra_inputs,
    )


# ---------------------------------------------------------------------------
# Write tools (Section 4.2 #2..#11)
# ---------------------------------------------------------------------------


@mcp_tool_guard
async def create_order(
    order_type: str,
    items: list[dict[str, Any]],
    customer_name: str | None = None,
    customer_dni: str | None = None,
    includes_garlic_bread: bool = False,
    customer_note: str | None = None,
    discount_amount: str = "0.00",
    discount_reason: str | None = None,
    initial_payments: list[dict[str, Any]] | None = None,
    client_operation_id: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Prepara y confirma la creación de un pedido resolviendo variantes y DNI/RUC en seco."""
    auth_ctx = require_mcp_roles(*ALL_STAFF_ROLES)
    normalized_type = _normalize_order_type(order_type)
    parsed_discount = _parse_non_negative_money(discount_amount, field_name="discount_amount")
    client_op_uuid = (
        _parse_uuid(client_operation_id, field_name="client_operation_id")
        if client_operation_id
        else None
    )

    if not items:
        raise ValidationAppError("El pedido debe incluir al menos un ítem.")

    cleaned_dni = (customer_dni or "").strip() or None
    cleaned_name = (customer_name or "").strip() or None

    payment_inputs = [
        PaymentCreateInput.model_validate(raw_pay)
        for raw_pay in (initial_payments or [])
    ]

    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()

    async with open_mcp_session() as session:
        catalog_service = CatalogService(session)
        lookup_service = LookupService(session, clock=clock)
        order_service = OrderService(
            session,
            websocket_manager=ws_mgr,
            clock=clock,
            lookup_service=lookup_service,
        )

        resolved_name = cleaned_name
        lookup_note = ""
        if cleaned_dni is not None:
            if len(cleaned_dni) == 8 and cleaned_dni.isascii() and cleaned_dni.isdigit():
                doc_type = "DNI"
            elif len(cleaned_dni) == 11 and cleaned_dni.isascii() and cleaned_dni.isdigit():
                doc_type = "RUC"
            else:
                raise ValidationAppError(
                    "customer_dni debe contener 8 dígitos (DNI) u 11 dígitos (RUC)."
                )
            if not resolved_name:
                lookup_res = await lookup_service.resolve_document(
                    doc_type,
                    cleaned_dni,
                    commit=True,
                )
                if lookup_res.display_name:
                    resolved_name = lookup_res.display_name[:200]
                    lookup_note = f" ({doc_type} {cleaned_dni}: {resolved_name})"
                else:
                    lookup_note = f" ({doc_type} {cleaned_dni}: sin coincidencia en padrón)"
            else:
                lookup_note = f" ({doc_type} {cleaned_dni})"

        catalog = await catalog_service.get_catalog()
        available_resellables = await order_service.list_resellables(status="AVAILABLE")
        resellables_by_id = {r.id: r for r in available_resellables}

        item_inputs = [
            _build_order_item_input(raw_item, catalog, resellables_by_id)
            for raw_item in items
        ]

        order_req = OrderCreateRequest(
            client_operation_id=client_op_uuid,
            order_type=normalized_type,  # type: ignore[arg-type]
            customer_name=resolved_name,
            customer_dni=cleaned_dni,
            includes_garlic_bread=includes_garlic_bread,
            customer_note=customer_note,
            discount_amount=parsed_discount,
            discount_reason=discount_reason,
            items=item_inputs,
            initial_payments=payment_inputs,
        )

        order_service._enforce_waiter_restrictions(order_req, auth_ctx.user)
        is_internal = order_req.order_type == "INTERNAL_CONSUMPTION"
        if is_internal and order_req.initial_payments:
            raise ValidationAppError(
                "Los pedidos de consumo interno (INTERNAL_CONSUMPTION) no admiten pagos."
            )

        resolved_items = await order_service._resolve_items(order_req)
        raw_subtotal = sum((ri.line_total for ri in resolved_items), ZERO)
        subtotal = ZERO if is_internal else raw_subtotal.quantize(TWO_PLACES)
        effective_discount = ZERO if is_internal else parsed_discount
        if not is_internal and effective_discount > subtotal:
            raise ValidationAppError(
                "El descuento global no puede superar el subtotal del pedido."
            )
        total = (subtotal - effective_discount).quantize(TWO_PLACES)
        initial_paid = sum((Decimal(p.amount).quantize(TWO_PLACES) for p in payment_inputs), ZERO)
        if initial_paid > total:
            raise ValidationAppError(
                "La suma de pagos iniciales excede el total del pedido."
            )
        balance_due = (total - initial_paid).quantize(TWO_PLACES)
        total_yape_change = sum(
            (Decimal(p.change_via_yape).quantize(TWO_PLACES) for p in payment_inputs),
            ZERO,
        )

        item_lines_summary: list[str] = []
        for ri in resolved_items:
            mods: list[str] = []
            if ri.resellable is not None:
                mods.append("pool revendible")
            if ri.input_item.extra_cheese_qty > 0:
                mods.append(f"+{ri.input_item.extra_cheese_qty} queso extra")
            for ing_line in ri.ingredients:
                prefix = "base" if ing_line.selection_type == "CUSTOM_BASE" else "extra"
                mods.append(f"{prefix}: {ing_line.ingredient.name}")
            mod_str = f" [{', '.join(mods)}]" if mods else ""
            item_lines_summary.append(
                f"{ri.input_item.quantity}x {ri.item_name_snapshot}{mod_str} "
                f"= S/ {ri.line_total:.2f}"
            )

        await session.rollback()

    customer_summary = resolved_name or "Sin nombre"
    payments_summary = (
        ", ".join(f"{p.payment_method} S/ {Decimal(p.amount):.2f}" for p in payment_inputs)
        if payment_inputs
        else "Sin pago inicial (PENDIENTE)"
    )
    if total_yape_change > ZERO:
        payments_summary += f" (vuelto por Yape: S/ {total_yape_change:.2f})"

    discount_part = (
        f", Descuento: -S/ {effective_discount:.2f}" if effective_discount > ZERO else ""
    )
    garlic_part = ", Incluye pan al ajo" if includes_garlic_bread else ""
    preview_summary = (
        f"Confirmar creación de pedido ({ORDER_TYPE_SPANISH[normalized_type]}) — "
        f"Cliente: {customer_summary}{lookup_note}{garlic_part}. "
        f"Ítems: {'; '.join(item_lines_summary)}. "
        f"Subtotal: S/ {subtotal:.2f}{discount_part}, Total: S/ {total:.2f}. "
        f"Pagos: {payments_summary} (Saldo: S/ {balance_due:.2f})."
    )

    return await request_or_execute_confirmed_action(
        action_type=ACTION_CREATE_ORDER,
        payload=order_req.model_dump(mode="json"),
        preview_summary=preview_summary,
        ctx=ctx,
    )


@mcp_tool_guard
async def cancel_order(
    reason: str,
    order_id: str | None = None,
    order_number: int | None = None,
    pizza_dispositions: list[dict[str, Any]] | None = None,
    return_boxes: bool = True,
    business_date: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Prepara y confirma la anulación de un pedido con destino unitario para cada pizza."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)

    if not order_id and order_number is None:
        raise ValidationAppError("Debe especificar 'order_id' o 'order_number' para anular.")
    if order_number is not None and order_number <= 0:
        raise ValidationAppError("order_number debe ser un entero positivo.")

    parsed_date = parse_optional_business_date(business_date)
    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()

    async with open_mcp_session() as session:
        store_service = StoreService(session, websocket_manager=ws_mgr, clock=clock)
        order_service = OrderService(session, websocket_manager=ws_mgr, clock=clock)

        if order_id:
            target_uuid = _parse_uuid(order_id, field_name="order_id")
            detail = await order_service.get_order(target_uuid)
        else:
            effective_date = parsed_date or (await store_service.get_status()).business_date
            matches = await order_service.list_orders(
                business_date=effective_date,
                order_number=order_number,
            )
            if not matches:
                raise NotFoundError(
                    f"No se encontró el pedido #{order_number} en la fecha "
                    f"{effective_date.isoformat()}."
                )
            detail = await order_service.get_order(matches[0].id)

        if detail.operational_status == "CANCELLED":
            raise ConflictError(f"El pedido #{detail.order_number} ya se encuentra anulado.")

        pizza_units: list[tuple[UUID, int, str]] = []
        for oi in detail.items:
            if oi.product_category in PIZZA_CATEGORIES:
                for unit_idx in range(oi.quantity):
                    pizza_units.append((oi.id, unit_idx, oi.item_name_snapshot))

        raw_disps = pizza_dispositions or []
        built_dispositions: list[PizzaUnitDispositionInput] = []

        if pizza_units and len(raw_disps) != len(pizza_units):
            raise ValidationAppError(
                f"El pedido #{detail.order_number} tiene {len(pizza_units)} unidad(es) de pizza; "
                f"debe indicar exactamente {len(pizza_units)} entrada(s) en pizza_dispositions."
            )
        if not pizza_units and raw_disps:
            raise ValidationAppError(
                "El pedido no contiene pizzas; pizza_dispositions debe estar vacío."
            )

        for idx, raw_d in enumerate(raw_disps):
            if not isinstance(raw_d, dict):
                raise ValidationAppError("Cada entrada de pizza_dispositions debe ser un objeto.")
            if raw_d.get("order_item_id") is not None:
                oi_uuid = _parse_uuid(str(raw_d["order_item_id"]), field_name="order_item_id")
                unit_index = int(raw_d.get("unit_index", 0))
            else:
                oi_uuid = pizza_units[idx][0]
                unit_index = pizza_units[idx][1]

            action_val = str(raw_d.get("action", "")).strip().upper()
            prep_val = (
                str(raw_d["prep_state"]).strip().upper()
                if raw_d.get("prep_state") is not None
                else None
            )
            built_dispositions.append(
                PizzaUnitDispositionInput(
                    order_item_id=oi_uuid,
                    unit_index=unit_index,
                    action=action_val,  # type: ignore[arg-type]
                    prep_state=prep_val,  # type: ignore[arg-type]
                )
            )

        expected_keys = {(u[0], u[1]) for u in pizza_units}
        received_keys = {(d.order_item_id, d.unit_index) for d in built_dispositions}
        if received_keys != expected_keys:
            raise ValidationAppError(
                "pizza_dispositions debe cubrir exactamente cada unidad física (0..quantity-1) "
                "de todas las pizzas del pedido."
            )

        cancel_req = OrderCancelRequest(
            reason=reason,
            pizza_dispositions=built_dispositions,
            return_boxes=return_boxes,
        )

        unit_labels = {(u[0], u[1]): u[2] for u in pizza_units}
        disp_summary_parts: list[str] = []
        for disp in built_dispositions:
            label = unit_labels[(disp.order_item_id, disp.unit_index)]
            prep_suffix = f" ({disp.prep_state})" if disp.prep_state else ""
            disp_summary_parts.append(
                f"{label} [unidad {disp.unit_index + 1}]: {disp.action}{prep_suffix}"
            )

        active_payments = [p for p in detail.payments if p.status == "ACTIVE"]
        void_amount = sum((Decimal(p.amount) for p in active_payments), ZERO)

    disp_text = "; ".join(disp_summary_parts) if disp_summary_parts else "Sin pizzas"
    boxes_text = "Sí" if return_boxes else "No"
    preview_summary = (
        f"Confirmar ANULACIÓN del Pedido #{detail.order_number} "
        f"(Total S/ {Decimal(detail.total_amount):.2f}, "
        f"{len(active_payments)} pago(s) activo(s) a anular por S/ {void_amount:.2f}). "
        f"Destino de pizzas: {disp_text}. Devolver cajas: {boxes_text}. "
        f"Motivo: {cancel_req.reason}."
    )

    return await request_or_execute_confirmed_action(
        action_type=ACTION_CANCEL_ORDER,
        payload={
            "order_id": str(detail.id),
            "request": cancel_req.model_dump(mode="json"),
        },
        preview_summary=preview_summary,
        ctx=ctx,
    )


@mcp_tool_guard
async def reconcile_yape_payment(
    payment_id: str,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Verifica YAPE PENDING o reclasifica CASH (sin vuelto Yape) a YAPE VERIFIED."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)
    payment_uuid = _parse_uuid(payment_id, field_name="payment_id")

    async with open_mcp_session() as session:
        cash_repo = CashRepository(session)
        payment = await cash_repo.get_payment(payment_uuid)
        if payment is None:
            raise NotFoundError("El pago indicado no existe.")
        if payment.status != "ACTIVE":
            raise ConflictError("No se puede verificar ni reclasificar un pago anulado.")

        order = await cash_repo.get_order(payment.order_id)
        if order is None:
            raise NotFoundError("El pedido asociado al pago no existe.")

        amount = Decimal(payment.amount).quantize(TWO_PLACES)
        if payment.payment_method == "YAPE":
            if payment.verification_status == "VERIFIED":
                raise ConflictError("El pago Yape ya se encuentra verificado.")
            operation_desc = (
                f"verificar pago Yape PENDIENTE por S/ {amount:.2f} "
                f"del Pedido #{order.order_number} ({payment.business_date.isoformat()})"
            )
        elif payment.payment_method == "CASH" and Decimal(payment.change_via_yape) == ZERO:
            operation_desc = (
                f"reclasificar pago de EFECTIVO a YAPE VERIFICADO por S/ {amount:.2f} "
                f"del Pedido #{order.order_number} ({payment.business_date.isoformat()})"
            )
        else:
            raise ConflictError(
                "Solo se pueden verificar pagos YAPE pendientes o reclasificar pagos CASH "
                "sin vuelto por Yape."
            )

    preview_summary = f"Confirmar conciliación Yape: {operation_desc}."
    return await request_or_execute_confirmed_action(
        action_type=ACTION_RECONCILE_YAPE,
        payload={"payment_id": str(payment_uuid)},
        preview_summary=preview_summary,
        ctx=ctx,
    )


@mcp_tool_guard
async def register_expense(
    category: str,
    description: str,
    amount: str,
    payment_method: str,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Prepara y confirma el registro de un gasto diario variable."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)
    parsed_amount = parse_positive_money(amount, field_name="amount")
    expense_req = ExpenseCreateRequest(
        category=(category or "").strip().upper(),  # type: ignore[arg-type]
        description=description,
        amount=parsed_amount,
        payment_method=(payment_method or "").strip().upper(),  # type: ignore[arg-type]
    )

    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()
    async with open_mcp_session() as session:
        bdate = (
            await StoreService(session, websocket_manager=ws_mgr, clock=clock).get_status()
        ).business_date

    preview_summary = (
        f"Confirmar registro de egreso el {bdate.isoformat()} — "
        f"Categoría: {expense_req.category}, Descripción: '{expense_req.description}', "
        f"Monto: S/ {Decimal(expense_req.amount):.2f}, Medio de pago: {expense_req.payment_method}."
    )
    return await request_or_execute_confirmed_action(
        action_type=ACTION_REGISTER_EXPENSE,
        payload=expense_req.model_dump(mode="json"),
        preview_summary=preview_summary,
        ctx=ctx,
    )


@mcp_tool_guard
async def register_dough_batch(
    size_code: str,
    initial_qty: int,
    produced_date: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Prepara y confirma el ingreso de una tanda FIFO de masas con absorción de déficit."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)
    norm_size = _normalize_size_code(size_code)
    parsed_produced = parse_optional_business_date(produced_date)

    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()
    async with open_mcp_session() as session:
        store_service = StoreService(session, websocket_manager=ws_mgr, clock=clock)
        inv_service = InventoryService(session, websocket_manager=ws_mgr, clock=clock)
        effective_date = parsed_produced or (await store_service.get_status()).business_date
        batch_req = DoughBatchCreateRequest(
            size_code=norm_size,  # type: ignore[arg-type]
            produced_date=effective_date,
            initial_qty=initial_qty,
        )
        summary = await inv_service.get_summary()
        stock_item = next(
            (s for s in summary.dough_stocks if s.size_code == norm_size),
            None,
        )
        if stock_item is None:
            raise NotFoundError(f"No existe configuración de masa para tamaño {norm_size}.")

        prev_stock = stock_item.current_stock
        new_stock = prev_stock + batch_req.initial_qty
        deficit = abs(prev_stock) if prev_stock < 0 else 0
        absorbed = min(batch_req.initial_qty, deficit)
        active_remaining = batch_req.initial_qty - absorbed

    deficit_note = (
        f" (absorbe déficit previo de {absorbed} masa(s); "
        f"remanente activo en lote: {active_remaining})"
        if absorbed > 0
        else ""
    )
    preview_summary = (
        f"Confirmar ingreso de tanda FIFO de masas {SIZE_SPANISH[norm_size]} ({norm_size}) — "
        f"Cantidad: +{batch_req.initial_qty}, Fecha de producción: {effective_date.isoformat()}, "
        f"Stock: {prev_stock} -> {new_stock}{deficit_note}."
    )
    return await request_or_execute_confirmed_action(
        action_type=ACTION_REGISTER_DOUGH_BATCH,
        payload=batch_req.model_dump(mode="json"),
        preview_summary=preview_summary,
        ctx=ctx,
    )


@mcp_tool_guard
async def register_cheese_molds(
    mold_weights_grams: list[int],
    notes: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Prepara y confirma el ingreso de moldes de Queso Mozzarella por pesos en gramos enteros."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)
    molds_req = IngredientMoldsRequest(
        mold_weights_grams=mold_weights_grams,
        notes=notes,
    )

    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()
    async with open_mcp_session() as session:
        inv_service = InventoryService(session, websocket_manager=ws_mgr, clock=clock)
        summary = await inv_service.get_summary()
        cheese_target = _normalize_text(CHEESE_INGREDIENT_NAME)
        cheese_item = next(
            (
                ing
                for ing in summary.tracked_ingredients
                if _normalize_text(ing.name) == cheese_target
            ),
            None,
        )
        if cheese_item is None:
            ingredients = await CatalogService(session).list_ingredients()
            resolved_ing = _resolve_ingredient_from_list(
                ingredients,
                ingredient_name_raw=CHEESE_INGREDIENT_NAME,
            )
            ingredient_id = resolved_ing.id
            ingredient_name = resolved_ing.name
            prev_stock = resolved_ing.current_stock
        else:
            ingredient_id = cheese_item.id
            ingredient_name = cheese_item.name
            prev_stock = cheese_item.current_stock

    total_grams = sum(molds_req.mold_weights_grams)
    new_stock = prev_stock + total_grams
    breakdown = " + ".join(f"{w} g" for w in molds_req.mold_weights_grams)
    notes_part = f" Notas: {molds_req.notes}." if molds_req.notes else ""
    preview_summary = (
        f"Confirmar ingreso de {len(molds_req.mold_weights_grams)} molde(s) de {ingredient_name} — "
        f"Desglose: {breakdown} = +{total_grams} g. "
        f"Stock: {prev_stock} g -> {new_stock} g.{notes_part}"
    )
    return await request_or_execute_confirmed_action(
        action_type=ACTION_REGISTER_CHEESE_MOLDS,
        payload={
            "ingredient_id": str(ingredient_id),
            "request": molds_req.model_dump(mode="json"),
        },
        preview_summary=preview_summary,
        ctx=ctx,
    )


@mcp_tool_guard
async def reconcile_ingredient_weight(
    ingredient_name: str,
    counted_stock: int,
    notes: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Prepara y confirma la reconciliación física de un ingrediente rastreado (OWNER | ADMIN)."""
    require_mcp_roles(*MANAGER_ROLES)
    reconcile_req = IngredientReconcileRequest(
        counted_stock=counted_stock,
        notes=notes,
    )

    async with open_mcp_session() as session:
        ingredients = await CatalogService(session).list_ingredients()
        ingredient = _resolve_ingredient_from_list(
            ingredients,
            ingredient_name_raw=ingredient_name,
        )
        if not ingredient.tracks_stock:
            raise ConflictError(
                f"El ingrediente '{ingredient.name}' no tiene control de stock habilitado."
            )

    prev_stock = ingredient.current_stock
    delta = reconcile_req.counted_stock - prev_stock
    unit_label = "g" if ingredient.stock_unit == "GRAMS" else (ingredient.stock_unit or "u")
    sign = "+" if delta >= 0 else ""
    notes_part = f" Notas: {reconcile_req.notes}." if reconcile_req.notes else ""
    preview_summary = (
        f"Confirmar reconciliación física de {ingredient.name} — "
        f"Stock actual: {prev_stock} {unit_label}, Conteo físico: {reconcile_req.counted_stock} "
        f"{unit_label} (Delta: {sign}{delta} {unit_label}).{notes_part}"
    )
    return await request_or_execute_confirmed_action(
        action_type=ACTION_RECONCILE_INGREDIENT,
        payload={
            "ingredient_id": str(ingredient.id),
            "request": reconcile_req.model_dump(mode="json"),
        },
        preview_summary=preview_summary,
        ctx=ctx,
    )


@mcp_tool_guard
async def register_box_movement(
    size_code: str,
    movement_type: str,
    quantity_delta: int,
    notes: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Prepara y confirma una entrada, baja por daño o ajuste de cajas."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)
    norm_size = _normalize_size_code(size_code)
    norm_type = (movement_type or "").strip().upper()
    box_req = BoxMovementCreateRequest(
        size_code=norm_size,  # type: ignore[arg-type]
        movement_type=norm_type,  # type: ignore[arg-type]
        quantity_delta=quantity_delta,
        notes=notes,
    )

    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()
    async with open_mcp_session() as session:
        summary = await InventoryService(
            session,
            websocket_manager=ws_mgr,
            clock=clock,
        ).get_summary()
        box_item = next((b for b in summary.box_stocks if b.size_code == norm_size), None)
        if box_item is None:
            raise NotFoundError(f"No existe stock de cajas para tamaño {norm_size}.")

    prev_stock = box_item.current_stock
    new_stock = prev_stock + box_req.quantity_delta
    sign = "+" if box_req.quantity_delta > 0 else ""
    notes_part = f" Notas: {box_req.notes}." if box_req.notes else ""
    preview_summary = (
        f"Confirmar movimiento de cajas {SIZE_SPANISH[norm_size]} ({norm_size}) — "
        f"Tipo: {box_req.movement_type}, Variación: {sign}{box_req.quantity_delta}, "
        f"Stock: {prev_stock} -> {new_stock}.{notes_part}"
    )
    return await request_or_execute_confirmed_action(
        action_type=ACTION_REGISTER_BOX_MOVEMENT,
        payload=box_req.model_dump(mode="json"),
        preview_summary=preview_summary,
        ctx=ctx,
    )


@mcp_tool_guard
async def register_waste_log(
    waste_type: str,
    quantity: str,
    reason: str,
    estimated_cost: str | None = None,
    ingredient_name: str | None = None,
    ingredient_id: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Prepara y confirma un registro informativo de merma (INGREDIENT_SPOILED u OTHER)."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)
    norm_waste_type = (waste_type or "").strip().upper()
    parsed_qty = parse_positive_money(quantity, field_name="quantity")
    parsed_cost = (
        _parse_non_negative_money(estimated_cost, field_name="estimated_cost")
        if estimated_cost is not None and str(estimated_cost).strip()
        else None
    )

    resolved_ing_uuid: UUID | None = None
    resolved_ing_label = ""
    if ingredient_id or ingredient_name or norm_waste_type == "INGREDIENT_SPOILED":
        async with open_mcp_session() as session:
            ingredients = await CatalogService(session).list_ingredients()
            if ingredient_id or ingredient_name:
                ing = _resolve_ingredient_from_list(
                    ingredients,
                    ingredient_id_raw=ingredient_id,
                    ingredient_name_raw=ingredient_name,
                )
                resolved_ing_uuid = ing.id
                resolved_ing_label = f" (Ingrediente: {ing.name})"
            elif norm_waste_type == "INGREDIENT_SPOILED":
                norm_reason = _normalize_text(reason or "")
                matched = [
                    ing
                    for ing in ingredients
                    if _normalize_text(ing.name) and _normalize_text(ing.name) in norm_reason
                ]
                if len(matched) == 1:
                    resolved_ing_uuid = matched[0].id
                    resolved_ing_label = f" (Ingrediente: {matched[0].name})"
                else:
                    raise ValidationAppError(
                        "Para waste_type='INGREDIENT_SPOILED' debe indicar 'ingredient_name' "
                        "o 'ingredient_id'."
                    )

    waste_req = WasteLogCreateRequest(
        waste_type=norm_waste_type,  # type: ignore[arg-type]
        quantity=parsed_qty,
        reason=reason,
        ingredient_id=resolved_ing_uuid,
        estimated_cost=parsed_cost,
    )

    cost_part = (
        f", Costo estimado: S/ {Decimal(waste_req.estimated_cost):.2f}"
        if waste_req.estimated_cost is not None
        else ""
    )
    preview_summary = (
        f"Confirmar registro informativo de merma ({waste_req.waste_type}){resolved_ing_label} — "
        f"Cantidad: {Decimal(waste_req.quantity):.2f}{cost_part}, Motivo: '{waste_req.reason}'."
    )
    return await request_or_execute_confirmed_action(
        action_type=ACTION_REGISTER_WASTE_LOG,
        payload=waste_req.model_dump(mode="json"),
        preview_summary=preview_summary,
        ctx=ctx,
    )


@mcp_tool_guard
async def schedule_invoice_reminder(
    document_type: str,
    customer_document_number: str,
    amount: str,
    customer_name: str | None = None,
    order_number: int | None = None,
    notes: str | None = None,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Agenda recordatorio SUNAT (BOLETA/FACTURA), resolviendo DNI/RUC vía LookupService en seco."""
    require_mcp_roles(*CASH_OPERATOR_ROLES)
    norm_doc_type = (document_type or "").strip().upper()
    if norm_doc_type not in {"BOLETA", "FACTURA"}:
        raise ValidationAppError("document_type debe ser 'BOLETA' o 'FACTURA'.")

    cleaned_doc_num = (customer_document_number or "").strip()
    lookup_type = BillingReminderService._resolve_lookup_type(norm_doc_type, cleaned_doc_num)
    parsed_amount = parse_positive_money(amount, field_name="amount")
    cleaned_customer = (customer_name or "").strip() or None

    if order_number is not None and order_number <= 0:
        raise ValidationAppError("order_number debe ser un entero positivo.")

    clock = get_mcp_clock()
    ws_mgr = get_mcp_ws_manager()

    async with open_mcp_session() as session:
        resolved_order_id: UUID | None = None
        if order_number is not None:
            bdate = (
                await StoreService(session, websocket_manager=ws_mgr, clock=clock).get_status()
            ).business_date
            orders = await OrderService(
                session,
                websocket_manager=ws_mgr,
                clock=clock,
            ).list_orders(business_date=bdate, order_number=order_number)
            if not orders:
                raise NotFoundError(
                    f"No se encontró el pedido #{order_number} en la fecha operativa "
                    f"{bdate.isoformat()}."
                )
            resolved_order_id = orders[0].id

        resolved_name = cleaned_customer
        lookup_source = "MANUAL"
        if not resolved_name:
            lookup_res = await LookupService(session, clock=clock).resolve_document(
                lookup_type,
                cleaned_doc_num,
                commit=True,
            )
            lookup_source = lookup_res.source
            if lookup_res.display_name:
                resolved_name = lookup_res.display_name[:255]

    reminder_req = InvoiceReminderCreateRequest(
        order_id=resolved_order_id,
        document_type=norm_doc_type,  # type: ignore[arg-type]
        customer_document_number=cleaned_doc_num,
        customer_name=resolved_name,
        amount=parsed_amount,
        notes=notes,
    )

    display_holder = (
        f"{resolved_name} (fuente: {lookup_source})"
        if resolved_name
        else f"CLIENTE {cleaned_doc_num} (sin coincidencia en padrón)"
    )
    order_part = f", Pedido vinculado: #{order_number}" if order_number is not None else ""
    notes_part = f", Notas: '{reminder_req.notes}'" if reminder_req.notes else ""
    preview_summary = (
        f"Confirmar recordatorio de {reminder_req.document_type} — "
        f"{lookup_type}: {reminder_req.customer_document_number}, "
        f"Titular / Razón social: {display_holder}, "
        f"Monto: S/ {Decimal(reminder_req.amount):.2f}{order_part}{notes_part}."
    )

    return await request_or_execute_confirmed_action(
        action_type=ACTION_SCHEDULE_REMINDER,
        payload=reminder_req.model_dump(mode="json"),
        preview_summary=preview_summary,
        ctx=ctx,
    )


@mcp_tool_guard
async def confirm_action(pending_action_id: str) -> dict[str, Any]:
    """Confirma y ejecuta de forma atómica un borrador de mcp_pending_actions tras el cooldown."""
    auth_ctx = require_mcp_roles(*ALL_STAFF_ROLES)
    return await confirm_pending_action(pending_action_id, auth_ctx=auth_ctx)


@mcp_tool_guard
async def cancel_pending_action(pending_action_id: str) -> dict[str, Any]:
    """Descarta un borrador no utilizado de mcp_pending_actions del usuario autenticado."""
    auth_ctx = require_mcp_roles(*ALL_STAFF_ROLES)
    return await discard_pending_action(pending_action_id, auth_ctx=auth_ctx)


# ---------------------------------------------------------------------------
# Transactional domain executors (all strictly passing source_channel="MCP")
# ---------------------------------------------------------------------------


async def _exec_create_order(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    req = OrderCreateRequest.model_validate(payload)
    service = OrderService(
        session,
        websocket_manager=get_mcp_ws_manager(),
        clock=get_mcp_clock(),
    )
    detail, created = await service.create_order(req, actor, source_channel="MCP")
    return {
        "created": created,
        "order": detail.model_dump(mode="json"),
    }


async def _exec_cancel_order(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    order_uuid = UUID(str(payload["order_id"]))
    req = OrderCancelRequest.model_validate(payload["request"])
    service = OrderService(
        session,
        websocket_manager=get_mcp_ws_manager(),
        clock=get_mcp_clock(),
    )
    detail = await service.cancel_order(order_uuid, req, actor, source_channel="MCP")
    return detail.model_dump(mode="json")


async def _exec_reconcile_yape(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    payment_uuid = UUID(str(payload["payment_id"]))
    service = CashService(
        session,
        websocket_manager=get_mcp_ws_manager(),
        clock=get_mcp_clock(),
    )
    payment = await service.verify_or_reclassify_yape(
        payment_uuid,
        actor,
        source_channel="MCP",
    )
    return payment.model_dump(mode="json")


async def _exec_register_expense(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    req = ExpenseCreateRequest.model_validate(payload)
    service = CashService(
        session,
        websocket_manager=get_mcp_ws_manager(),
        clock=get_mcp_clock(),
    )
    expense = await service.register_expense(req, actor, source_channel="MCP")
    return expense.model_dump(mode="json")


async def _exec_register_dough_batch(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    req = DoughBatchCreateRequest.model_validate(payload)
    service = InventoryService(
        session,
        websocket_manager=get_mcp_ws_manager(),
        clock=get_mcp_clock(),
    )
    batch = await service.register_dough_batch(req, actor, source_channel="MCP")
    return batch.model_dump(mode="json")


async def _exec_register_cheese_molds(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    ingredient_uuid = UUID(str(payload["ingredient_id"]))
    req = IngredientMoldsRequest.model_validate(payload["request"])
    service = InventoryService(
        session,
        websocket_manager=get_mcp_ws_manager(),
        clock=get_mcp_clock(),
    )
    movement = await service.register_ingredient_molds(
        ingredient_uuid,
        req,
        actor,
        source_channel="MCP",
    )
    return movement.model_dump(mode="json")


async def _exec_reconcile_ingredient(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    ingredient_uuid = UUID(str(payload["ingredient_id"]))
    req = IngredientReconcileRequest.model_validate(payload["request"])
    service = InventoryService(
        session,
        websocket_manager=get_mcp_ws_manager(),
        clock=get_mcp_clock(),
    )
    movement = await service.reconcile_ingredient_stock(
        ingredient_uuid,
        req,
        actor,
        source_channel="MCP",
    )
    return movement.model_dump(mode="json")


async def _exec_register_box_movement(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    req = BoxMovementCreateRequest.model_validate(payload)
    service = InventoryService(
        session,
        websocket_manager=get_mcp_ws_manager(),
        clock=get_mcp_clock(),
    )
    movement = await service.register_box_movement(req, actor, source_channel="MCP")
    return movement.model_dump(mode="json")


async def _exec_register_waste_log(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    req = WasteLogCreateRequest.model_validate(payload)
    service = InventoryService(
        session,
        websocket_manager=get_mcp_ws_manager(),
        clock=get_mcp_clock(),
    )
    waste_log = await service.create_waste_log(req, actor, source_channel="MCP")
    return waste_log.model_dump(mode="json")


async def _exec_schedule_reminder(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    req = InvoiceReminderCreateRequest.model_validate(payload)
    service = BillingReminderService(session, clock=get_mcp_clock())
    reminder = await service.create_reminder(req, actor, source_channel="MCP")
    return reminder.model_dump(mode="json")


async def _exec_update_operational_status(
    session: AsyncSession,
    actor: CurrentUserDTO,
    payload: dict[str, Any],
) -> dict[str, Any]:
    order_uuid = UUID(str(payload["order_id"]))
    target_status = str(payload["target_status"])
    service = OrderService(
        session,
        websocket_manager=get_mcp_ws_manager(),
        clock=get_mcp_clock(),
    )
    detail = await service.update_operational_status(
        order_uuid,
        OrderOperationalStatusUpdateRequest(
            operational_status=target_status,  # type: ignore[arg-type]
        ),
        actor,
        source_channel="MCP",
    )
    return detail.model_dump(mode="json")


def _register_action_handlers() -> None:
    register_action_handler(
        ACTION_CREATE_ORDER,
        allowed_roles=ALL_STAFF_ROLES,
        executor=_exec_create_order,
    )
    register_action_handler(
        ACTION_CANCEL_ORDER,
        allowed_roles=CASH_OPERATOR_ROLES,
        executor=_exec_cancel_order,
    )
    register_action_handler(
        ACTION_RECONCILE_YAPE,
        allowed_roles=CASH_OPERATOR_ROLES,
        executor=_exec_reconcile_yape,
    )
    register_action_handler(
        ACTION_REGISTER_EXPENSE,
        allowed_roles=CASH_OPERATOR_ROLES,
        executor=_exec_register_expense,
    )
    register_action_handler(
        ACTION_REGISTER_DOUGH_BATCH,
        allowed_roles=CASH_OPERATOR_ROLES,
        executor=_exec_register_dough_batch,
    )
    register_action_handler(
        ACTION_REGISTER_CHEESE_MOLDS,
        allowed_roles=CASH_OPERATOR_ROLES,
        executor=_exec_register_cheese_molds,
    )
    register_action_handler(
        ACTION_RECONCILE_INGREDIENT,
        allowed_roles=MANAGER_ROLES,
        executor=_exec_reconcile_ingredient,
    )
    register_action_handler(
        ACTION_REGISTER_BOX_MOVEMENT,
        allowed_roles=CASH_OPERATOR_ROLES,
        executor=_exec_register_box_movement,
    )
    register_action_handler(
        ACTION_REGISTER_WASTE_LOG,
        allowed_roles=CASH_OPERATOR_ROLES,
        executor=_exec_register_waste_log,
    )
    register_action_handler(
        ACTION_SCHEDULE_REMINDER,
        allowed_roles=CASH_OPERATOR_ROLES,
        executor=_exec_schedule_reminder,
    )
    register_action_handler(
        ACTION_UPDATE_OPERATIONAL_STATUS,
        allowed_roles=ALL_STAFF_ROLES,
        executor=_exec_update_operational_status,
    )


_register_action_handlers()


def register_write_tools(server: FastMCP) -> None:
    server.tool(update_order_operational_status)
    server.tool(create_order)
    server.tool(cancel_order)
    server.tool(reconcile_yape_payment)
    server.tool(register_expense)
    server.tool(register_dough_batch)
    server.tool(register_cheese_molds)
    server.tool(reconcile_ingredient_weight)
    server.tool(register_box_movement)
    server.tool(register_waste_log)
    server.tool(schedule_invoice_reminder)
    server.tool(confirm_action)
    server.tool(cancel_pending_action)
