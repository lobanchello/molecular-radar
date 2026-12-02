"""Compatibility entrypoint: use the new two-provider smoke test."""
import asyncio
from scripts.smoke_hybrid import main

if __name__ == "__main__":
    asyncio.run(main(agent=True))
