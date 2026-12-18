import os
from uuid import uuid4

import pytest


@pytest.fixture
def base():
    """Aísla cada prueba en su propio esquema, incluso si comparte la base."""
    url = os.getenv("TEST_DATABASE_URL") or (
        os.getenv("DATABASE_URL") if os.getenv("CI") else None
    )
    if not url:
        if os.getenv("CI"):
            pytest.fail("CI requiere TEST_DATABASE_URL o DATABASE_URL de pruebas")
        pytest.skip("Configura TEST_DATABASE_URL para probar PostgreSQL")

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from adaptadores.postgres import BasePostgreSQL

    nombre = "prueba_" + uuid4().hex
    esquema = sql.Identifier(nombre)
    with psycopg.connect(url, autocommit=True) as conexion:
        if not any(p in conexion.info.dbname.lower() for p in ("test", "prueba")):
            pytest.fail("La base PostgreSQL debe tener 'test' o 'prueba' en su nombre")
        conexion.execute(sql.SQL("CREATE SCHEMA {}").format(esquema))
        try:
            yield BasePostgreSQL(make_conninfo(url, options=f"-c search_path={nombre}"))
        finally:
            conexion.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(esquema))
