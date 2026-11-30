# Constrained Decoding Architecture

This document details the engineering architecture of **Structured & Constrained LLM Decoding** in `episteme-pipeline`, implemented in `packages/episteme-pipeline/src/episteme_pipeline/llm/structured.py`, `llm/cache.py`, `prompts/models.py`, and `config.py`.

*For the empirical literature review and theoretical motivations behind decoupling reasoning from formatting, see [Constrained Decoding Research](../research/constrained_decoding.md). For domain schemas, see [Schema Reference](../reference/schema.md).*

---

## Architectural Design: Owned Adapter & Strategy Decoupling

Enforcing strict JSON output grammars directly during complex extraction tasks can suppress free-form Chain-of-Thought (CoT) reasoning (Tam et al., 2024). At the same time, pipeline extractors and classifiers must remain insulated from third-party LLM wrapper APIs and transient formatting failures.

Episteme solves both requirements via an **owned structured-LLM boundary** in `episteme_pipeline/llm/structured.py`:

```mermaid
flowchart LR
    Bundle["StructuredPromptBundle<br/>(direct / reasoning / format templates)"] --> Cache["DiskCachedStructuredLLM<br/>(CACHE_VERSION = 3, SHA-256 JSON Cache)"]
    Cache --> Adapter["LlamaIndexStructuredLLMAdapter<br/>(StructuredLLM Protocol)"]
    Adapter --> Dispatch{"StructuredDecodingStrategy"}

    Dispatch -->|"DIRECT (direct_constrained)"| Direct["DirectDecodingStrategyHandler<br/>(base_llm.astructured_predict)"]
    Dispatch -->|"NL_TO_FORMAT (nl_to_format)"| Pass1["execute_nl_to_format Pass 1:<br/>llm.predict_text(reasoning_template)"]
    Pass1 -->|"reasoning_text"| Pass2["execute_nl_to_format Pass 2:<br/>llm.predict_structured(format_template, DIRECT)"]
    Dispatch -->|"TRIGGER_TOKEN (trigger_token)"| Trig["TriggerTokenDecodingStrategyHandler<br/>(delegates to DirectDecodingStrategyHandler)"]

    Direct & Pass2 & Trig -->|"Parse / Validation Exception"| Recov["_recover_from_exception()<br/>& sanitize_structured_output()"]
    Recov -->|"Raw JSON Extracted"| Valid["output_cls.model_validate()"]
    Direct & Pass2 & Trig -->|"Success"| Valid
    Recov -->|"Unrecoverable & fallback != raise"| RawFB["_fallback_complete() -> sanitize_structured_output()"]
    RawFB --> Valid
```

---

## Owned Protocols & Adapter Normalization

Domain extractors depend strictly on two runtime-checkable protocols in `episteme_pipeline/llm/structured.py`:

- **`StructuredPredictable`**: Exposes `async def predict_structured(output_cls, prompt_bundle, strategy="direct_constrained", fallback_behavior="retry_then_omit", llm_kwargs=None, **prompt_args) -> ModelT`.
- **`StructuredLLM(StructuredPredictable)`**: Adds `async def predict_text(prompt, llm_kwargs=None, **prompt_args) -> str` for unconstrained free-form reasoning passes.

At composition time, `ensure_structured_llm(llm, use_cache=True)` and `normalize_structured_llm(llm, use_cache=True)` normalize raw LlamaIndex LLM facades into `LlamaIndexStructuredLLMAdapter` (and optionally wrap them in `DiskCachedStructuredLLM`), while leaving existing `StructuredPredictable` ports or already-cached instances untouched (idempotent decorator wrapping).

---

## Prompt Bundles (`StructuredPromptBundle`)

Templates and prompt-store metadata are passed as `StructuredPromptBundle` instances (`episteme_pipeline/prompts/models.py`):

- `direct_template: str` — single-pass or format-step prompt template (coerced to `PromptTemplate` by `_as_prompt_template()`).
- `reasoning_template: str | None` — free-form reasoning template for `NL_TO_FORMAT` Pass 1.
- `format_template: str | None` — structured extraction template for `NL_TO_FORMAT` Pass 2 (receives `reasoning_text`).
- `gleaning_template: str | None` — secondary extraction template for missed items.
- `decision_template: str | None` & `decision_criteria` — rubrics converted into `DecisionQuestion` for System 1 cascades.
- Provenance metadata (`name`, `version`, `label`, `provider`) emitted automatically on `LLMGenerationCompleted` telemetry events.

