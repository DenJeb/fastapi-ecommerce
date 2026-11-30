import sqlalchemy.exc
import sqlalchemy.ext.asyncio

import app.core.exceptions
import app.modules.cart.models as cart_models
import app.modules.cart.repository


class CartService:
    def __init__(self, session: sqlalchemy.ext.asyncio.AsyncSession):
        self.session = session
        self.repository = app.modules.cart.repository.CartRepository(session)

    async def get_or_create(self, user_id: int) -> cart_models.Cart:
        cart = await self.repository.get_by_user_id(user_id)
        if cart is not None:
            return cart

        cart = cart_models.Cart(user_id=user_id, items=[])
        self.repository.add(cart)

        try:
            await self.session.commit()
        except sqlalchemy.exc.IntegrityError:
            # 首次并发访问，另一个请求已创建购物车
            await self.session.rollback()
            cart = await self.repository.get_by_user_id(user_id)
            if cart is None:
                raise
        return cart

    async def _get_locked_cart(self, user_id: int) -> cart_models.Cart:
        # 确保购物车存在；首次并发创建由 get_or_create 处理
        await self.get_or_create(user_id)
        cart = await self.repository.get_by_user_id_for_update(user_id)
        if cart is None:
            raise app.core.exceptions.ResourceNotFoundException(
                "购物车不存在。"
            )
        return cart

    async def add_item(
        self,
        user_id: int,
        variant_id: int,
        quantity: int,
    ) -> cart_models.Cart:
        self._validate_quantity(quantity)

        variant = await self.repository.get_available_variant(variant_id)
        if variant is None:
            raise app.core.exceptions.ResourceNotFoundException(
                "商品 SKU 当前不可售。"
            )

        cart = await self._get_locked_cart(user_id)
        items = await self.repository.get_items_for_update(cart.id)

        item = next(
            (
                cart_item
                for cart_item in items
                if cart_item.variant_id == variant_id
            ),
            None,
        )
        if item is None:
            self.session.add(
                cart_models.CartItem(
                    cart_id=cart.id,
                    variant_id=variant_id,
                    quantity=quantity,
                )
            )
        else:
            item.quantity += quantity

        await self.session.commit()
        await self.session.refresh(cart, attribute_names=["items"])
        return cart

    async def update_item(
        self,
        user_id: int,
        item_id: int,
        quantity: int,
    ) -> cart_models.Cart:
        self._validate_quantity(quantity)

        cart = await self._get_locked_cart(user_id)
        items = await self.repository.get_items_for_update(cart.id)
        item = next(
            (cart_item for cart_item in items if cart_item.id == item_id),
            None,
        )
        if item is None:
            raise app.core.exceptions.ResourceNotFoundException(
                "购物车项不存在。"
            )

        item.quantity = quantity
        await self.session.commit()
        await self.session.refresh(cart, attribute_names=["items"])
        return cart

    async def remove_item(
        self, user_id: int, item_id: int
    ) -> cart_models.Cart:
        cart = await self._get_locked_cart(user_id)
        items = await self.repository.get_items_for_update(cart.id)
        item = next(
            (cart_item for cart_item in items if cart_item.id == item_id),
            None,
        )
        if item is None:
            raise app.core.exceptions.ResourceNotFoundException(
                "购物车项不存在。"
            )

        await self.session.delete(item)
        await self.session.commit()
        await self.session.refresh(cart, attribute_names=["items"])
        return cart
    
    @staticmethod
    def _validate_quantity(quantity: int) -> None:
        if quantity <= 0:
            raise app.core.exceptions.BadRequestException(
                "数量必须为正整数。",
                code="INVALID_QUANTITY",
            )