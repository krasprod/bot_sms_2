from __future__ import annotations

import asyncio

from app.bot.runtime import OwnerBotWorker


def main() -> None:
    asyncio.run(OwnerBotWorker().run())


if __name__ == "__main__":
    main()
