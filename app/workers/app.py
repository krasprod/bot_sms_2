from __future__ import annotations

from app.logging import configure_logging, get_logger


def main() -> None:
    configure_logging(service_name="background-worker")
    logger = get_logger(__name__)
    logger.info("not implemented")


if __name__ == "__main__":
    main()
