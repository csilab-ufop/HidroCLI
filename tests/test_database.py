# BSD 2-Clause License

# Copyright (c) 2026, base

# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:

# 1. Redistributions of source code must retain the above copyright notice, this
#    list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.

# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
# AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
# IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
# DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
# FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
# DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
# SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
# CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
# OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
# OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

import pytest
from unittest.mock import patch

from hidrocli.database import *
from hidrocli.database import _setup_db

DATABASE_PARAMS = [
    ("hidro.db",  'hidrocli.database.hidro.HIDRO_PATH',  DatabaseType.HIDRO),
    ("client.db", 'hidrocli.database.client.CLIENT_PATH', DatabaseType.CLIENT),
]

@pytest.fixture(params=DATABASE_PARAMS)
def db_connection(tmp_path, request):
    """Create a temporary database connection for testing."""

    filename, _, db_type = request.param
    db_path = str(tmp_path / filename)
    connection = DatabaseConnection(db_path, db_type)
    yield connection
    connection.close()

def test_init_db(tmp_path):
    """TODO."""

    import hidrocli.database.hidro as hidro
    import hidrocli.database.client as client
    assert hidro.HIDRO_DB is None
    assert client.CLIENT_DB is None
    hidro_path  = str(tmp_path / "hidro.db")
    client_path = str(tmp_path / "client.db")
    init_db(hidro_path, client_path)
    assert hidro.HIDRO_DB is not None
    assert client.CLIENT_DB is not None


def test_init_db_creates_parent_directories(tmp_path):
    """init_db creates missing directories for the database files."""

    hidro_path  = str(tmp_path / "hidro" / "hidro.db")
    client_path = str(tmp_path / "client" / "client.db")
    init_db(hidro_path, client_path)
    assert (tmp_path / "hidro").is_dir()
    assert (tmp_path / "client").is_dir()


def test_get_session_returns_session(db_connection):
    """Test that get_session returns a valid session."""

    session = db_connection.get_session()
    assert session is not None
    session.close()


def test_writable_connection_uses_wal(tmp_path):
    """Writable connections use WAL and a long busy timeout."""

    from sqlalchemy import text

    path = str(tmp_path / "client.db")
    connection = DatabaseConnection(path, DatabaseType.CLIENT)
    try:
        with connection.engine.connect() as conn:
            assert conn.execute(
                text("PRAGMA journal_mode")
            ).scalar() == "wal"
            assert conn.execute(
                text("PRAGMA busy_timeout")
            ).scalar() >= 30_000
    finally:
        connection.close()


def test_read_only_connection_reads_and_rejects_writes(tmp_path):
    """A read-only connection can query but cannot commit changes."""

    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError
    from hidrocli.models.client import ClientBase

    path = str(tmp_path / "client.db")
    writer = DatabaseConnection(path, DatabaseType.CLIENT)
    ClientBase.metadata.create_all(writer.engine)
    writer.close()

    connection = DatabaseConnection(path, DatabaseType.CLIENT, read_only=True)
    try:
        with connection.session() as session:
            count = session.execute(
                text("SELECT count(*) FROM Credentials")
            ).scalar()
            assert count == 0

        with pytest.raises(OperationalError):
            with connection.session() as session:
                session.execute(text(
                    "INSERT INTO Credentials (ID, Password) "
                    "VALUES ('user', 'password')"
                ))
                session.commit()
    finally:
        connection.close()


def test_read_only_missing_file_raises(tmp_path):
    """Read-only mode must not create a missing database file."""

    path = tmp_path / "missing.db"
    with pytest.raises(FileNotFoundError):
        DatabaseConnection(str(path), DatabaseType.CLIENT, read_only=True)
    assert not path.exists()


def test_connection_context_manager(tmp_path):
    """DatabaseConnection and session work as context managers."""

    from sqlalchemy import text

    path = str(tmp_path / "client.db")
    with DatabaseConnection(path, DatabaseType.CLIENT) as connection:
        with connection.session() as session:
            assert session.execute(text("SELECT 1")).scalar() == 1


def test_read_only_is_keyword_only(tmp_path):
    """A positional third argument must not silently enable read-only."""

    with pytest.raises(TypeError):
        DatabaseConnection(
            str(tmp_path / "client.db"), DatabaseType.CLIENT, True
        )
