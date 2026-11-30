# 架构与数据模型

## 1. 模块

```mermaid
flowchart LR
    Client --> API[FastAPI /api/v1]
    API --> Auth[auth / users]
    API --> Catalog[catalog]
    API --> Cart[cart]
    API --> Inventory[inventory]
    API --> Checkout[checkout]
    API --> Orders[orders]
    API --> Payments[payments]

    Checkout --> Cart
    Checkout --> Catalog
    Checkout --> Inventory
    Checkout --> Orders

    Payments --> Orders
    Payments --> Inventory

    Auth --> DB[(MySQL 8)]
    Catalog --> DB
    Cart --> DB
    Inventory --> DB
    Orders --> DB
    Payments --> DB
```

原则：`router -> service -> repository -> database`；事务由 service 控制，repository 不隐式提交。

## 2. ER 图

```mermaid
erDiagram
    USERS ||--o{ USER_ROLES : has
    ROLES ||--o{ USER_ROLES : assigned

    USERS ||--o| CARTS : owns
    CARTS ||--o{ CART_ITEMS : contains
    CART_ITEMS }o--|| PRODUCT_VARIANTS : references

    CATEGORIES ||--o{ CATEGORIES : parent_of
    CATEGORIES ||--o{ PRODUCTS : contains
    PRODUCTS ||--o{ PRODUCT_VARIANTS : has

    PRODUCT_VARIANTS ||--o| INVENTORIES : stocked_as
    INVENTORIES ||--o{ INVENTORY_MOVEMENTS : records

    USERS ||--o{ ORDERS : places
    ORDERS ||--o{ ORDER_ITEMS : contains
    ORDERS ||--o{ ORDER_EVENTS : tracks
    ORDERS ||--o{ PAYMENTS : paid_by
    ORDER_ITEMS }o--o| PRODUCT_VARIANTS : references
```

## 3. 下单事务

```mermaid
sequenceDiagram
    participant U as User
    participant A as FastAPI
    participant D as MySQL

    U->>A: POST /checkout/orders
    A->>D: 读取购物车、商品、SKU
    A->>D: 插入订单、订单明细快照、创建事件
    A->>D: SELECT inventories FOR UPDATE（按 variant_id 排序）
    A->>D: 预留库存 + 写库存流水
    A->>D: 清空购物车
    A->>D: COMMIT
    A-->>U: 订单（PENDING_PAYMENT）
```

## 4. 支付成功

```mermaid
sequenceDiagram
    participant U as User
    participant A as FastAPI
    participant D as MySQL

    U->>A: POST /payments/{id}/simulate-result SUCCESS
    A->>D: SELECT payment FOR UPDATE
    A->>D: SELECT order FOR UPDATE
    A->>D: 确认库存扣减 + 流水（SALE）
    A->>D: 订单 -> PAID，写订单事件
    A->>D: 支付 -> SUCCEEDED
    A->>D: COMMIT
    A-->>U: 支付结果
```

## 5. 并发与幂等

- 库存预留/释放/销售确认使用 `SELECT ... FOR UPDATE`，同一事务内完成检查和更新。
- 多 SKU 操作按 `variant_id` 排序加锁，降低死锁概率。
- 购物车写操作先锁 `carts` 行，再用 `SELECT ... FOR UPDATE` 读取 `cart_items`；同一购物车的写入串行执行，避免并发添加同一 SKU 时唯一约束冲突或数量丢失。
- 订单使用 `Idempotency-Key` + `(user_id, idempotency_key)` 唯一约束；重复请求返回已有订单。
- 支付结果处理锁 payment/order 行，按当前状态做幂等；重复成功不重复扣库存。
- 取消与支付成功通过订单行锁串行化，避免同时推进到两个终态。