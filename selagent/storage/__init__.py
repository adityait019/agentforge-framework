"""Persistent storage backends. Imported lazily because their drivers are optional:

    pip install "selagent[postgres]"   # asyncpg   -> PostgresDatabase, sessions, audit, jobs, pgvector memory
    pip install "selagent[redis]"      # redis-py  -> RedisSessionService
"""
