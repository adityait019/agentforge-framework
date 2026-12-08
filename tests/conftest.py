import pytest

from tests.backends import close_redis, open_postgres, open_redis


@pytest.fixture
async def pg_db():
    db = await open_postgres()
    yield db
    await db.close()


@pytest.fixture
async def pg_db_memory():
    """Postgres with the memory table, for 64-dimension (HashEmbedder) vectors."""
    db = await open_postgres(dimensions=64)
    yield db
    await db.close()


@pytest.fixture(params=["memory", "redis", "postgres"])
async def sessions(request):
    """The same tests run against every session store."""
    from agentforge.sessions import InMemorySessionService
    from agentforge.storage.postgres import PostgresSessionService

    if request.param == "memory":
        yield InMemorySessionService()
    elif request.param == "redis":
        svc = await open_redis()
        yield svc
        await close_redis(svc)
    else:
        db = await open_postgres()
        yield PostgresSessionService(db)
        await db.close()


@pytest.fixture(params=["redis", "postgres"])
async def persistent_sessions(request):
    """Only the stores that can detect another writer and survive a restart."""
    from agentforge.storage.postgres import PostgresSessionService

    if request.param == "redis":
        svc = await open_redis()
        yield svc
        await close_redis(svc)
    else:
        db = await open_postgres()
        yield PostgresSessionService(db)
        await db.close()
