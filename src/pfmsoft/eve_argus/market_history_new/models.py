"""Typed contracts for the isolated market-history package."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoryKey:
    """Identify a region and market type."""

    region_id: int
    type_id: int


@dataclass(frozen=True, slots=True, kw_only=True)
class Attempt:
    """Describe one recorded update attempt."""

    attempt_id: int
    key: HistoryKey
    completed_at: str
    outcome: Literal["success", "failure"]
    http_status: int | None
    error_message: str | None
    received_at: str | None
    expires_at: str | None
    record_count: int | None


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckState:
    """Describe the latest attempt and last successful response."""

    key: HistoryKey
    latest_attempt: Attempt
    last_success: Attempt | None
    data_revision: int


@dataclass(frozen=True, slots=True, kw_only=True)
class HistoryDay:
    """Describe one effective daily record and its provenance."""

    key: HistoryKey
    date: date
    average: float
    highest: float
    lowest: float
    volume: int
    order_count: int
    source_attempt_id: int


@dataclass(frozen=True, slots=True, kw_only=True)
class HistorySummary:
    """Describe a summary and the response and revision used to calculate it."""

    key: HistoryKey
    start: date
    end: date
    missing: int
    highest: Decimal
    average: Decimal
    lowest: Decimal
    order_count: int
    volume: Decimal
    source_attempt_id: int
    received_at: str
    expires_at: str
    data_revision: int
    algorithm_version: str


@dataclass(frozen=True, slots=True, kw_only=True)
class UpdateResult:
    """Report one pair's update outcome."""

    key: HistoryKey
    outcome: Literal["updated", "fresh", "invalid", "failed"]
    reason: str | None = None
    http_status: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class BatchUpdateReport:
    """Report the outcomes of a completed batch."""

    results: tuple[UpdateResult, ...]


class UpdateInProgressError(RuntimeError):
    """Another update is already active for this database."""


class BatchUpdateError(RuntimeError):
    """A batch could not account for all submitted pairs."""

    def __init__(
        self,
        message: str,
        *,
        completed: tuple[UpdateResult, ...],
        unresolved: tuple[HistoryKey, ...],
    ) -> None:
        """Retain completed results and unresolved pairs."""
        super().__init__(message)
        self.completed = completed
        self.unresolved = unresolved
