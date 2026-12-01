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
    return response.json()


def create_payment(client, headers, order_id):
    return client.post(
        f"/api/v1/orders/{order_id}/payments",
        headers=headers,
    )


def simulate(client, headers, payment_id, result):
    return client.post(
        f"/api/v1/payments/{payment_id}/simulate-result",
        headers=headers,
        json={"result": result},
    )


def refund(client, headers, payment_id):
    return client.post(
        f"/api/v1/admin/payments/{payment_id}/refund",
        headers=headers,
    )


def place_paid_order(client, admin_headers, user_headers):
    order = place_order(client, admin_headers, user_headers)
    payment = create_payment(client, user_headers, order["id"]).json()
    response = simulate(client, user_headers, payment["id"], "SUCCESS")
    assert response.status_code == 200
    return order, payment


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


def test_create_payment(client, admin_headers, user_headers):
    order = place_order(client, admin_headers, user_headers)

    response = create_payment(client, user_headers, order["id"])

    assert response.status_code == 201
    body = response.json()
    assert body["order_id"] == order["id"]
    assert body["payment_no"].startswith("PAY-")
    assert body["method"] == "MOCK"
    assert body["status"] == "PENDING"
    assert body["amount"] == "20.00"


def test_create_payment_returns_existing_pending(
    client, admin_headers, user_headers
):
    order = place_order(client, admin_headers, user_headers)

    first = create_payment(client, user_headers, order["id"])
    assert first.status_code == 201
    first_body = first.json()

    second = create_payment(client, user_headers, order["id"])
    assert second.status_code == 200
    assert second.json()["id"] == first_body["id"]


def test_payment_success_confirms_inventory_and_marks_order_paid(
    client, admin_headers, user_headers
):
    order = place_order(client, admin_headers, user_headers)
    payment = create_payment(client, user_headers, order["id"]).json()

    response = simulate(
        client, user_headers, payment["id"], "SUCCESS"
    )

    assert response.status_code == 200
    assert response.json()["status"] == "SUCCEEDED"

    response = client.get(
        "/api/v1/admin/inventory",
        headers=admin_headers,
    )
    inventory = response.json()["items"][0]
    assert inventory["on_hand"] == 3
    assert inventory["reserved"] == 0
    assert inventory["available"] == 3

    response = client.get(
        f"/api/v1/orders/{order['id']}",
        headers=user_headers,
    )
    body = response.json()
    assert body["status"] == "PAID"
    assert "PAID" in [
        event["to_status"] for event in body["events"]
    ]


def test_payment_success_is_idempotent(
    client, admin_headers, user_headers
):
    order = place_order(client, admin_headers, user_headers)
    payment = create_payment(client, user_headers, order["id"]).json()

    first = simulate(client, user_headers, payment["id"], "SUCCESS")
    assert first.status_code == 200

    second = simulate(client, user_headers, payment["id"], "SUCCESS")
    assert second.status_code == 200
    assert second.json()["status"] == "SUCCEEDED"

    response = client.get(
        "/api/v1/admin/inventory",
        headers=admin_headers,
    )
    inventory = response.json()["items"][0]
    assert inventory["on_hand"] == 3
    assert inventory["reserved"] == 0


def test_payment_failure_keeps_order_pending(
    client, admin_headers, user_headers
):
    order = place_order(client, admin_headers, user_headers)
    payment = create_payment(client, user_headers, order["id"]).json()

    response = simulate(client, user_headers, payment["id"], "FAILURE")

    assert response.status_code == 200
    assert response.json()["status"] == "FAILED"

    response = client.get(
        f"/api/v1/orders/{order['id']}",
        headers=user_headers,
    )
    assert response.json()["status"] == "PENDING_PAYMENT"

    response = client.get(
        "/api/v1/admin/inventory",
        headers=admin_headers,
    )
    inventory = response.json()["items"][0]
    assert inventory["reserved"] == 2
    assert inventory["on_hand"] == 5


def test_cannot_succeed_failed_payment(
    client, admin_headers, user_headers
):
    order = place_order(client, admin_headers, user_headers)
    payment = create_payment(client, user_headers, order["id"]).json()

    assert simulate(
        client, user_headers, payment["id"], "FAILURE"
    ).status_code == 200

    response = simulate(client, user_headers, payment["id"], "SUCCESS")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PAYMENT_NOT_PENDING"

    response = client.get(
        f"/api/v1/orders/{order['id']}",
        headers=user_headers,
    )
    assert response.json()["status"] == "PENDING_PAYMENT"


