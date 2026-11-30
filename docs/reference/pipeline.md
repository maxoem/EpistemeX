# Pipeline API Reference

The main pipeline orchestrator and core execution interfaces.

## Pipeline Class

::: episteme_pipeline.pipeline.Pipeline
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Fluent Composition Root (`PipelineBuilder`)

::: episteme_pipeline.runtime.builder.PipelineBuilder
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_pipeline.runtime.ports.ModelPorts
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_pipeline.runtime.ports.StoragePorts
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Generic Post-Forward Stage Port

::: episteme_pipeline.protocols.post_forward.PostForwardStage
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Pipeline Construction

Pipelines are constructed via the fluent `Pipeline.builder(...)` composition root using frozen port bundles, keeping model, storage, decision, and post-forward collaborators explicit.

### Example Usage

```python
from episteme_pipeline import Pipeline
from episteme_pipeline.config import PipelineConfig
from episteme_pipeline.graph import Neo4jGraphReader, Neo4jGraphWriter
from episteme_pipeline.runtime.ports import ModelPorts, StoragePorts

cfg = PipelineConfig()

# Configure optional Neo4j projection ports (offline execution works with StoragePorts() alone)
graph_reader = Neo4jGraphReader(url, username, password, database)
projection_graph = Neo4jGraphWriter(url, username, password, database)

# Configure LLM and embedding models (e.g., LiteLLM / LiteLLMEmbedding)
models = ModelPorts(llm=llm, embedding_model=embed_model)

# Build the 8-stage DAG + post-forward pipeline
pipeline = (
    Pipeline.builder(config=cfg, models=models)
    .with_storage(
        StoragePorts(
            graph_reader=graph_reader,
            projection_graph=projection_graph,
        )
    )
    .build()
)
```

## Core Methods

### run

::: episteme_pipeline.pipeline.Pipeline.run
    options:
      show_root_heading: false
      show_root_toc_entry: false

### run_from_stage

::: episteme_pipeline.pipeline.Pipeline.run_from_stage
    options:
      show_root_heading: false
      show_root_toc_entry: false

### resume_from_run

::: episteme_pipeline.pipeline.Pipeline.resume_from_run
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Utility Methods

### phase_boundaries

::: episteme_pipeline.pipeline.Pipeline.phase_boundaries
    options:
      show_root_heading: false
      show_root_toc_entry: false

### get_run_report

::: episteme_pipeline.pipeline.Pipeline.get_run_report
    options:
      show_root_heading: false
      show_root_toc_entry: false

### get_run_artifacts

::: episteme_pipeline.pipeline.Pipeline.get_run_artifacts
    options:
      show_root_heading: false
      show_root_toc_entry: false
