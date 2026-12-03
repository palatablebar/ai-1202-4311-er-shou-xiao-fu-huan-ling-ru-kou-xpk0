from contextlib import contextmanager
from pathlib import Path
import sqlite3


SCHEMA = SCHEMA_VERSION = 1
SCHEMA_PATH = Path(__file__).with_name('schema.sql')


def initialize(connection):
    connection.execute('PRAGMA journal_mode=WAL').fetchone()
    existing = connection.execute('PRAGMA user_version').fetchone()[0]
    if existing > SCHEMA_VERSION:
        raise RuntimeError(f'Unsupported catalog schema {existing}; expected {SCHEMA_VERSION}')
    if existing < SCHEMA_VERSION:
        connection.executescript(SCHEMA_PATH.read_text(encoding='utf-8'))



class Store:
    def __init__(self, filename):
        self.file = Path(filename).expanduser()
        self.file.parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as db:
            initialize(db)

    @contextmanager
    def connection(self):
        from contextlib import closing
        with closing(sqlite3.connect(str(self.file),timeout=8,isolation_level=None)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys=ON')
            yield conn

    @contextmanager
    def transaction(self, *, write=False):
        mode = 'IMMEDIATE' if write else 'DEFERRED'
        with self.connection() as connection:
            connection.execute(f'BEGIN {mode}')
            with connection:
                yield connection

    def healthy(self):
        with self.transaction() as reader:
            journal = reader.execute('PRAGMA journal_mode').fetchone()[0]
            checkpoint = reader.execute('SELECT max(active) FROM serving_head').fetchone()[0]
        return dict(storage=journal,edition=checkpoint,ready=journal=='wal')
