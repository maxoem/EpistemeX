# Examples

This directory contains example scripts for running the Grund GLP pipeline.

## Available Examples

### `pipeline_full_run.py` (Recommended for Construction)
An example running the complete 8-stage forward pipeline pass across all extraction and theory-net stages. Uses `LiteLLM` for OpenAILike generation and embeddings, `SentenceTransformerCrossEncoderReranker` for HuggingFace cross-encoder relation reranking, and Neo4j graph stores via `PipelineBuilder`.

### Evaluation Walkthrough (Moved to `episteme-eval`)
Evaluation examples now live in the standalone `episteme-eval` package at [`packages/episteme-eval/examples/evaluation_run.py`](../../episteme-eval/examples/evaluation_run.py):

```bash
rtk uv run python packages/episteme-eval/examples/evaluation_run.py
rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode structuralist
rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode kg
rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode retrieval
rtk uv run python packages/episteme-eval/examples/evaluation_run.py --mode baseline
```

### `kg_construction.py`
An example script demonstrating knowledge graph construction with customized extractor pipelines and Langfuse observability integration.

### `main_fixed.py`
A minimal working example that shows basic pipeline setup.

### `main.py` (Deprecated)
An outdated example that contains references to non-existent methods. This example should not be used.

## Running Examples

To run any example:

```bash
uv run python examples/[script_name].py
```

Make sure to set the required environment variables:
- `OPENAI_API_KEY` (or appropriate key for your LLM provider)
- `NEO4J_URL`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`

You can also create a `.env` file in the project root with these variables.
