"""Email notifications (Phase 12, gap P5): a planner that scans the database for things people must
act on, an outbox table (``notifications``) and a sender with retries. Nothing here touches the
ToolExecutor or the benchmarked workflows."""
