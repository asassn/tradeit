"""Bring a scratch SQLite record up to the ORM's columns, additively.

Paper books and decision records are SQLite files an operator names, created by
``Base.metadata.create_all`` rather than by the numbered migrations. ``create_all``
creates a missing table and **never alters one that exists**, so a column added
to the ORM after a file was made is simply absent from it, and the first query
that names the column fails -- on the nightly run, not in a test.

:func:`add_missing_nullable_columns` adds such columns, and only such columns:
nullable, with no default, so the rows already written keep exactly what they
said (a null meaning "nobody recorded this", which is what a column that did
not exist means). Anything else is refused by name rather than guessed: a
missing non-nullable column needs a value for every old row, and inventing one
is what a migration with a written backfill rule is for.

Rejected: running the Alembic chain against these files. They were never at any
revision, so the chain would try to create tables that already exist.
"""

from __future__ import annotations

import sqlalchemy as sa

__all__ = ["add_missing_nullable_columns"]


def add_missing_nullable_columns(engine: sa.Engine, metadata: sa.MetaData) -> list[str]:
    """Add each nullable ORM column the file's existing tables lack.

    Returns ``table.column`` for each one added, so the caller can say what it
    did. A no-op on anything but SQLite, whose schema the migrations own.
    """
    if engine.dialect.name != "sqlite":
        return []
    added: list[str] = []
    inspector = sa.inspect(engine)
    present_tables = set(inspector.get_table_names())
    with engine.begin() as connection:
        for table in metadata.sorted_tables:
            if table.name not in present_tables:
                continue
            present = {column["name"] for column in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in present:
                    continue
                if not column.nullable or column.server_default is not None:
                    raise RuntimeError(
                        f"{table.name}.{column.name} is missing from this file and is not a "
                        "plain nullable column; old rows would need a value nobody recorded"
                    )
                kind = column.type.compile(dialect=engine.dialect)
                connection.execute(
                    sa.text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {kind}')
                )
                added.append(f"{table.name}.{column.name}")
    return added
