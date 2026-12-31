from decimal import Decimal

from app.modules.orders.models import Order
from app.modules.orders.schemas import (
    CustomerTicketDTO,
    CustomerTicketLineDTO,
    KitchenTicketDTO,
    KitchenTicketLineDTO,
    OrderItemResponse,
)

ORDER_TYPE_LABELS: dict[str, str] = {
    "DINE_IN": "MESA",
    "TAKEOUT": "PARA LLEVAR",
    "PICKUP": "POR RECOGER",
    "INTERNAL_CONSUMPTION": "CONSUMO PROPIO",
}

HALF_SIDE_LABELS: dict[str, str] = {
    "FULL": "",
    "FIRST_HALF": "1ra mitad",
    "SECOND_HALF": "2da mitad",
}

PREP_STATE_LABELS: dict[str, str] = {
    "UNBAKED": "Pool sin hornear",
    "BAKED": "Pool horneada",
}

CUSTOMER_TICKET_LEGEND = "NOTA DE PEDIDO - SIN VALIDEZ TRIBUTARIA"
GARLIC_BREAD_NOTICE = "INCLUYE PAN AL AJO"


def format_order_number(order_number: int) -> str:
    return f"#{order_number:02d}"


def _build_kitchen_modifiers(item: OrderItemResponse) -> list[str]:
    """Build non-monetary modifier descriptions for the kitchen comanda."""
    modifiers: list[str] = []
    if item.resold_prep_state is not None:
        modifiers.append(PREP_STATE_LABELS[item.resold_prep_state])

    custom_by_side: dict[str, list[str]] = {"FULL": [], "FIRST_HALF": [], "SECOND_HALF": []}
    for ing in item.ingredients:
        if ing.selection_type == "CUSTOM_BASE":
            custom_by_side.setdefault(ing.half_side, []).append(ing.ingredient_name)

    if custom_by_side["FULL"]:
        modifiers.append("Base: " + ", ".join(custom_by_side["FULL"]))
    if custom_by_side["FIRST_HALF"]:
        modifiers.append("Base 1ra mitad: " + ", ".join(custom_by_side["FIRST_HALF"]))
    if custom_by_side["SECOND_HALF"]:
        modifiers.append("Base 2da mitad: " + ", ".join(custom_by_side["SECOND_HALF"]))

    if item.extra_cheese_qty > 0:
        modifiers.append(f"Queso extra x{item.extra_cheese_qty}")

    for ing in item.ingredients:
        if ing.selection_type == "EXTRA_INGREDIENT":
            side_prefix = (
                f" ({HALF_SIDE_LABELS[ing.half_side]})" if ing.half_side != "FULL" else ""
            )
            modifiers.append(f"Extra: {ing.ingredient_name}{side_prefix} x{ing.quantity}")

    return modifiers


def _build_customer_modifiers(item: OrderItemResponse, *, is_internal: bool) -> list[str]:
    """Build priced modifier descriptions for the customer ticket."""
    modifiers: list[str] = []
    custom_names: list[str] = []
    for ing in item.ingredients:
        if ing.selection_type == "CUSTOM_BASE":
            prefix = f"{HALF_SIDE_LABELS[ing.half_side]}: " if ing.half_side != "FULL" else ""
            custom_names.append(f"{prefix}{ing.ingredient_name}")
    if custom_names:
        modifiers.append("Ingredientes: " + ", ".join(custom_names))

    if item.extra_cheese_qty > 0:
        cheese_subtotal = Decimal(item.extra_cheese_unit_price) * item.extra_cheese_qty
        price_tag = "" if is_internal else f" (+S/ {cheese_subtotal:.2f})"
        modifiers.append(f"Queso extra x{item.extra_cheese_qty}{price_tag}")

    for ing in item.ingredients:
        if ing.selection_type == "EXTRA_INGREDIENT":
            side_tag = f" ({HALF_SIDE_LABELS[ing.half_side]})" if ing.half_side != "FULL" else ""
            ing_subtotal = Decimal(ing.unit_price_snapshot) * ing.quantity
            price_tag = "" if is_internal else f" (+S/ {ing_subtotal:.2f})"
            modifiers.append(f"Extra {ing.ingredient_name}{side_tag} x{ing.quantity}{price_tag}")

    return modifiers


def build_kitchen_ticket(
    order: Order,
    items: list[OrderItemResponse],
) -> KitchenTicketDTO:
    """Build 58 mm kitchen comanda payload strictly free of any price fields."""
    lines = [
        KitchenTicketLineDTO(
            quantity=item.quantity,
            title=item.item_name_snapshot,
            size_code=item.size_code,
            is_half_and_half=item.second_product_variant_id is not None,
            is_resold_pool_item=item.resold_from_resellable_id is not None,
            prep_state=item.resold_prep_state,
            extra_cheese_qty=item.extra_cheese_qty,
            modifiers=_build_kitchen_modifiers(item),
        )
        for item in items
    ]
    return KitchenTicketDTO(
        order_number=order.order_number,
        formatted_order_number=format_order_number(order.order_number),
        business_date=order.business_date,
        created_at=order.created_at,
        order_type=order.order_type,  # type: ignore[arg-type]
        order_type_label=ORDER_TYPE_LABELS[order.order_type],
        customer_name=order.customer_name,
        includes_garlic_bread=order.includes_garlic_bread,
        garlic_bread_notice=GARLIC_BREAD_NOTICE if order.includes_garlic_bread else None,
        customer_note=order.customer_note,
        lines=lines,
    )


def build_customer_ticket(
    order: Order,
    items: list[OrderItemResponse],
    *,
    amount_paid: Decimal,
    balance_due: Decimal,
) -> CustomerTicketDTO:
    """Build 58 mm customer note payload with global discount line and payment stamp."""
    is_internal = order.order_type == "INTERNAL_CONSUMPTION"
    discount = Decimal(order.discount_amount)
    discount_line = f"Descuento global: -S/ {discount:.2f}" if discount > Decimal("0.00") else None
    stamp = "PAGADO" if order.payment_status == "PAID" else "PENDIENTE DE PAGO"

    lines = [
        CustomerTicketLineDTO(
            quantity=item.quantity,
            description=item.item_name_snapshot,
            unit_price=Decimal(item.unit_price_snapshot),
            modifiers=_build_customer_modifiers(item, is_internal=is_internal),
            line_total=Decimal(item.line_total),
        )
        for item in items
    ]
    return CustomerTicketDTO(
        header_legend=CUSTOMER_TICKET_LEGEND,
        order_number=order.order_number,
        formatted_order_number=format_order_number(order.order_number),
        business_date=order.business_date,
        created_at=order.created_at,
        order_type=order.order_type,  # type: ignore[arg-type]
        order_type_label=ORDER_TYPE_LABELS[order.order_type],
        customer_name=order.customer_name,
        customer_dni=order.customer_dni,
        includes_garlic_bread=order.includes_garlic_bread,
        customer_note=order.customer_note,
        lines=lines,
        subtotal_amount=Decimal(order.subtotal_amount),
        discount_amount=discount,
        discount_line=discount_line,
        discount_reason=order.discount_reason,
        total_amount=Decimal(order.total_amount),
        payment_status=order.payment_status,  # type: ignore[arg-type]
        payment_stamp=stamp,  # type: ignore[arg-type]
        amount_paid=amount_paid,
        balance_due=balance_due,
    )
