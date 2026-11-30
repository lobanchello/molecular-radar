from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from radar.db.session import async_session_maker


async def get_session() -> AsyncIterator[AsyncSession]:
    """Provide a database session for the request."""
    async with async_session_maker() as session:
        yield session


DatabaseSession = Annotated[AsyncSession, Depends(get_session)]
