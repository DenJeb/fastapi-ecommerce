import asyncio

import sqlalchemy
import sqlalchemy.ext.asyncio
import sqlalchemy.pool

import app.db.session
import app.modules.orders.models as order_models


def create_category(client, headers):
    response = client.post(
        "/api/v1/admin/categories",
        headers=headers,
        json={"name": "Books", "slug": "books"},
    )
    assert response.status_code == 201
    return response.json()


def create_product(client, headers, category_id):
    response = client.post(
        "/api/v1/admin/products",
        headers=headers,
        json={
            "category_id": category_id,
            "name": "Book",
            "slug": "book",
            "status": "ACTIVE",
        },
    )
    assert response.status_code == 201
    return response.json()


def create_variant(client, headers, product_id):
    response = client.post(
        f"/api/v1/admin/products/{product_id}/variants",
        headers=headers,
        json={"sku": "SKU-1", "name": "Default", "price": "10.00"},
    )
    assert response.status_code == 201
    return response.json()


def set_stock(client, headers, variant_id, quantity):
    response = client.post(
        f"/api/v1/admin/variants/{variant_id}/inventory-adjustments",
        headers=headers,
        json={"quantity_delta": quantity, "reason": "Initial stock"},
    )
    assert response.status_code == 200


def place_order(client, admin_headers, user_headers, quantity=2):
    category = create_category(client, admin_headers)
    product = create_product(client, admin_headers, category["id"])
    variant = create_variant(client, admin_headers, product["id"])
    set_stock(client, admin_headers, variant["id"], 5)

    response = client.post(
        "/api/v1/cart/items",
        headers=user_headers,
        json={"variant_id": variant["id"], "quantity": quantity},
    )
    assert response.status_code == 200

    response = client.post(
        "/api/v1/checkout/orders",
        headers=user_headers,
    )
    assert response.status_code == 201
    return response.json(), variant


def _run_db(action):
    async def main():
        engine = sqlalchemy.ext.asyncio.create_async_engine(
            app.db.session.database_url,
            poolclass=sqlalchemy.pool.NullPool,
        )
        factory = sqlalchemy.ext.asyncio.async_sessionmaker(
            engine,
            expire_on_commit=False,
        )
        try:
            async with factory() as session:
                await action(session)
        finally:
            await engine.dispose()

    asyncio.run(main())


def set_order_status(order_id: int, status: str) -> None:
    async def action(session):
        order = await session.get(order_models.Order, order_id)
        assert order is not None
        order.status = order_models.OrderStatus(status)
        await session.commit()

    _run_db(action)


def register_other_user(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "other@example.com",
            "username": "other_user",
            "password": "password123",
        },
    )
    assert response.status_code == 201

    response = client.post(
        "/api/v1/auth/login",
        json={
            "identifier": "other@example.com",
            "password": "password123",
        },
    )
    assert response.status_code == 200
    return {
        "Authorization": f"Bearer {response.json()['access_token']}"
    }


def test_list_user_orders(client, admin_headers, user_headers):
    order, _ = place_order(client, admin_headers, user_headers)

    response = client.get("/api/v1/orders", headers=user_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["id"] == order["id"]
    assert item["order_no"] == order["order_no"]
    assert item["status"] == "PENDING_PAYMENT"
    assert item["total_amount"] == "20.00"


def test_get_user_order_detail(client, admin_headers, user_headers):
    order, _ = place_order(client, admin_headers, user_headers)

    response = client.get(
        f"/api/v1/orders/{order['id']}",
        headers=user_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "PENDING_PAYMENT"
    assert len(body["items"]) == 1
    assert body["items"][0]["sku"] == "SKU-1"
    assert len(body["events"]) == 1
    assert body["events"][0]["to_status"] == "PENDING_PAYMENT"


def test_user_cannot_read_other_user_order(
    client, admin_headers, user_headers
):
    order, _ = place_order(client, admin_headers, user_headers)
    other_headers = register_other_user(client)

    response = client.get(
        f"/api/v1/orders/{order['id']}",
        headers=other_headers,
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_cancel_order_releases_inventory(
    client, admin_headers, user_headers
):
    order, _ = place_order(client, admin_headers, user_headers)

    response = client.post(
        f"/api/v1/orders/{order['id']}/cancel",
        headers=user_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "CANCELLED"
    assert body["cancelled_at"] is not None
    assert "CANCELLED" in [
        event["to_status"] for event in body["events"]
    ]

    response = client.get(
        "/api/v1/admin/inventory",
        headers=admin_headers,
    )
    inventory = response.json()["items"][0]
    assert inventory["reserved"] == 0
    assert inventory["on_hand"] == 5
    assert inventory["available"] == 5


def test_cancel_order_is_idempotent(
    client, admin_headers, user_headers
):
    order, _ = place_order(client, admin_headers, user_headers)

    first = client.post(
        f"/api/v1/orders/{order['id']}/cancel",
        headers=user_headers,
    )
    assert first.status_code == 200

    second = client.post(
        f"/api/v1/orders/{order['id']}/cancel",
        headers=user_headers,
    )
    assert second.status_code == 200
    assert second.json()["status"] == "CANCELLED"
    assert len(second.json()["events"]) == 2

    response = client.get(
        "/api/v1/admin/inventory",
        headers=admin_headers,
    )
    assert response.json()["items"][0]["reserved"] == 0


def test_cancel_non_pending_order_is_rejected(
    client, admin_headers, user_headers
):
    order, _ = place_order(client, admin_headers, user_headers)
    set_order_status(order["id"], "PAID")

    response = client.post(
        f"/api/v1/orders/{order['id']}/cancel",
        headers=user_headers,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ORDER_NOT_CANCELLABLE"


def test_admin_can_list_and_filter_orders(
    client, admin_headers, user_headers
):
    place_order(client, admin_headers, user_headers)

    response = client.get(
        "/api/v1/admin/orders",
        headers=admin_headers,
    )
    assert response.status_code == 200
    assert response.json()["total"] == 1

    response = client.get(
        "/api/v1/admin/orders?status=PENDING_PAYMENT",
        headers=admin_headers,
    )
    assert response.json()["total"] == 1

    response = client.get(
        "/api/v1/admin/orders?status=PAID",
        headers=admin_headers,
    )
    assert response.json()["total"] == 0


def test_order_routes_require_auth_and_admin(
    client, user_headers
):
    response = client.get("/api/v1/orders")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"

    response = client.get(
        "/api/v1/admin/orders",
        headers=user_headers,
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"