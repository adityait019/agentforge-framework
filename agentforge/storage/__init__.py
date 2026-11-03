"""Persistent storage backends. Imported lazily because their drivers are optional:

    pip install "agentforge[postgres]"   # asyncpg   -> PostgresDatabase, sessions, audit, jobs, pgvector memory
    pip install "agentforge[redis]"      # redis-py  -> RedisSessionService
"""
