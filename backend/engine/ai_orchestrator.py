"""Provider rotation and bounded circuit breaking for Maths Studio."""
from __future__ import annotations
import asyncio
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Any

@dataclass(frozen=True)
class ProviderCandidate:
    provider: str
    model: str
    capability: str = "text"

@dataclass
class _Circuit:
    failures: int = 0
    open_until: float = 0.0

class ProviderChainError(RuntimeError):
    def __init__(self, attempts: list[dict[str, str]]):
        self.attempts = attempts
        summary = "; ".join(
            f"{item['provider']}/{item['model']}: {item['error']}" for item in attempts
        ) or "No configured provider candidates."
        super().__init__(f"All AI provider attempts failed. {summary}")

class ProviderCircuitRegistry:
    """In-memory per-process circuit breaker; stores no user content."""
    def __init__(self, threshold: int = 2, max_cooldown_seconds: int = 180):
        self.threshold = max(1, threshold)
        self.max_cooldown_seconds = max(1, max_cooldown_seconds)
        self._circuits: dict[str, _Circuit] = {}

    @staticmethod
    def _key(candidate: ProviderCandidate) -> str:
        return f"{candidate.provider.lower()}:{candidate.model}"

    def is_open(self, candidate: ProviderCandidate, now: float | None = None) -> bool:
        circuit = self._circuits.get(self._key(candidate))
        if not circuit:
            return False
        current = time.monotonic() if now is None else now
        if circuit.open_until <= current:
            circuit.open_until = 0.0
            circuit.failures = 0
            return False
        return True

    def record_success(self, candidate: ProviderCandidate) -> None:
        self._circuits.pop(self._key(candidate), None)

    def record_failure(self, candidate: ProviderCandidate, error: BaseException, now: float | None = None) -> None:
        key = self._key(candidate)
        circuit = self._circuits.setdefault(key, _Circuit())
        circuit.failures += 1
        message = str(error).lower()
        current = time.monotonic() if now is None else now
        if "401" in message or "403" in message or "unauthorized" in message:
            cooldown = self.max_cooldown_seconds
        elif "429" in message or "rate limit" in message or "quota" in message:
            cooldown = min(60, self.max_cooldown_seconds)
        elif "timeout" in message or "timed out" in message or "5xx" in message or "503" in message:
            cooldown = min(20, self.max_cooldown_seconds)
        else:
            cooldown = min(10, self.max_cooldown_seconds)
        # Rate limits and invalid credentials should open immediately; transient
        # server/network failures need repeated evidence before being suppressed.
        immediate = any(token in message for token in (
            "401", "403", "unauthorized", "429", "rate limit", "quota",
        ))
        if immediate or circuit.failures >= self.threshold:
            circuit.open_until = current + cooldown

CIRCUITS = ProviderCircuitRegistry()

async def execute_provider_chain(
    candidates: list[ProviderCandidate],
    invoke: Callable[[ProviderCandidate], Awaitable[Any]],
    *,
    timeout_seconds: float,
    validator: Callable[[Any], bool] | None = None,
    circuits: ProviderCircuitRegistry = CIRCUITS,
    max_total_seconds: float | None = None,
) -> tuple[Any, ProviderCandidate]:
    """Try eligible candidates in order within per-model and total deadlines."""
    attempts: list[dict[str, str]] = []
    started = time.monotonic()
    for candidate in candidates:
        remaining = (
            max_total_seconds - (time.monotonic() - started)
            if max_total_seconds is not None else timeout_seconds
        )
        if remaining <= 0:
            attempts.append({"provider": candidate.provider, "model": candidate.model,
                             "error": "total provider-chain deadline exhausted"})
            break
        if circuits.is_open(candidate):
            attempts.append({"provider": candidate.provider, "model": candidate.model,
                             "error": "temporarily skipped by circuit breaker"})
            continue
        try:
            result = await asyncio.wait_for(
                invoke(candidate),
                timeout=min(timeout_seconds, remaining),
            )
            if not (validator(result) if validator else result is not None):
                raise ValueError("provider returned an empty or invalid response")
            circuits.record_success(candidate)
            return result, candidate
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            circuits.record_failure(candidate, exc)
            attempts.append({"provider": candidate.provider, "model": candidate.model,
                             "error": str(exc)[:240]})
    raise ProviderChainError(attempts)