def test_simulate_result_rejects_non_owner(
    client, admin_headers, user_headers
):
    order = place_order(client, admin_headers, user_headers)
    payment = create_payment(client, user_headers, order["id"]).json()
    other_headers = register_other_user(client)

    response = simulate(
        client, other_headers, payment["id"], "SUCCESS"
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_create_payment_requires_authentication(client):
    response = client.post("/api/v1/orders/1/payments")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_admin_can_fulfill_paid_order(
    client, admin_headers, user_headers
):
    order = place_order(client, admin_headers, user_headers)
    payment = create_payment(client, user_headers, order["id"]).json()
    assert simulate(
        client, user_headers, payment["id"], "SUCCESS"
    ).status_code == 200

    response = client.post(
        f"/api/v1/admin/orders/{order['id']}/fulfill",
        headers=admin_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "FULFILLED"
    assert "FULFILLED" in [
        event["to_status"] for event in body["events"]
    ]


def test_cannot_fulfill_pending_order(
    client, admin_headers, user_headers
):
    order = place_order(client, admin_headers, user_headers)

    response = client.post(
        f"/api/v1/admin/orders/{order['id']}/fulfill",
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ORDER_NOT_FULFILLABLE"


def test_fulfill_requires_admin(
    client, admin_headers, user_headers
):
    order = place_order(client, admin_headers, user_headers)

    response = client.post(
        f"/api/v1/admin/orders/{order['id']}/fulfill",
        headers=user_headers,
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


def test_admin_can_refund_paid_order(client, admin_headers, user_headers):
    order, payment = place_paid_order(
        client, admin_headers, user_headers
    )

    response = refund(client, admin_headers, payment["id"])

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "REFUNDED"
    assert body["amount"] == "20.00"

    response = client.get(
        f"/api/v1/orders/{order['id']}",
        headers=user_headers,
    )
    order_body = response.json()
    assert order_body["status"] == "REFUNDED"
    refund_events = [
        event
        for event in order_body["events"]
        if event["to_status"] == "REFUNDED"
    ]
    assert len(refund_events) == 1
    assert refund_events[0]["from_status"] == "PAID"
    assert refund_events[0]["actor_user_id"] is not None

    response = client.get(
        "/api/v1/admin/inventory",
        headers=admin_headers,
    )
    inventory = response.json()["items"][0]
    assert inventory["on_hand"] == 3
    assert inventory["reserved"] == 0


def test_refund_is_idempotent(client, admin_headers, user_headers):
    order, payment = place_paid_order(
        client, admin_headers, user_headers
    )

    first = refund(client, admin_headers, payment["id"])
    assert first.status_code == 200

    second = refund(client, admin_headers, payment["id"])
    assert second.status_code == 200
    assert second.json()["id"] == payment["id"]
    assert second.json()["status"] == "REFUNDED"

    response = client.get(
        f"/api/v1/orders/{order['id']}",
        headers=user_headers,
    )
    refund_events = [
        event
        for event in response.json()["events"]
        if event["to_status"] == "REFUNDED"
    ]
    assert len(refund_events) == 1


def test_refund_requires_admin(client, admin_headers, user_headers):
    _, payment = place_paid_order(
        client, admin_headers, user_headers
    )

    response = refund(client, user_headers, payment["id"])

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"


def test_refund_rejects_pending_payment(
    client, admin_headers, user_headers
):
    order = place_order(client, admin_headers, user_headers)
    payment = create_payment(
        client, user_headers, order["id"]
    ).json()

    response = refund(client, admin_headers, payment["id"])

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PAYMENT_NOT_REFUNDABLE"

    response = client.get(
        f"/api/v1/orders/{order['id']}",
        headers=user_headers,
    )
    assert response.json()["status"] == "PENDING_PAYMENT"


def test_refunded_payment_cannot_be_simulated(
    client, admin_headers, user_headers
):
    order, payment = place_paid_order(
        client, admin_headers, user_headers
    )
    assert refund(
        client, admin_headers, payment["id"]
    ).status_code == 200

    response = simulate(
        client, user_headers, payment["id"], "FAILURE"
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PAYMENT_ALREADY_REFUNDED"

    response = client.get(
        f"/api/v1/orders/{order['id']}",
        headers=user_headers,
    )
    body = response.json()
    assert body["status"] == "REFUNDED"
    assert len(
        [
            event
            for event in body["events"]
            if event["to_status"] == "REFUNDED"
        ]
    ) == 1