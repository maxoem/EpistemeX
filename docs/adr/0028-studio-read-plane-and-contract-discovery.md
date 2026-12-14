# ADR 0028: Studio Read Plane and Contract Discovery

**Status** Accepted  
**Date** 2026-12-11

## Context

Studio reads run manifests, artifact envelopes, and evaluation reports produced by independent packages. Loading worker dependencies during read-plane startup made those files inaccessible in a core-only installation. Static overlay and stage catalogs also drifted from the implementations that serve them.

## Decision

Studio composes catalog, graph projection, overlay, metric, report, and curation adapters in its application lifecycle. API dependencies retrieve those services from application state. The composition root discovers optional workers by module availability. Worker adapters import their runtime packages when an operation needs them. Operations that require an unavailable worker return an RFC 9457 problem with HTTP 501 and type `worker-extra-required`.

The capabilities endpoint reports runtime availability and installed package versions. The contract manifest reads the canonical stage list, active ontology, payload schemas, and computation registries. The pipeline publishes the Pydantic configuration schema with stage annotations and records it in each new run manifest. Core-only Studio can serve a saved schema and redacted configuration values. A run without a recorded schema can still supply its configuration values, with HTTP 404 for the schema request.

## Alternatives considered

An application-wide dependency on the pipeline and evaluator would simplify configuration wiring while making core-only deployment impossible. Inferring schemas from recorded values would let older runs display a form, but would lose constraints, types, and defaults that the values cannot represent.

## Consequences

The read plane can boot with pipeline and evaluation imports blocked. New stage configuration fields and registered overlays appear through the same contracts and registries used by execution. The static architecture guard covers every Studio module outside the explicit worker allowlist, and the offline integration test exercises the HTTP boundary in a fresh interpreter.
