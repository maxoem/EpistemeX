# `episteme-eval` Package Reference

Contract-driven, zero-pipeline-core scientific evaluation and benchmarking engine (`requires-python >= 3.13`, core depends on `episteme-contracts`, `epistemetrics[contracts]`, `networkx`, `numpy`, `scipy`, `pyyaml`, and `tiktoken`; optional `[pipeline]`, `[nli]`, `[bertscore]`, and `[perf]` extras).

## Hydration & Role Views

::: episteme_eval.hydration.loader.RunSnapshotLoader
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.hydration.snapshot.RunSnapshot
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.hydration.graph_reader.InMemoryEmbeddingGraphReader
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Bipartite Alignment & Caching

::: episteme_eval.alignment.triple_aligner.OptimalBipartiteTripleAligner
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.alignment.structuralist_aligner.OptimalStructuralistAligner
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.alignment.cache.GraphAlignmentCache
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Domain Evaluators

::: episteme_eval.evaluators.grounding.MultiModalGroundingEvaluator
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.evaluators.knowledge_graph.StrictExactTripleEvaluator
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.evaluators.knowledge_graph.SemanticTripleAlignScorer
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.evaluators.knowledge_graph.GraphEditRateScorer
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.evaluators.argument_hypergraph.ArgumentHypergraphEvaluator
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.evaluators.theory_net.StructuralistSubsumptionEvaluator
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.evaluators.theory_net.SpecializationPosetEvaluator
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.evaluators.conformal.ConformalCascadeEvaluator
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.evaluators.retrieval.SubgraphRetrievalEvaluator
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.evaluators.graph_qa.GraphQAReasoningEvaluator
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Orchestration, Baselines & Statistics

::: episteme_eval.orchestration.suite_builder.EvaluationSuiteBuilder
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.orchestration.comparison.EvaluationComparator
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.orchestration.ablation.StageAblationOrchestrator
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.statistics.bootstrap.StatisticalComparisonEngine
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.statistics.agreement.InterAnnotatorAgreement
    options:
      show_root_heading: false
      show_root_toc_entry: false

::: episteme_eval.statistics.pareto.ParetoEfficiencyEvaluator
    options:
      show_root_heading: false
      show_root_toc_entry: false

## Benchmark Portfolio Loaders

::: episteme_eval.benchmarks.structuralist.load_structuralist_benchmark
    options:
      show_root_heading: false
      show_root_toc_entry: false