---

## Decoding Strategies (`BaseOutputDecodingStrategyHandler`)

`LlamaIndexStructuredLLMAdapter.predict_structured()` dispatches on `StructuredDecodingStrategy` (`episteme_pipeline/config.py`) via `DECODING_STRATEGY_HANDLERS`:

| Enum Member | Wire Key | Handler Class | Execution Behavior |
| :--- | :--- | :--- | :--- |
| `StructuredDecodingStrategy.DIRECT` | `"direct_constrained"` | `DirectDecodingStrategyHandler` | Invokes `base_llm.astructured_predict(output_cls, prompt, llm_kwargs=..., **prompt_args)` in a single provider-native pass. |
| `StructuredDecodingStrategy.NL_TO_FORMAT` | `"nl_to_format"` | `NlToFormatDecodingStrategyHandler` | Calls `execute_nl_to_format(llm, ...)`: runs unconstrained Pass 1 via `llm.predict_text(reasoning_template)` and feeds `reasoning_text` into Pass 2 via `llm.predict_structured(..., strategy=DIRECT)`. Falls back to `DIRECT` if two-pass templates are absent or Pass 1 raises. |
| `StructuredDecodingStrategy.TRIGGER_TOKEN` | `"trigger_token"` | `TriggerTokenDecodingStrategyHandler` | Logs activation on local inference targets and delegates to `DirectDecodingStrategyHandler`. |

### Caching Interaction in `NL_TO_FORMAT`

`execute_nl_to_format()` drives **both** Pass 1 (`predict_text`) and Pass 2 (`predict_structured(..., strategy=DIRECT)`) through the outer `StructuredLLM` stack rather than bypassing decorators on the raw adapter. Consequently, `DiskCachedStructuredLLM` (`episteme_pipeline/llm/cache.py`, `CACHE_VERSION = 3`) caches Pass 1 and Pass 2 independently, and Pass 2's SHA-256 cache key includes `prompt_args["reasoning_text"]`, `schema_json_hash`, `prompt_bundle_hash`, `strategy`, `llm_kwargs`, and `self._method_fp`.

---

## Deterministic Recovery, Fallback & Telemetry

`DirectDecodingStrategyHandler` and `LlamaIndexStructuredLLMAdapter` enforce a deterministic three-stage resilience contract without `getattr` reflection:

1. **Telemetry Emission**: Successful calls emit `LLMDurationMeasured` and `LLMGenerationCompleted` (`episteme_contracts.events`) via the task-local `get_event_emitter()` (`operation="structured_predict"` or `"text_completion"`).
2. **Exception Payload Sanitization (`_recover_from_exception`)**: When `astructured_predict` raises a parsing/validation exception, `_exception_text_candidates(exc)` inspects exception arguments and explicit attributes (`raw_response`, `text`, `response`, `completion`, `raw`) and passes them to `sanitize_structured_output(text)`. Using `json.JSONDecoder().raw_decode()`, `sanitize_structured_output()` locates the first `{` or `[`, strips role prefixes (such as `assistant:`) and trailing prose, records `SanitizedStructuredOutput.actions`, and validates with `output_cls.model_validate()`.
3. **Completion Fallback (`FallbackBehavior`)**:
   - Under `FallbackBehavior.RAISE` (`"raise"`), unhandled exceptions propagate immediately.
   - Under `FallbackBehavior.RETRY_THEN_OMIT` (`"retry_then_omit"`) or `FallbackBehavior.LOG_AND_RETRY` (`"log_and_retry"`), `_fallback_complete()` invokes `base_llm.acomplete()` (emitting `operation="fallback_complete"`) and runs `sanitize_structured_output()` + `output_cls.model_validate()`. If recovery still fails, `StructuredPredictionError` is raised so calling extractors can omit the malformed item cleanly.

---

## Related Documentation

- **Research Background**: [Constrained Decoding Research](../research/constrained_decoding.md)
- **Pipeline Orchestration**: [Pipeline Architecture](pipeline_architecture.md)
- **Stage 2 Extraction**: [Entity & Local Relation Discovery](../workflow/2_entity_discovery/index.md)
- **Schema Reference**: [Schema Reference](../reference/schema.md)
