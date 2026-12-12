import asyncio
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.ai_orchestrator import ProviderCandidate, ProviderCircuitRegistry, ProviderChainError, execute_provider_chain

class ProviderOrchestratorTests(unittest.IsolatedAsyncioTestCase):
    async def test_rotates_after_rate_limit(self):
        candidates = [ProviderCandidate("gemini", "flash-a"), ProviderCandidate("gemini", "flash-b"), ProviderCandidate("groq", "reasoner")]
        circuits = ProviderCircuitRegistry(threshold=1)
        calls = []
        async def invoke(candidate):
            calls.append(candidate.model)
            if candidate.model == "flash-a":
                raise RuntimeError("429 rate limit")
            return "valid answer"
        result, selected = await execute_provider_chain(candidates, invoke, timeout_seconds=1, circuits=circuits)
        self.assertEqual(result, "valid answer")
        self.assertEqual(selected.model, "flash-b")
        self.assertEqual(calls, ["flash-a", "flash-b"])

    async def test_falls_through_to_groq(self):
        candidates = [ProviderCandidate("gemini", "one"), ProviderCandidate("gemini", "two"), ProviderCandidate("groq", "one")]
        circuits = ProviderCircuitRegistry(threshold=1)
        calls = []
        async def invoke(candidate):
            calls.append(candidate.provider + "/" + candidate.model)
            if candidate.provider == "gemini":
                raise RuntimeError("model unavailable")
            return "Groq result"
        result, selected = await execute_provider_chain(candidates, invoke, timeout_seconds=1, circuits=circuits)
        self.assertEqual(result, "Groq result")
        self.assertEqual(selected.provider, "groq")
        self.assertEqual(calls, ["gemini/one", "gemini/two", "groq/one"])

    async def test_invalid_response_triggers_failover(self):
        candidates = [ProviderCandidate("gemini", "bad"), ProviderCandidate("groq", "good")]
        async def invoke(candidate):
            return "" if candidate.model == "bad" else "usable"
        result, selected = await execute_provider_chain(
            candidates, invoke, timeout_seconds=1,
            validator=lambda value: isinstance(value, str) and bool(value.strip()),
            circuits=ProviderCircuitRegistry(threshold=1))
        self.assertEqual(result, "usable")
        self.assertEqual(selected.model, "good")

    async def test_timeout_is_bounded(self):
        candidates = [ProviderCandidate("gemini", "slow"), ProviderCandidate("groq", "fast")]
        async def invoke(candidate):
            if candidate.model == "slow":
                await asyncio.sleep(0.2)
            return "done"
        result, selected = await execute_provider_chain(
            candidates, invoke, timeout_seconds=0.02,
            circuits=ProviderCircuitRegistry(threshold=1))
        self.assertEqual(result, "done")
        self.assertEqual(selected.provider, "groq")

    async def test_total_chain_deadline_stops_remaining_models(self):
        candidates = [
            ProviderCandidate("gemini", "slow"),
            ProviderCandidate("gemini", "never-reached"),
            ProviderCandidate("groq", "also-never-reached"),
        ]
        calls = []
        async def invoke(candidate):
            calls.append(candidate.model)
            await asyncio.sleep(0.2)
            return "late"
        with self.assertRaises(ProviderChainError):
            await execute_provider_chain(
                candidates, invoke, timeout_seconds=1,
                max_total_seconds=0.03,
                circuits=ProviderCircuitRegistry(threshold=1))
        self.assertEqual(calls, ["slow"])

    async def test_all_failures_raise_diagnostic(self):
        async def invoke(_candidate):
            raise RuntimeError("503 service unavailable")
        with self.assertRaises(ProviderChainError) as caught:
            await execute_provider_chain(
                [ProviderCandidate("gemini", "broken")], invoke,
                timeout_seconds=1, circuits=ProviderCircuitRegistry(threshold=1))
        self.assertIn("503", str(caught.exception))
        self.assertEqual(len(caught.exception.attempts), 1)

if __name__ == "__main__":
    unittest.main()
