"""Learning Contract v0.1-alpha — portable semantics for engineering decisions,
evidence, scoped knowledge and their consequences."""
__version__ = "0.1.0a1"
from .schema import SCHEMAS, validate_record
from .contract import Contract
from .access import StoreAccessor
