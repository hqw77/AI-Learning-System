"""一次性执行 MySQL 建库建表; 与启动时的自动初始化共用 core.db.init_mysql, 重复执行安全(全是 IF NOT EXISTS). """

from __future__ import annotations

import asyncio

from app.core.db import close_mysql_pool, init_mysql


async def main() -> None:
    await init_mysql()
    # 用完显式关池: 脚本紧接着退出, 不关连接只能等进程结束时被强断
    await close_mysql_pool()


if __name__ == "__main__":
    asyncio.run(main())