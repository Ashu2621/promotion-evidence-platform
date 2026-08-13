"""Promotion Evidence Platform API gateway."""

import asyncio
import sys

if sys.platform == "win32":
    # Psycopg async connections require a selector loop on Windows.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from promotion_gateway.app import create_app

__all__ = ["create_app"]
