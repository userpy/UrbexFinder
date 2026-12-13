"""Catalog rules shared by services; no persistence or transport dependencies."""

NONEXISTENT_HIDE_THRESHOLD = 10
MIN_RATINGS_TO_REPORT_NONEXISTENT = 10


def hidden_by_reports(count: int) -> bool:
    return count >= NONEXISTENT_HIDE_THRESHOLD


def is_public_place(status: str, nonexistent_reports_count: int = 0) -> bool:
    return status == "published" and not hidden_by_reports(nonexistent_reports_count)


def can_report_nonexistent(ratings_count: int) -> bool:
    return ratings_count >= MIN_RATINGS_TO_REPORT_NONEXISTENT
