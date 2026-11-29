import asyncio
import sys

import sqlalchemy

import app.db.session
import app.modules.auth.models as auth_models


async def main(email: str) -> None:
    try:
        async with app.db.session.async_session_factory() as session:
            user = await session.scalar(
                sqlalchemy.select(auth_models.User).where(
                    auth_models.User.email == email.lower()
                )
            )
            if user is None:
                print(f"用户不存在：{email}")
                return
            role = await session.scalar(
                sqlalchemy.select(auth_models.Role).where(
                    auth_models.Role.name == "admin"
                )
            )
            if role is None:
                print("管理员角色尚未初始化，请先运行 scripts/seed_roles.py。")
                return

            if any(existing.name == "admin" for existing in user.roles):
                print(f"{email} 已经是管理员。")
                return

            user.roles.append(role)
            await session.commit()
            print(f"已将管理员角色授予 {email}。")
    finally:
        await app.db.session.engine.dispose()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("用法：python scripts/grant_admin.py <邮箱>")
    asyncio.run(main(sys.argv[1]))