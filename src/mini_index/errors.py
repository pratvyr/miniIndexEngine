"""Error types for mini_index.

Every failure the engine raises on purpose is a subclass of EngineError,
so callers can catch one base class instead of guessing.
"""


class EngineError(Exception):
    """Base class for all mini_index errors."""


class TableExistsError(EngineError):
    pass


class TableNotFoundError(EngineError):
    pass


class ColumnNotFoundError(EngineError):
    pass


class DuplicatePrimaryKeyError(EngineError):
    pass


class RowNotFoundError(EngineError):
    pass


class TypeMismatchError(EngineError):
    pass


class SchemaError(EngineError):
    """Bad table definition (unknown type, PK not a column, ...)."""


class TransactionError(EngineError):
    """Nested transaction, or commit/rollback with none active."""


class PersistenceError(EngineError):
    """Save/load file is missing, corrupt, or the wrong version."""
