from __future__ import annotations

import asyncio

from app.logging import configure_logging, get_logger
from app.telethon_client.runtime import TelethonInboundWorker


def main() -> None:
    configure_logging(service_name="telethon-worker")
    logger = get_logger(__name__)
    worker = TelethonInboundWorker()

    try:
        asyncio.run(worker.run())
    except RuntimeError as exc:
        logger.error("telethon worker failed to start", extra={"error": str(exc)})
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
