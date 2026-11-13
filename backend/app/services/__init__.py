"""Domain services: business operations for Sales, Support and Finance.

Rules for this package (docs/architecture/01-architecture.md §3):
* Services run inside a transaction owned by the caller (the ToolExecutor) and never commit.
* Services never import ``llm``, ``agents`` or ``workflows``: business logic must be correct and
  testable with no model present.
* Every status change goes through the entity's state machine (``<domain>/states.py``).
"""
