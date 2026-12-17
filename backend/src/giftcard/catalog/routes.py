from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from giftcard.catalog.contracts import ProductNotFound
from giftcard.catalog.service import (
    MAX_AMOUNT_CENTS,
    CatalogService,
    ProductData,
    ProductView,
    StaleProductVersion,
)
from giftcard.identity.routes import AdminPrincipal
from giftcard.shared.domain.errors import InvariantViolation

router = APIRouter(tags=["catalog"])


class ProductInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=120)
    price_cents: int = Field(strict=True, gt=0, le=MAX_AMOUNT_CENTS)
    denomination_cents: int = Field(strict=True, gt=0, le=MAX_AMOUNT_CENTS)
    active: bool = Field(default=True, strict=True)

    def to_data(self) -> ProductData:
        return ProductData(
            name=self.name,
            price_cents=self.price_cents,
            denomination_cents=self.denomination_cents,
            active=self.active,
        )


class ProductUpdate(ProductInput):
    active: bool = Field(strict=True)
    expected_version: int = Field(strict=True, ge=1, le=2**63 - 1)


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_id: UUID
    name: str
    price_cents: int
    denomination_cents: int
    active: bool
    version: int
    currency: Literal["EUR"]


def get_catalog(request: Request) -> CatalogService:
    return cast(CatalogService, request.app.state.catalog)


Catalog = Annotated[CatalogService, Depends(get_catalog)]


def _response(product: ProductView) -> ProductResponse:
    return ProductResponse.model_validate(product)


@router.get("/products")
def list_products(service: Catalog) -> list[ProductResponse]:
    return [_response(product) for product in service.list_products()]


@router.get("/products/{product_id}")
def get_product(product_id: UUID, service: Catalog) -> ProductResponse:
    try:
        return _response(service.get_product(product_id))
    except ProductNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/admin/products")
def list_all_products(
    service: Catalog, principal: AdminPrincipal
) -> list[ProductResponse]:
    return [
        _response(product) for product in service.list_products(include_inactive=True)
    ]


@router.post("/admin/products", status_code=201)
def create_product(
    data: ProductInput, service: Catalog, principal: AdminPrincipal
) -> ProductResponse:
    try:
        return _response(service.create_product(data.to_data()))
    except InvariantViolation as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/admin/products/{product_id}")
def update_product(
    product_id: UUID,
    data: ProductUpdate,
    service: Catalog,
    principal: AdminPrincipal,
) -> ProductResponse:
    try:
        return _response(
            service.update_product(
                product_id, data.to_data(), expected_version=data.expected_version
            )
        )
    except ProductNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except StaleProductVersion as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except InvariantViolation as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
