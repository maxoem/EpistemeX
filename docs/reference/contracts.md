# `episteme-contracts` Package Reference

Pure, zero-heavy-dependency Pydantic v2 domain models, schema taxonomies, deterministic fingerprinting, and narrow protocol ports (`requires-python >= 3.13`, depends only on `pydantic>=2.0` + Python stdlib).

## Fingerprinting & Component Discovery

::: episteme_contracts.fingerprint.Fingerprintable
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.fingerprint.NonFingerprintable
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.fingerprint.FingerprintExcluded
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.fingerprint.stable_fingerprint
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.fingerprint.find_components
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Schema & Taxonomies

::: episteme_contracts.schema.SchemaConfig
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Core Domain Contracts (L1–L3)

::: episteme_contracts.domain.L1Document
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.domain.L1Chunk
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.domain.L2Entity
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.domain.L2Triple
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.domain.TheoryAtom
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.domain.TheoryRelation
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.domain.TheoryNet
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Curation & Formal Signature Ledgers

::: episteme_contracts.curation.EpistemicCurationLedger
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.signatures.FormalSignatureLedger
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Narrow Protocol Ports

::: episteme_contracts.protocols.query.TheorySubgraphQuery
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.protocols.decision.DecisionEngine
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_contracts.protocols.quality_gate.EpistemicQualityGate
    options:
      show_root_heading: false
      show_root_toc_entry: false
