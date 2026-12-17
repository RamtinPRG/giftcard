from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from giftcard.catalog.contracts import ProductNotFound
from giftcard.catalog.service import CatalogService, ProductData, StaleProductVersion
from giftcard.config import BACKEND_DIR, Settings
from giftcard.identity.contracts import Role
from giftcard.identity.service import IdentityService
from giftcard.main import create_app
from giftcard.shared.domain.clock import SystemClock
from giftcard.shared.infrastructure.database import (
    create_database_engine,
    create_session_factory,
)

PASSWORD = "a secure test password"
PRODUCT = {"name": "Demo card", "price_cents": 4900, "denomination_cents": 5000}
CatalogFixture = tuple[TestClient, CatalogService, dict[str, str], dict[str, str]]


@pytest.fixture
def catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[CatalogFixture]:
    url = f"sqlite:///{tmp_path / 'catalog.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "head")
    settings = Settings(database_url=url)
    engine = create_database_engine(settings)
    try:
        factory = create_session_factory(engine)
        identity = IdentityService(factory, SystemClock())
        identity.register("admin@example.com", PASSWORD, role=Role.ADMIN)
        identity.register("buyer@example.com", PASSWORD)
        admin = identity.login("admin@example.com", PASSWORD).token
        buyer = identity.login("buyer@example.com", PASSWORD).token
        with TestClient(create_app(settings)) as client:
            yield (
                client,
                CatalogService(factory),
                {"Authorization": f"Bearer {admin}"},
                {"Authorization": f"Bearer {buyer}"},
            )
    finally:
        engine.dispose()


def test_catalog_permissions_and_visibility(catalog: CatalogFixture) -> None:
    client, _, admin, buyer = catalog
    assert client.get("/products").json() == []
    assert client.post("/admin/products", json=PRODUCT).status_code == 401
    denied = client.post("/admin/products", json=PRODUCT, headers=buyer)
    assert denied.status_code == 403
    response = client.post("/admin/products", json=PRODUCT, headers=admin)
    assert response.status_code == 201, response.text
    product = response.json()
    assert product["version"] == 1 and product["currency"] == "EUR"
    path = f"/products/{product['product_id']}"
    assert client.get(path).json() == product
    assert client.get("/products").json() == [product]
    assert client.get("/admin/products", headers=buyer).status_code == 403
    update = {**PRODUCT, "active": False, "expected_version": 1}
    assert client.put(f"/admin{path}", json=update, headers=buyer).status_code == 403
    response = client.put(f"/admin{path}", json=update, headers=admin)
    assert response.status_code == 200 and response.json()["version"] == 2
    assert client.get(path).status_code == 404
    assert client.get("/products").json() == []
    assert client.get("/admin/products", headers=admin).json() == [response.json()]


@pytest.mark.parametrize(
    "invalid",
    [
        {"price_cents": 0},
        {"denomination_cents": -1},
        {"price_cents": 1.5},
        {"price_cents": True},
        {"price_cents": "4900"},
        {"price_cents": 10**12},
        {"active": "false"},
        {"name": "   "},
        {"currency": "USD"},
        {"version": 2},
    ],
)
def test_invalid_product_input(
    catalog: CatalogFixture, invalid: dict[str, object]
) -> None:
    client, _, admin, _ = catalog
    response = client.post(
        "/admin/products", json={**PRODUCT, **invalid}, headers=admin
    )
    assert response.status_code == 422, response.text
    assert client.get("/products").json() == []


def test_versioning_and_immutable_quotes(catalog: CatalogFixture) -> None:
    client, service, admin, _ = catalog
    original = service.create_product(ProductData("Demo", 4900, 5000))
    other = service.create_product(ProductData("Other", 900, 1000, False))
    pid = original.product_id
    old = service.get_price_quotes([pid, other.product_id, pid])
    assert old[pid].price_cents == 4900
    assert not old[other.product_id].active
    assert service.get_price_quotes([]) == {}
    with pytest.raises(ProductNotFound):
        service.get_price_quotes([pid, uuid4()])
    path = f"/admin/products/{pid}"
    body = {**PRODUCT, "name": "Demo", "active": True, "expected_version": 1}
    assert client.put(path, json=body, headers=admin).json()["version"] == 1
    body["price_cents"] = 4500
    result = client.put(path, json=body, headers=admin)
    assert result.status_code == 200 and result.json()["version"] == 2
    assert client.put(path, json=body, headers=admin).status_code == 409
    assert service.get_price_quote(pid).price_cents == 4500
    assert old[pid].price_cents == 4900 and old[pid].version == 1
    changed = service.update_product(
        pid, ProductData("Demo", 4500, 6000), expected_version=2
    )
    assert changed.version == 3
    changed = service.update_product(
        pid, ProductData("Renamed", 4500, 6000), expected_version=3
    )
    assert changed.version == 4
    missing = client.put(f"/admin/products/{uuid4()}", json=body, headers=admin)
    assert missing.status_code == 404


def test_concurrent_updates_do_not_lose_changes(catalog: CatalogFixture) -> None:
    _, service, _, _ = catalog
    product = service.create_product(ProductData("Concurrent", 1000, 1000))
    barrier = Barrier(2)

    def write(price: int) -> str:
        barrier.wait(timeout=5)
        try:
            service.update_product(
                product.product_id,
                ProductData("Concurrent", price, 1000),
                expected_version=1,
            )
        except StaleProductVersion:
            return "stale"
        return "updated"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write, [1200, 1300])) == ["stale", "updated"]
    current = service.get_product(product.product_id)
    assert current.version == 2 and current.price_cents in {1200, 1300}


def test_catalog_migration_matches_models_and_preserves_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'catalog_migration.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "0001_identity")
    engine = create_database_engine(Settings(database_url=url))
    try:
        factory = create_session_factory(engine)
        identity = IdentityService(factory, SystemClock())
        principal = identity.register("buyer@example.com", PASSWORD)
        command.upgrade(config, "head")
        command.check(config)
        assert "catalog_products" in inspect(engine).get_table_names()
        command.downgrade(config, "0001_identity")
        assert "catalog_products" not in inspect(engine).get_table_names()
        token = identity.login("buyer@example.com", PASSWORD).token
        assert identity.authenticate(token) == principal
    finally:
        engine.dispose()
