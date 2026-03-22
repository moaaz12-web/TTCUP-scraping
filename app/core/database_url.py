from __future__ import annotations

from sqlalchemy.engine import URL, make_url


def render_driver_specific_url(database_url: str, drivername: str) -> str:
    url = make_url(database_url).set(drivername=drivername)
    query = dict(url.query)

    if drivername == "postgresql+asyncpg" and "sslmode" in query and "ssl" not in query:
        query["ssl"] = query.pop("sslmode")
    elif drivername in {"postgresql+psycopg", "postgresql"} and "ssl" in query and "sslmode" not in query:
        query["sslmode"] = query.pop("ssl")

    return url.set(query=query).render_as_string(hide_password=False)


def build_database_url(
    *,
    drivername: str,
    username: str,
    password: str,
    host: str,
    port: int,
    database: str,
    ssl: str | None = None,
) -> str:
    query_key = "ssl" if drivername == "postgresql+asyncpg" else "sslmode"
    query = {query_key: ssl} if ssl else None

    return URL.create(
        drivername=drivername,
        username=username,
        password=password,
        host=host,
        port=port,
        database=database,
        query=query,
    ).render_as_string(hide_password=False)
