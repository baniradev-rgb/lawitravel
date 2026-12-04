import os, tempfile
import pytest


@pytest.fixture(scope='session')
def pg_server():
    """A real Postgres. Uses LAWI_TEST_DATABASE_URL if set (for example the docker-compose one),
    otherwise an embedded server from the pgserver package. Skips if neither is available."""
    url = os.getenv('LAWI_TEST_DATABASE_URL')
    if url:
        yield url
        return
    try:
        import pgserver
    except ImportError:
        pytest.skip('no Postgres: set LAWI_TEST_DATABASE_URL or pip install pgserver')
    d = tempfile.mkdtemp(prefix='lawi_pg_')
    srv = pgserver.get_server(d, cleanup_mode='delete')
    yield srv.get_uri()
    srv.cleanup()


@pytest.fixture
def pg_url(pg_server):
    """Fresh public schema for every test."""
    import psycopg
    with psycopg.connect(pg_server, autocommit=True) as c:
        c.execute('drop schema if exists public cascade')
        c.execute('create schema public')
    return pg_server
