"""mini_index: a small in-memory database/index engine.

Built to actually understand what a database does under the hood --
typed tables, hash + sorted secondary indexes, a cost-based planner
with EXPLAIN, snapshot transactions, JSON persistence. Stdlib only.
"""

from .config import EngineConfig
from .database import Database
from .errors import (
    ColumnNotFoundError,
    DuplicatePrimaryKeyError,
    EngineError,
    PersistenceError,
    RowNotFoundError,
    SchemaError,
    TableExistsError,
    TableNotFoundError,
    TransactionError,
    TypeMismatchError,
)
from .predicate import And, Between, Eq, Gt, Gte, Lt, Lte, Or

__version__ = "0.1.0"

__all__ = [
    "Database", "EngineConfig",
    "Eq", "Gt", "Gte", "Lt", "Lte", "Between", "And", "Or",
    "EngineError", "TableExistsError", "TableNotFoundError",
    "ColumnNotFoundError", "DuplicatePrimaryKeyError", "RowNotFoundError",
    "TypeMismatchError", "SchemaError", "TransactionError", "PersistenceError",
    "__version__",
]
