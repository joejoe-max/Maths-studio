# AI-first computation and provider failover

## Runtime flow
1. Normalize text, image OCR, or document text.
2. Try the configured Gemini models in order for semantic understanding.
3. If all eligible Gemini models fail or return unusable output, try Groq models in order.
4. For ordinary text questions, try AI directly on the unclassified request first. Only if the AI chain fails or returns unusable/uncertain output do we invoke semantic segmentation and the legacy deterministic Python solver. Image/document inputs still pass through extraction first.
5. Accept AI output only when its structured response is valid and its self-check is not marked uncertain.
6. If AI providers are unavailable or output is unusable, retain the existing Python solver path.

## Configuration
- `GEMINI_MODELS`: ordered comma-separated Gemini model IDs. Default: `gemini-3.8-flash,gemini-3.7-flash,gemini-3.6-flash,gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-pro-preview`.
- `GROQ_MODELS`: ordered comma-separated Groq model IDs.
- `GROQ_MODEL`: compatibility setting (defaults to `openai/gpt-oss-120b`) and first Groq model when `GROQ_MODELS` is not supplied.
- `GROQ_VISION_MODEL`: optional active Groq model with image-input support. Image failover is disabled unless this is explicitly configured.
- `AI_FIRST_SOLVING=1`: enables AI-first calculation. Set to `0` to restore deterministic-first solving.
- Keep both API keys in backend environment variables only.

## Resilience
- Each model attempt has a bounded timeout, and the complete provider chain has a shared deadline (`AI_CHAIN_TIMEOUT_SECONDS`, 55 seconds by default).
- Rate limits, quota errors, 5xx errors, timeouts, unavailable model IDs, malformed output and other request failures advance to the next eligible candidate.
- A per-model circuit breaker temporarily skips repeatedly failing candidates.
- Retries are bounded by the finite candidate list; no infinite retry loops.
- Circuit state is process-local and is an optimization, not durable quota tracking.

## Verification limits
AI output includes a structured verification section. This is a model self-check, not independent engineering certification. Critical structural, electrical, and safety-related design outputs still require independent checking by a qualified engineer and validated tools. Python solvers remain the fallback and do not imply universal domain coverage.

## Validation
```bash
python -m unittest discover -s backend/tests -p 'test_ai_orchestrator.py'
python -m py_compile backend/main.py backend/engine/ai_orchestrator.py
```
A live provider benchmark requires valid Gemini and Groq credentials. No secrets are committed.


## Clarification and assumptions
- Method selection is automatic; no method-selection popup interrupts solving.
- Missing-parameter dialogs are emitted only when Gemini/Groq AI asks for clarification. Parser-generated missing-parameter prompts are disabled.
- Closing the clarification dialog (X, Escape, backdrop, or the dismissal button) retries with `assume_missing=true`.
- In assumption mode, AI must disclose every assumed value, unit, and rationale in a visible **Assumptions used** section. Assumptions are never presented as user-provided facts.
- Safety-critical engineering results remain illustrative where key real-world design inputs are absent; the AI must state what needs professional verification.
