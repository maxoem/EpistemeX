# Event System Architecture

This document defines the architectural design of Episteme's **domain event & observability subsystem**: pure event contracts in `episteme_contracts/events.py` (`packages/episteme-contracts/src/episteme_contracts/events.py`), task-local `contextvars` dispatch in `episteme_pipeline/events/`, publisher-subscriber fan-out, and lifecycle flush guarantees across the five-service runtime.

*For the complete catalog of event schemas and observer guides, see [Event Reference and Observers](../observability/events.md), [Events API Reference](../reference/events-api.md), and [Langfuse Integration](../observability/langfuse.md).*

---

## Overview & Architectural Role

The event system enforces a strict boundary between **domain execution** and **telemetry sinks**:

1. **Contract-First Event Schemas**: Pure Pydantic `BaseEvent` subclasses live in `episteme_contracts/events.py` so both `episteme-pipeline` emitters and `episteme-studio` read/SSE mappers share identical typed schemas without runtime coupling.
2. **Decoupled Domain Logic**: Extractors, classifiers, clustering services, and quality gates emit strongly typed domain events (e.g., `TripleCommitted`, `DenseCandidatesGenerated`, `FusionDecisionMade`, `QualityGateEvaluated`) without knowing which observers are attached.
3. **Pluggable Sinks**: Structured loggers, JSONL audit logs, Langfuse tracers (`[langfuse]`), metrics aggregators, and TTY progress renderers subscribe via `EventObserver`.

---

## Context-Bound Dispatch & Fan-Out (`contextvars`)

To avoid passing an `event_emitter` parameter through every constructor and method signature (or placing stateful objects onto `PipelineConfig`), `episteme_pipeline/events/context.py` binds the active emitter to Python's async task context:

```mermaid
flowchart TD
    subgraph ExecutionScope ["Task-Local Scope (contextvars)"]
        Runner["ArtifactExecutionEngine / PhaseExecutor / PostForwardRunner"]
        Runner -->|"with use_event_emitter(emitter):"| Context["Active Async Context"]
        Component["Domain Component<br/>(Extractor, Calibrator, Gate, Stage)"] -->|"get_event_emitter()"| Context
    end

    Context -->|"emit(event)"| Bus["EventEmitter (SimpleEventEmitter / ContextualEventEmitter)"]
    Bus --> Composite["CompositeObserver"]

    subgraph Sinks ["EventObserver Sinks"]
        Composite --> Log["LoggingObserver (stdout)"]
        Composite --> Jsonl["JsonlRunObserver (.jsonl audit trail)"]
        Composite --> Metrics["MetricsObserver (aggregates)"]
        Composite --> Langfuse["LangfuseObserver (spans & generations)"]
        Composite --> TTY["RichProgressObserver (TTY progress)"]
    end
```

```python
from episteme_contracts.events import TripleCommitted
from episteme_pipeline.events import get_event_emitter, use_event_emitter

# 1. Runtime orchestrator binds the emitter to the execution scope:
with use_event_emitter(emitter):
    await pipeline.run(pipeline_input)

# 2. Nested components retrieve the active emitter dynamically (or NoOpEventEmitter):
get_event_emitter().emit(
    TripleCommitted(
        subject_id="entity_1",
        predicate="SUPPORTS",
        object_id="entity_2",
        confidence=0.92,
        scope="global",
        source_chunk_id="chunk_42",
    )
)
```

- **Zero-Cost Default & Test Isolation**: When no emitter is bound, `get_event_emitter()` returns a singleton `NoOpEventEmitter`, allowing unit tests to execute with zero mocking or allocation overhead.
- **Concurrent Run Isolation**: Separate `asyncio` tasks maintain isolated `ContextVar` scopes so concurrent runs never leak events across observer streams.

---

## Operational Guarantees

### Failure Isolation & Audit Accounting

Observers are isolated external side-effects: an exception in one observer (e.g., a Langfuse network timeout or disk error) is caught, recorded, and never aborts the pipeline or blocks sibling observers. `SimpleEventEmitter` records delivery counts (`events_delivered`) and observer exceptions (`observer_errors`) into `RunReport.observer_telemetry` (`RunManifest.observer_telemetry`) so telemetry degradation is visible in run reports.

### Side-Effect Only & Non-Blocking

- `EventEmitter.emit()` returns `None`; domain code never branches on telemetry delivery.
- Event payloads are immutable snapshots carrying identifiers and summary counts rather than raw multi-megabyte graph dumps.

### Guaranteed Lifecycle Brackets & Flush Barriers

The five-service runtime (`ArtifactExecutionEngine`, `PhaseExecutor`, and `PostForwardRunner`) encloses every run, forward stage, and post-forward stage in symmetric start/end brackets with `finally:` flush barriers:

```mermaid
sequenceDiagram
    autonumber
    participant Engine as ArtifactExecutionEngine
    participant PhaseExec as PhaseExecutor (Stages 1-8)
    participant PostRun as PostForwardRunner (PostForwardStage)
    participant Bus as ContextualEventEmitter
    participant Obs as CompositeObserver (JSONL / Langfuse)

    Engine->>Bus: emit(RunStarted)
    loop For each Reused Stage (ManifestTracker)
        Engine->>Bus: emit(PhaseReused)
    end
    loop For each Invalidated Stage in WorkflowDAG
        PhaseExec->>Bus: emit(ComponentStarted)
        alt Stage Succeeds
            PhaseExec->>Bus: emit(QualityGateEvaluated)
            PhaseExec->>Bus: emit(ComponentCompleted[success=True])
            PhaseExec->>Bus: emit(PhaseCompleted[success=True])
        else Stage Raises Exception
            PhaseExec->>Bus: emit(ComponentCompleted[success=False])
            PhaseExec->>Bus: emit(PhaseFailed)
        end
    end
    loop For each Enabled PostForwardStage
        PostRun->>Bus: emit(PhaseReused or RefinementCycleStarted / Completed)
    end
    Engine->>Bus: emit(RunCompleted / RunFailed)
    Note over Engine,Obs: Guaranteed inside finally: block (run_observability_scope & use_event_emitter)
    Engine->>Bus: flush()
    Bus->>Obs: flush() all buffered sinks
```

---

## Related Documentation

- **Event Catalog & Guides**: [Event Reference and Observers](../observability/events.md)
- **Events API**: [Events API Reference](../reference/events-api.md)
- **Langfuse Tracing**: [Langfuse Integration](../observability/langfuse.md)
- **Standards & Cross-Cutting Invariants**: [Design Patterns & Standards](design_patterns_and_standards.md)
