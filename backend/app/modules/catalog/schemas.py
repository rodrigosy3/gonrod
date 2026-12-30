from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)

TWO_PLACES = Decimal("0.01")

MoneyDecimal = Annotated[
    Decimal,
    PlainSerializer(lambda v: f"{Decimal(v).quantize(TWO_PLACES):.2f}", return_type=str),
]
PriceInput = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]

ProductCategory = Literal["PIZZA", "CUSTOM_PIZZA", "BEVERAGE", "BOX_EXTRA"]
SizeCode = Literal["PERSONAL", "MEDIUM", "FAMILIAR"]
PortionCode = Literal["PERSONAL", "MEDIUM", "FAMILIAR", "EXTRA_PORTION"]
StockUnit = Literal["GRAMS", "UNITS"]

# Extra cheese is priced globally, not per ingredient (handoff 02, section 4)
EXTRA_CHEESE_PRICE = Decimal("5.00")


class VariantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    size_code: SizeCode | None
    price: MoneyDecimal
    is_active: bool


class ProductResponse(BaseModel):
    id: UUID
    category: ProductCategory
    name: str
    is_customizable: bool
    included_ingredients_limit: int
    sort_order: int
    is_active: bool
    variants: list[VariantResponse]
    base_ingredient_ids: list[UUID]


class IngredientStandardItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    portion_code: PortionCode
    standard_qty: int = Field(ge=0)


class IngredientResponse(BaseModel):
    id: UUID
    name: str
    is_custom_option: bool
    is_extra_option: bool
    extra_price: MoneyDecimal
    tracks_stock: bool
    stock_unit: StockUnit
    current_stock: int
    min_stock_alert: int
    notify_low_stock: bool
    is_active: bool
    standards: list[IngredientStandardItem]


class CatalogResponse(BaseModel):
    products: list[ProductResponse]
    ingredients: list[IngredientResponse]
    extra_cheese_price: MoneyDecimal


class VariantCreateItem(BaseModel):
    size_code: SizeCode | None = None
    price: PriceInput


class ProductCreateRequest(BaseModel):
    category: ProductCategory
    name: str = Field(min_length=1, max_length=100)
    is_customizable: bool = False
    included_ingredients_limit: int = Field(default=0, ge=0)
    sort_order: int = 0
    is_active: bool = True
    base_ingredient_ids: list[UUID] = Field(default_factory=list)
    variants: list[VariantCreateItem] = Field(min_length=1)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El nombre no puede estar vacío.")
        return cleaned

    @model_validator(mode="after")
    def _validate_variants(self) -> "ProductCreateRequest":
        sizes = [variant.size_code for variant in self.variants]
        if len(set(sizes)) != len(sizes):
            raise ValueError("No se permiten variantes duplicadas por tamaño.")
        if self.category == "BEVERAGE":
            if len(sizes) != 1 or sizes[0] is not None:
                raise ValueError("Las bebidas requieren una única variante sin tamaño.")
        elif any(size is None for size in sizes):
            raise ValueError("Las variantes de este producto requieren size_code.")
        if self.category == "CUSTOM_PIZZA" and not self.is_customizable:
            raise ValueError("CUSTOM_PIZZA requiere is_customizable = true.")
        if self.category != "CUSTOM_PIZZA" and self.included_ingredients_limit != 0:
            raise ValueError("included_ingredients_limit solo aplica a CUSTOM_PIZZA.")
        return self


class ProductUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    is_customizable: bool | None = None
    included_ingredients_limit: int | None = Field(default=None, ge=0)
    sort_order: int | None = None
    is_active: bool | None = None
    base_ingredient_ids: list[UUID] | None = None

    @model_validator(mode="after")
    def _require_any_field(self) -> "ProductUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("Debe indicar al menos un campo a modificar.")
        return self


class VariantUpdateRequest(BaseModel):
    price: PriceInput | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _require_any_field(self) -> "VariantUpdateRequest":
        if self.price is None and self.is_active is None:
            raise ValueError("Debe indicar price y/o is_active.")
        return self


class IngredientCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    is_custom_option: bool = False
    is_extra_option: bool = False
    extra_price: PriceInput = Decimal("2.00")
    tracks_stock: bool = False
    stock_unit: StockUnit = "GRAMS"
    min_stock_alert: int = Field(default=0, ge=0)
    notify_low_stock: bool = False

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("El nombre no puede estar vacío.")
        return cleaned


class IngredientUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    is_custom_option: bool | None = None
    is_extra_option: bool | None = None
    extra_price: PriceInput | None = None
    tracks_stock: bool | None = None
    stock_unit: StockUnit | None = None
    min_stock_alert: int | None = Field(default=None, ge=0)
    notify_low_stock: bool | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _require_any_field(self) -> "IngredientUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("Debe indicar al menos un campo a modificar.")
        return self


class IngredientStandardsUpdateRequest(BaseModel):
    standards: list[IngredientStandardItem]

    @model_validator(mode="after")
    def _unique_portions(self) -> "IngredientStandardsUpdateRequest":
        codes = [item.portion_code for item in self.standards]
        if len(set(codes)) != len(codes):
            raise ValueError("No se permiten porciones duplicadas.")
        return self
