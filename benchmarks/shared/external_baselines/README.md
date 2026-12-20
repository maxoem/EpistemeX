# External Baseline Wrappers (`benchmarks/shared/external_baselines/`)

Pinned, reproducible wrappers for running external KG and Argument Graph baselines on the **exact same `BenchmarkBundle` splits and `StructuredLLM` backbones** as Episteme, with **zero `episteme-pipeline` imports**.

## Wrappers

| Wrapper | Reference | Output Format | Ingestion Format |
| :--- | :--- | :--- | :--- |
| `kggen_wrapper.py` (`KGGenBaselineWrapper`) | Mo et al. (2025), *KGGen*, `arXiv:2502.09956` | Per-document JSON `{doc_id: {entities, relations}}` | `kggen` |
| `arg_mining_wrapper.py` (`ExternalLLMArgMiningWrapper`) | Peldszus & Stede (2015); Mayer et al. (2020) | `arg_jsonl` (JSONL), `brat` (`.txt`/`.ann` dir), or `grapat` (`.xml` dir) | `arg_jsonl` / `brat` / `grapat` |

## Usage

```python
from benchmarks.shared.external_baselines import (
    run_arg_mining_wrapper_on_bundle,
    run_kggen_wrapper_on_bundle,
)
from episteme_eval.orchestration import BenchmarkSystemSpec, PerDocumentBenchmarkRunner

# 1. Generate per-document external KG predictions using any StructuredLLM
await run_kggen_wrapper_on_bundle(kg_bundle, llm, output_path="runs/kggen_preds.json")
kggen_spec = BenchmarkSystemSpec.from_external_bundle(
    "kggen", "runs/kggen_preds.json", fmt="kggen", is_baseline=True
)

# 2. Generate per-document external Argument Graph predictions
await run_arg_mining_wrapper_on_bundle(
    arg_bundle,
    llm,
    output_path="runs/arg_preds.jsonl",
    output_format="arg_jsonl",
)
arg_spec = BenchmarkSystemSpec.from_external_bundle(
    "external_arg_llm", "runs/arg_preds.jsonl", fmt="arg_jsonl", is_baseline=True
)
```

Both wrappers expose `--print-fingerprint` on the CLI for reproducible provenance locking:

```bash
uv run python benchmarks/shared/external_baselines/kggen_wrapper.py --print-fingerprint
uv run python benchmarks/shared/external_baselines/arg_mining_wrapper.py --print-fingerprint
```
