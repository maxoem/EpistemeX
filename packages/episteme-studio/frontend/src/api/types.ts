/**
 * Wire contract types for Episteme Studio frontend matching CONTRACT.md
 */

export type RunStatus = "planned" | "running" | "completed" | "failed" | "aborted";

export interface PhaseStatus {
  phase_name: string;
  phase_ordinal: number;
  status: RunStatus;
  started_at?: string | null;
  completed_at?: string | null;
  duration_seconds?: number | null;
  reused?: boolean;
  artifact_count: number;
  yield_summary?: string | null;
  artifact_counts_by_kind?: Record<string, number>;
}

export interface GlobalStructuralAnchor {
  toc_structure?: string[] | string;
  document_summary?: string | null;
  global_thesis?: string | null;
}

export interface DecisionPhaseSummary {
  phase_name: string;
  total_decisions: number;
  fast_exit_count: number;
  llm_escalation_count: number;
  tokens_saved: number;
  cost_saved_usd: number;
  avg_latency_ms: number;
  avg_confidence: number;
  avg_empirical_accuracy: number;
}

export interface DecisionRunMetrics {
  total_decisions: number;
  fast_exit_count: number;
  fast_exit_ratio: number;
  llm_escalation_count: number;
  llm_escalation_ratio: number;
  stochastic_audit_count: number;
  tokens_saved_estimate: number;
  cost_saved_usd_estimate: number;
  latency_p50_ms: number;
  latency_p95_ms: number;
  latency_p99_ms: number;
  audit_ratio?: number;
  stochastic_concordance_rate?: number;
  by_phase?: Record<string, DecisionPhaseSummary>;
  by_primitive?: Record<string, number>;
}

export interface RunSummary {
  run_id: string;
  status: RunStatus;
  created_at: string;
  completed_at?: string | null;
  duration_seconds?: number | null;
  pipeline_version: string;
  schema_version?: string | null;
  input_sources: string[];
  bib_sources?: string[];
  metadata?: Record<string, string>;
  structural_anchor?: GlobalStructuralAnchor | null;
  primary_input?: string | null;
  models: Record<string, string>;
  artifact_count: number;
  size_bytes: number;
  reused_phase_count?: number;
  total_phase_count?: number;
  tags: string[];
  parent_run_id?: string | null;
  decision_metrics?: DecisionRunMetrics | null;
}

export interface ProblemDetail {
  type: string;
  title: string;
  status: number;
  detail?: string | null;
  instance?: string | null;
  extra?: Record<string, any>;
}

export interface RunDetail extends RunSummary {
  phase_records: PhaseStatus[];
  artifact_counts_by_kind: Record<string, number>;
  graph_schema: Record<string, any>;
  config_snapshot: Record<string, any>;
  fingerprints: Record<string, any>;
  method_fingerprints?: Record<string, string>;
  unresolved_count: number;
  langfuse_url?: string | null;
  failure?: ProblemDetail | null;
}

export interface StudioEvent {
  seq: number;
  run_id: string;
  ts: string;
  kind: string;
  level: "debug" | "info" | "warning" | "error";
  phase?: string | null;
  message?: string | null;
  payload: Record<string, any>;
  dropped_before: number;
}

export interface StudioConception {
  id: string;
  entity_id?: string;
  perspective: string;
  description: string;
  representative_envelopes?: string[];
  source_chunk_ids?: string[];
  centroid_dispersion?: number | null;
  confidence?: number | null;
}

export interface StudioNode {
  id: string;
  layer: 1 | 2 | 3;
  type: string;
  label: string;
  partition?: "B" | "A" | null;
  degree?: number;
  plausibility?: number | null;
  confidence?: number | null;
  resolved: boolean;
  synthetic: boolean;
  parameters?: Record<string, number> | null;
  tenability?: Record<string, any> | null;
  props: Record<string, any>;
  // Calibrated decision engine & QBAF attributes
  empirical_accuracy?: number | null;
  modal_strength?: number | null;
  base_score?: number | null;
  scope_type?: string | null;
  epistemic_status?: string | null;
  modal_resolver?: string | null;
  raw_modal_score?: number | null;
  is_modal_clamped?: boolean | null;
  qbaf_tau?: number | null;
  total_weight_of_evidence?: number | null;
  volatility_index?: number | null;
  decision_tier?: "system_1" | "system_2" | "legacy" | "fast_exit" | "system1" | "system2" | "adjudicated" | null;
  conformal_set_size?: number | null;
  is_out_of_ontology?: boolean;
  decision_id?: string | null;
  // L2 maturation & conception stratification
  is_mature?: boolean | null;
  polysemy_variance?: number | null;
  conceptions?: StudioConception[];
  // L3 intensional scope & structuralist syntax bounds
  intensional_mode?: string | null;
  attributed_to?: string | null;
  syntax_bounds?: [number, number] | null;
}

export interface StudioEdge {
  id: string;
  source: string;
  target: string;
  target_kind: "node" | "edge";
  type: string;
  layer: 1 | 2 | 3;
  polarity?: number | null;
  weight?: number | null;
  confidence?: number | null;
  tenability?: number | null;
  props: Record<string, any>;
  // Calibrated decision engine & QBAF attributes
  empirical_accuracy?: number | null;
  model_confidence?: number | null;
  stance_probability?: number | null;
  inferential_force?: number | null;
  active_weight?: number | null;
  is_admissible?: boolean;
  modal_strength?: number | null;
  qbaf_tau?: number | null;
  decision_tier?: "fast_exit" | "system1" | "system2" | "adjudicated" | null;
  conformal_set_size?: number | null;
  decision_id?: string | null;
}

export interface TextAnchor {
  source_doc_id?: string | null;
  char_start?: number | null;
  char_end?: number | null;
  verbatim_quote?: string | null;
  bbox?: number[] | null;
  page?: number | null;
  formula_id?: string | null;
  table_id?: string | null;
  figure_id?: string | null;
}

export interface EvidenceSpan {
  start_char?: number | null;
  end_char?: number | null;
  text: string;
  mode: "exact" | "substring" | "whole_chunk" | "visual" | "tabular" | "formula";
  bbox?: number[] | null;
  page?: number | null;
  formula_id?: string | null;
  table_id?: string | null;
  figure_id?: string | null;
}

export interface EvidenceChunk {
  chunk_id: string;
  text: string;
  doc_id?: string | null;
  chapter_id?: string | null;
  spans: EvidenceSpan[];
}

export interface EvidenceTrail {
  node_id: string;
  layer: number;
  chunks: EvidenceChunk[];
  anchors?: TextAnchor[];
}

export interface GraphView {
  nodes: StudioNode[];
  edges: StudioEdge[];
  source: "artifacts" | "neo4j" | "fixture";
  run_id?: string | null;
  graph_version: string;
  schema_version: string;
  truncated: boolean;
  dropped_count: number;
  unmapped_predicates: Record<string, number>;
  unresolved_count: number;
  layer_counts: Record<number, number>;
}

export interface Capabilities {
  artifacts: boolean;
  neo4j: boolean;
  execution: boolean;
  overlays: string[];
  dialectical_inquiry?: boolean;
  packages?: Record<string, { available: boolean; version?: string | null }>;
}

export interface StartRunPayload {
  profile_id?: string | null;
  patch?: Record<string, any>;
  source_paths?: string[];
  bib_paths?: string[];
  metadata?: Record<string, string>;
  structural_anchor?: GlobalStructuralAnchor | null;
  demo_mode?: boolean;
  parent_run_id?: string | null;
}

export interface CypherRequest {
  query: string;
  params?: Record<string, any>;
  limit?: number | null;
}

export interface Neo4jConnectPayload {
  url: string;
  user?: string | null;
  password?: string | null;
  database?: string | null;
}

export interface Neo4jConnectResponse {
  status: string;
  neo4j: boolean;
  url: string;
  database?: string | null;
}

export interface Neo4jStatusResponse {
  connected: boolean;
  url?: string | null;
  database?: string | null;
}

export interface CypherResult {
  columns: string[];
  rows: Record<string, any>[];
  row_count: number;
  execution_time_ms: number;
}

export type OverlayKind =
  | "gradual_strength"
  | "modal_strength"
  | "internal_correlation"
  | "degree"
  | "component"
  | "pagerank"
  | "leiden"
  | "tenability"
  | "b_consistency"
  | "stable_extension"
  | "conformal_uncertainty";

export interface Overlay {
  id: string;
  kind: OverlayKind;
  params: Record<string, any>;
  node_values: Record<string, number | string | null>;
  edge_values: Record<string, number | string | null>;
  scale: "continuous" | "categorical" | "ordinal";
  domain?: number[] | string[] | null;
  computed_at: string;
  graph_version: string;
  incomplete_inputs: number;
}

export interface ComputeOverlayRequest {
  run_id?: string | null;
  graph_version?: string | null;
  kind: OverlayKind;
  source?: "artifacts" | "neo4j" | null;
  params?: Record<string, any>;
}

export type FieldProvenance = "default" | "env" | "profile" | "override";

export interface ConfigView {
  values: Record<string, any>;
  provenance: Record<string, FieldProvenance>;
  profile_id?: string | null;
  schema_version: string;
}

export interface ConfigPatch {
  profile_id?: string | null;
  patch: Record<string, any>;
  parent_run_id?: string | null;
  source_paths?: string[];
  bib_paths?: string[];
  structural_anchor?: GlobalStructuralAnchor | null;
}

export interface InvalidationPreview {
  invalidated_phases: number[];
  reused_phases: number[];
  changed_fingerprints: Record<string, [string | null, string | null]>;
  reason: string;
  estimated_artifact_loss: number;
}

export type MetricScope = "global" | "single_node";

export interface MetricDescriptor {
  id: string;
  label: string;
  description: string;
  scope: MetricScope;
  available: boolean;
  unavailable_reason?: string | null;
  engine: "cypher" | "gds" | "igraph" | "python" | "epistemetrics";
  param_schema: Record<string, any>;
}

export interface AffectedNodeDetail {
  roles: string[];
  net_contribution?: number | null;
  metadata: Record<string, any>;
}

export interface AffectedEdgeDetail {
  source_node_id: string;
  target_node_id: string;
  relationship_id?: string | null;
  role: string;
  weight?: number | null;
  polarity?: number | null;
  hop_distance: number;
  contribution?: number | null;
  metadata: Record<string, any>;
}

export interface MetricResult {
  execution_id: string;
  metric_id: string;
  scope: MetricScope;
  focus_node_id?: string | null;
  result_value?: number | string | null;
  graph_revision: string;
  duration_ms: number;
  summary: Record<string, any>;
  affected_nodes: Record<string, AffectedNodeDetail>;
  affected_edges: AffectedEdgeDetail[];
  warnings: string[];
  computed_at: string;
}

export type MetricOrientation = "natural" | "reversed" | "undirected";
export type MetricSizeStrength = "subtle" | "normal" | "strong";

export interface MetricRunConfig {
  instanceId: string;
  metricId: string;
  focusNodeId?: string | null;
  params: Record<string, any>;
  nodeLabels: string[];
  relationshipTypes: string[];
  relationshipWeightProperty?: string;
  orientation?: MetricOrientation;
  styling: {
    enabled: boolean;
    sizeScaling: boolean;
    colorGradient: boolean;
    sizeStrength?: MetricSizeStrength;
  };
  isConfigOpen?: boolean;
  isCollapsed?: boolean;
}

export interface MetricRunInstance extends MetricRunConfig {
  status: "idle" | "running" | "completed" | "failed";
  result?: MetricResult | null;
  error?: string | null;
  elapsedSeconds?: number;
  executionId?: string | null;
}

export interface StyleConflictInfo {
  hasSizeConflict: boolean;
  conflictingSizeInstances: string[];
  hasColorConflict: boolean;
  conflictingColorInstances: string[];
  activeSizeCount: number;
  activeColorCount: number;
}

export interface ExecuteMetricRequest {
  metric_id: string;
  focus_node_id?: string | null;
  params?: Record<string, any>;
  source?: "artifacts" | "neo4j" | null;
  run_id?: string | null;
  graph_version?: string | null;
}

export interface MetricExecutionQueuedResponse {
  execution_id: string;
  status: "queued" | "running";
  status_url: string;
}

export interface ExecutionStatusResponse {
  execution_id: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  progress?: number | null;
  result?: MetricResult | null;
  error?: ProblemDetail | null;
}

export interface PromptResolveRequest {
  provider: "default" | "langfuse" | "file";
  label_or_version?: string;
  prompts_dir?: string | null;
  host?: string | null;
  public_key?: string | null;
  secret_key?: string | null;
}

export interface LangfuseTestRequest {
  host?: string | null;
  public_key?: string | null;
  secret_key?: string | null;
}

export interface ResolvedPromptItem {
  name: string;
  version?: number | null;
  label?: string | null;
  provider: string;
  direct_template: string;
  reasoning_template?: string | null;
  format_template?: string | null;
  gleaning_template?: string | null;
  metadata?: Record<string, any>;
}

export interface PromptResolveResponse {
  provider: string;
  label_or_version: string;
  bundles: Record<string, ResolvedPromptItem>;
  warning?: string | null;
}

export interface AvailableInputDoc {
  path: string;
  name: string;
  size_bytes: number;
  description?: string | null;
}

export interface LangfuseStatusResponse {
  configured: boolean;
  host: string;
  has_public_key: boolean;
  public_key_preview?: string | null;
  has_secret_key: boolean;
  telemetry_enabled: boolean;
  connected: boolean;
  message?: string | null;
}

export type NodeDiffStatus = "retained" | "gained" | "lost";

export type EdgeDiffStatus =
  | "retained"
  | "gained"
  | "lost"
  | "polarity_inverted"
  | "weight_shifted";

export interface PolarityInversion {
  edge_id: string;
  source: string;
  target: string;
  source_label: string;
  target_label: string;
  predicate_a: string;
  polarity_a?: number | null;
  weight_a?: number | null;
  predicate_b: string;
  polarity_b?: number | null;
  weight_b?: number | null;
  scope: string;
}

export interface ConfigDeltaItem {
  path: string;
  category: "models" | "prompts" | "phase" | "general" | string;
  value_a?: any;
  value_b?: any;
}

export interface DiffKPIs {
  nodes_retained: number;
  nodes_gained: number;
  nodes_lost: number;
  edges_retained: number;
  edges_gained: number;
  edges_lost: number;
  polarity_inversions_count: number;
  jaccard_node_similarity: number;
  jaccard_edge_similarity: number;
  l2_entity_delta: number;
  l3_atom_delta: number;
  max_rho_drift: number;
}

export interface GraphDiffView {
  run_a_id: string;
  run_b_id: string;
  union_graph: GraphView;
  node_diff: Record<string, NodeDiffStatus>;
  edge_diff: Record<string, EdgeDiffStatus>;
  polarity_inversions: PolarityInversion[];
  rho_deltas: Record<string, number>;
  config_diff: ConfigDeltaItem[];
  kpis: DiffKPIs;
}

export interface RunLangfuseResponse {
  configured: boolean;
  connected: boolean;
  run_id: string;
  trace_id?: string;
  count: number;
  observations: any[];
  message?: string;
}

export interface SchemaConfig {
  version: string;
  node_types: string[];
  relation_types: string[];
  node_definitions: Record<string, string>;
  relation_definitions: Record<string, string>;
  component_types: string[];
  argument_relation_types: string[];
  component_definitions: Record<string, string>;
  argument_relation_definitions: Record<string, string>;
  relation_polarities: Record<string, number>;
  component_partitions: Record<string, string>;
  scope_types?: string[];
  epistemic_statuses?: string[];
  symmetric_relations?: string[];
  functional_relations?: string[];
  inverse_relations?: Record<string, string>;
  predicate_aliases?: Record<string, any>;
}

export interface SchemaDiagnostic {
  code: string;
  severity: "error" | "warning" | "info";
  item_type: "node" | "relation" | "component" | "arg_relation" | "alias" | "global";
  item_id: string;
  message: string;
}

export interface OntologyValidateResponse {
  valid: boolean;
  error_count: number;
  warning_count: number;
  info_count: number;
  schema_fingerprint: string;
  diagnostics: SchemaDiagnostic[];
}

export interface SchemaFieldDiff {
  field: string;
  item_type: string;
  item_id: string;
  change_type: "added" | "removed" | "modified";
  before?: unknown;
  after?: unknown;
}

export interface OntologyRevisionSummary {
  revision_id: string;
  parent_revision_id?: string | null;
  schema_name: string;
  created_at: string;
  message: string;
  source: "studio" | "cli" | "sdk" | "reset";
  schema_fingerprint: string;
  run_count: number;
  diffs: SchemaFieldDiff[];
}

export interface PredicateMapping {
  predicate: string;
  polarity: -1 | 0 | 1;
  canonical?: string | null;
  definition?: string | null;
}

export interface UnmappedPredicateInfo {
  predicate: string;
  occurrences: number;
  sample_runs: string[];
}

export interface DecisionPhaseGates {
  phase2_entity_discovery: boolean;
  phase3_global_relations: boolean;
  phase4_argument_mining: boolean;
  phase4_entity_maturation: boolean;
  phase5_fusion: boolean;
  phase6_theorynet: boolean;
}

export interface DecisionEngineSettings {
  provider: "laya" | "auto" | "mlx" | "transformers" | "onnx" | "stub" | "none";
  model_checkpoint: string;
  device: "auto" | "mps" | "cuda" | "cpu";
  fast_exit_threshold: number;
  uncertainty_threshold: number;
  stochastic_audit_rate: number;
  phase_gates: DecisionPhaseGates;
}

export interface DecisionEngineStatusResponse {
  provider: string;
  model_checkpoint: string;
  device: string;
  mlx_available: boolean;
  cuda_available: boolean;
  checkpoint_cached: boolean;
  checkpoint_path?: string | null;
  vram_allocated_mb?: number | null;
  latency_benchmark_ms?: number | null;
  benchmark_latency_p50_ms?: number | null;
  active: boolean;
  available?: boolean;
  model_metadata?: Record<string, any>;
}

export interface DecisionTestRequest {
  primitive: "noul" | "choice" | "score";
  input_text: string;
  question?: string | null;
  candidate_labels?: string[];
  hypothesis_text?: string | null;
  provider?: string;
  model_checkpoint?: string;
  device?: string;
  fast_exit_threshold?: number;
  uncertainty_threshold?: number;
}


export interface DecisionTestResponse {
  decision_id: string;
  primitive: "noul" | "choice" | "score";
  prediction: string | number;
  confidence: number;
  empirical_accuracy: number;
  conformal_set: string[];
  tier: "fast_exit" | "system1" | "system2";
  latency_ms: number;
  tokens_saved: number;
  is_mock?: boolean;
  probabilities?: Record<string, number>;
  engine_backend?: string;
  warning?: string | null;
}

export interface BorderlineDecisionItem {
  decision_id: string;
  run_id: string;
  phase: string;
  primitive: "noul" | "choice" | "score";
  tier: "fast_exit" | "system1" | "system2" | "stochastic_audit";
  timestamp: string;
  confidence: number;
  empirical_accuracy: number;
  margin: number;
  conformal_set: string[];
  prediction: string | number;
  context: {
    input_text?: string;
    candidate_labels?: string[];
    hypothesis?: string;
    source_name?: string;
    target_name?: string;
  };
  adjudicated_value?: string | number | null;
  adjudicated_by?: string | null;
  adjudicated_at?: string | null;
  adjudication_notes?: string | null;
}

export interface DecisionAdjudicationRequest {
  adjudicated_value: string | number;
  adjudicated_by?: string;
  notes?: string;
}

export interface ActiveLearningExportResponse {
  status: "success";
  exported_count: number;
  target_file: string;
  format: "jsonl";
}

export interface ModalResolverSettings {
  mode: "guardrail" | "convex" | "structural_only" | "engine_only";
  fusion_alpha: number;
  default_base_score: number;
}

export interface EngineSettings {
  schema_config: SchemaConfig;
  predicate_aliases: Record<string, any>;
  models: {
    llm_model: string;
    embedding_model: string;
    reranker_model: string;
    temperature: number;
    seed?: number | null;
    llm_api_base?: string | null;
    thinking_level: string;
  };
  decision_engine: DecisionEngineSettings;
  modal_resolver?: ModalResolverSettings;
  updated_at: string;
}

export interface EngineSettingsPatch {
  schema_config?: Partial<SchemaConfig>;
  predicate_aliases?: Record<string, any>;
  models?: Partial<EngineSettings["models"]>;
  decision_engine?: Partial<DecisionEngineSettings>;
  modal_resolver?: Partial<ModalResolverSettings>;
}

export type EvaluationOutcome = "pass" | "fail" | "warning" | "inconclusive";

export interface EvaluationMetricValue {
  name: string;
  value: number;
  unit?: string;
  threshold?: number | null;
  passes_threshold?: boolean | null;
}

export interface ModelDecompositionEntry {
  class_name: string;
  symbol: string;
  reference_count: number;
  predicted_count: number;
  matched_count: number;
  completeness: number;
}

export interface PosetEvaluationDetail {
  is_dag: boolean;
  root_element?: string | null;
  root_conformity: boolean;
  transitive_reduction_f1: number;
  reachability_f1: number;
  predicted_edge_count: number;
  reference_edge_count: number;
}

export interface PolarityConcordanceDetail {
  polarity_accuracy: number;
  polarity_conflict_rate: number;
  conflicting_pairs_count: number;
  agreed_pairs_count: number;
}

export interface RetrievalEvaluationDetail {
  mrr: number;
  hits_at_1: number;
  hits_at_3: number;
  hits_at_10: number;
  ndcg: number;
  num_queries: number;
}

export interface EvaluationConfidenceInterval {
  lower: number;
  upper: number;
  confidence_level: number;
  method: string;
  resamples: number;
  low_power: boolean;
}

export interface ComparativeMetricDelta {
  metric_name: string;
  value_baseline: number;
  value_pipeline: number;
  delta: number;
  favorable?: boolean | null;
  winner?: string;
  domain?: string | null;
  ci?: EvaluationConfidenceInterval | null;
  p_value?: number | null;
  adjusted_p_value?: number | null;
  effect_size?: number | null;
  commensurable_domain?: boolean | null;
  low_power?: boolean | null;
}

export interface EvaluationLevelResult {
  run_id: string;
  level: string;
  phase_name?: string | null;
  dataset_ref?: string | null;
  outcome: EvaluationOutcome;
  metrics: EvaluationMetricValue[];
  notes?: Record<string, any>;
  evaluated_at: string;
}

export interface EvaluationReportSummary {
  evaluation_id: string;
  run_ids: string[];
  dataset_ref?: string | null;
  dataset_type: string;
  outcome: EvaluationOutcome;
  created_at: string;
  key_metrics: Record<string, number>;
  has_markdown: boolean;
  has_baseline: boolean;
}

export interface CostLatencyProfile {
  wall_clock_seconds: number;
  stage_latencies_seconds?: Record<string, number>;
  billed_prompt_tokens: number;
  billed_completion_tokens: number;
  cached_prompt_tokens: number;
  cached_completion_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  cached_llm_hits: number;
  estimated_billed_cost_usd: number;
  estimated_total_cost_usd: number;
  peak_memory_mb?: number | null;
  system1_fast_exit_rate?: number | null;
  lean_kernel_seconds?: number | null;
}

export interface ContractEvaluationReport {
  evaluation_id: string;
  dataset_id: string;
  provenance?: Record<string, unknown>;
  cost_profile?: CostLatencyProfile;
  slices?: Array<Record<string, unknown>>;
  alignments?: Array<Record<string, unknown>>;
  outcome: EvaluationOutcome;
  summary?: string;
  created_at?: string;
}

export interface EvaluationReportDetail extends EvaluationReportSummary {
  results_by_level: Record<string, EvaluationLevelResult[]>;
  model_decomposition: ModelDecompositionEntry[];
  poset_detail?: PosetEvaluationDetail | null;
  polarity_detail?: PolarityConcordanceDetail | null;
  retrieval_detail?: RetrievalEvaluationDetail | null;
  comparative_deltas: ComparativeMetricDelta[];
  summary_markdown: string;
  omitted_components: string[];
  violations: Record<string, any>[];
  contract_report?: ContractEvaluationReport | Record<string, unknown> | null;
}

export interface BenchmarkSplitResource {
  name: string;
  path: string;
  format: string;
  item_count?: number | null;
  size_bytes?: number | null;
}

export interface BourbakiInvariantsSummary {
  mp_count: number;
  m_count: number;
  mpp_count: number;
  c_count: number;
  i_count: number;
  total_atoms: number;
  total_relations: number;
  is_dag: boolean;
  root_elements: string[];
  specialization_depth: number;
}

export interface PosetPreviewNode {
  id: string;
  label: string;
  class_name: string;
  level: number;
}

export interface PosetPreviewEdge {
  source: string;
  target: string;
  predicate: string;
}

export interface PosetPreviewGraph {
  nodes: PosetPreviewNode[];
  edges: PosetPreviewEdge[];
}

export interface StructuralistSpecialization {
  formal_framework: string;
  invariants: BourbakiInvariantsSummary;
  poset_preview: PosetPreviewGraph;
  bound_document_id?: string | null;
  bound_document_pages?: number | null;
  annotated_bbox_count: number;
}

export interface RetrievalSpecialization {
  query_count: number;
  query_categories: string[];
  target_metrics: string[];
  sample_queries: Array<{
    id: string;
    text: string;
    category?: string;
    target_nodes?: string[];
  }>;
}

export interface ExtractionSpecialization {
  entity_types: string[];
  relation_types: string[];
  document_count: number;
  sentence_count: number;
}

export interface BenchmarkPreviewRecord {
  record_id: string;
  type: string;
  class_or_category: string;
  label_or_text: string;
  source_doc?: string | null;
  page?: number | null;
  bbox?: number[] | null;
  extra?: Record<string, any>;
}

export interface BenchmarkPreviewResponse {
  benchmark_id: string;
  total_records: number;
  columns: string[];
  records: BenchmarkPreviewRecord[];
  format: string;
}

export type BenchmarkTier = "tier1_external" | "tier2_graph_qa" | "tier3_stnb";

export interface GraphQASpecialization {
  dataset_id: string;
  corpus_regime:
    | "zero_memorization"
    | "closed_book_stratified"
    | "counterfactual"
    | "legacy_uncontrolled";
  upper_bound_kind?: "gold_graph" | "gold_passages" | null;
  has_canonical_closed_book_mask: boolean;
  canonical_closed_book_mask_size: number;
  canonical_mask_reader_fingerprint?: string | null;
  item_count: number;
}

export interface BenchmarkDescriptor {
  id: string;
  name: string;
  description: string;
  task_type: string;
  dataset_type?: string | null;
  tier?: BenchmarkTier | null;
  gold_standard_path: string;
  queries_path?: string | null;
  available: boolean;
  version?: string;
  domain?: string;
  level?: number;
  splits?: Record<string, BenchmarkSplitResource>;
  target_metrics?: string[];
  license?: string;
  citation?: string | null;
  structuralist_details?: StructuralistSpecialization | null;
  retrieval_details?: RetrievalSpecialization | null;
  extraction_details?: ExtractionSpecialization | null;
  graph_qa_details?: GraphQASpecialization | null;
}

export interface EvaluateRunRequest {
  run_id: string;
  benchmark_id?: string | null;
  gold_standard_path?: string | null;
  queries_path?: string | null;
  strategy?: string | null;
  baseline?: string | null;
  min_mcc?: number;
  min_pfs?: number;
  sim_threshold?: number;
  delta_star?: number;
  mode?: string;
  evaluate_retrieval?: boolean;
  persist?: boolean;
  llm_model?: string | null;
  embedding_model?: string | null;
}

export interface CompareRunsRequest {
  run_id_a: string;
  run_id_b: string;
  gold_standard_path?: string | null;
  axis?: string;
}

export interface ComparativeEvaluationResponse {
  comparison_id: string;
  run_id_a: string;
  run_id_b: string;
  axis: string;
  dataset_ref?: string | null;
  deltas: ComparativeMetricDelta[];
  summary_markdown: string;
}

export interface EvaluateManifestRequest {
  manifest_path: string;
  baseline?: string | null;
  build_graph?: boolean;
}

export type EvaluationSubTab =
  | "suite15"
  | "canvas"
  | "epistemics"
  | "adjudication"
  | "calibration"
  | "grounding"
  | "retrieval";

export type EvaluationMode =
  | "catalog"
  | "leaderboard"
  | "inspector"
  | "longitudinal"
  | "execute";

export interface DynamicsStepDetail {
  step: string;
  delta_auxiliary: number;
  anomalies_count: number;
  delta_empirical: number;
  step_degeneration_index: number;
}

export interface DynamicsTrajectoryRequest {
  run_ids?: string[];
  snapshots?: Record<string, any>[];
  core_node_ids?: string[];
  epsilon?: number;
}

export interface DynamicsTrajectoryResponse {
  degeneration_index: number;
  is_progressive: boolean;
  core_invariant: boolean;
  delta_auxiliary: number;
  anomalies_count: number;
  delta_empirical_content: number;
  violated_invariance: Record<string, any>[];
  node_immunization_scores: Record<string, number>;
  trajectory: DynamicsStepDetail[];
  chart_data: {
    epochs: string[];
    steps: string[];
    di_series: number[];
    delta_auxiliary_series: number[];
    delta_empirical_series: number[];
    anomalies_series: number[];
    overall_degeneration_index: number;
    progressive_threshold: number;
    is_progressive: boolean;
    core_invariant: boolean;
  };
  summary_markdown: string;
}

export type AdjudicationDecision = "true_positive" | "false_positive" | "schema_alias";

export interface EdgeAdjudicationItem {
  adjudication_id: string;
  predicted_edge: Record<string, any>;
  reference_edge?: Record<string, any> | null;
  similarity_score?: number;
  decision: AdjudicationDecision;
  alias_target?: string | null;
  rationale?: string | null;
  adjudicated_by?: string | null;
  adjudicated_at?: string;
}

export interface AdjudicationRequest {
  items: EdgeAdjudicationItem[];
  gold_standard_path?: string | null;
  export_dataset_path?: string | null;
}

export interface EvaluationCurationExport {
  ledger_path: string;
  judgments_path: string;
  curation_ledger_fingerprint: string;
  krippendorff_alpha?: number | null;
}

export interface AdjudicationResponse {
  adjudicated_count: number;
  stored_items: EdgeAdjudicationItem[];
  exported_gold_path?: string | null;
  curation_export?: EvaluationCurationExport | null;
  message: string;
}

export type NodeAdjudicationDecision = "must_link" | "cannot_link";

export interface NodeAdjudicationItem {
  adjudication_id?: string;
  run_id: string;
  entity_ids: [string, string];
  decision: NodeAdjudicationDecision;
  adjudicated_by: string;
  rationale?: string;
  adjudicated_at?: string;
}

export interface NodeAdjudicationRequest {
  items: NodeAdjudicationItem[];
}

export interface NodeAdjudicationResponse {
  adjudicated_count: number;
  stored_items: NodeAdjudicationItem[];
  curation_export: EvaluationCurationExport;
}

export interface RubricRatingLevel {
  level: string;
  label: string;
  description: string;
  score: number;
}

export interface RubricCriterion {
  name: string;
  description: string;
  levels: RubricRatingLevel[];
}

export interface EvaluationRubric {
  rubric_id: string;
  name: string;
  description: string;
  domain: string;
  criteria: RubricCriterion[];
  metadata?: Record<string, any>;
  created_at?: string;
}

export interface EvaluationJudgment {
  artifact_ref: string;
  rubric_id: string;
  criterion: string;
  level: string;
  score: number;
  reviewer_id: string;
  run_id: string;
  notes: string;
  judged_at: string;
}

export interface RubricRatingSubmission {
  adjudication_id: string;
  artifact_ref: string;
  reviewer_id: string;
  level: string;
  notes?: string;
  judged_at?: string | null;
}

export interface RubricAdjudicationRequest {
  rubric_id: string;
  criterion: string;
  run_id: string;
  items: RubricRatingSubmission[];
}

export interface RubricAdjudicationItem {
  adjudication_id: string;
  rubric_fingerprint: string;
  judgment: EvaluationJudgment;
}

export interface RubricAdjudicationResponse {
  adjudicated_count: number;
  stored_items: RubricAdjudicationItem[];
  curation_export: EvaluationCurationExport;
}

export type EvaluationJobStatus = "pending" | "running" | "completed" | "failed" | "aborted";

export interface EvaluationJobDescriptor {
  job_id: string;
  status: EvaluationJobStatus;
  created_at: string;
  completed_at?: string | null;
  request_type: string;
  report_id?: string | null;
  study_id?: string | null;
  error?: string | null;
  report?: any | null;
}

export interface CancelEvaluationJobResponse {
  job_id: string;
  status: EvaluationJobStatus;
  message: string;
}

// =============================================================================
// Evaluation Workbench Types (ISSUE-026 - ISSUE-033)
// =============================================================================

export type NodeAlignmentStatus = "true_positive" | "false_positive" | "false_negative" | "borderline";

export type EdgeAlignmentStatus =
  | "true_positive"
  | "false_positive"
  | "false_negative"
  | "borderline"
  | "polarity_conflict";

export interface EvaluationNodeOverlay {
  id: string;
  label: string;
  class_name?: string | null;
  symbol?: string | null;
  alignment_status: NodeAlignmentStatus;
  gold_id?: string | null;
  similarity_score: number;
  is_ghost: boolean;
  properties?: Record<string, any>;
}

export interface EvaluationEdgeOverlay {
  id: string;
  source: string;
  target: string;
  predicate: string;
  alignment_status: EdgeAlignmentStatus;
  gold_predicate?: string | null;
  similarity_score: number;
  is_ghost: boolean;
  evidence_snippet?: string | null;
}

export interface EvaluationGraphOverlay {
  evaluation_id: string;
  run_id: string;
  benchmark_id?: string | null;
  nodes: EvaluationNodeOverlay[];
  edges: EvaluationEdgeOverlay[];
  summary_counts: Record<string, number>;
}

export interface AdjudicationQueueItem {
  candidate_id: string;
  evaluation_id: string;
  predicted_edge: Record<string, any>;
  reference_edge?: Record<string, any> | null;
  similarity_score: number;
  status: "pending" | "adjudicated";
  current_decision?: AdjudicationDecision | null;
  alias_target?: string | null;
  evidence_snippet?: string | null;
  confidence: number;
}

export interface AdjudicationQueueResponse {
  evaluation_id: string;
  total_candidates: number;
  pending_count: number;
  adjudicated_count: number;
  candidates: AdjudicationQueueItem[];
}

export interface AdjudicateAndRecalculateRequest {
  items: EdgeAdjudicationItem[];
  export_dataset_path?: string | null;
}

export interface AdjudicateAndRecalculateResponse {
  evaluation_id: string;
  adjudicated_count: number;
  updated_report: any;
  metric_deltas: Record<string, number>;
  message: string;
  curation_export?: {
    krippendorff_alpha?: number | null;
    ledger_fingerprint?: string | null;
  } | null;
}

export interface CalibrationBinDetail {
  bin_index: number;
  bin_lower: number;
  bin_upper: number;
  sample_count: number;
  mean_confidence: number;
  empirical_accuracy: number;
  calibration_gap: number;
}

export interface MiscalibratedAssertionItem {
  assertion_id: string;
  assertion_type: string;
  descriptor: string;
  confidence: number;
  empirical_match: boolean;
  discrepancy: number;
  evidence_text?: string | null;
  rationale?: string | null;
}

export interface CalibrationReportDetail {
  evaluation_id: string;
  run_id: string;
  expected_calibration_error: number;
  maximum_calibration_error: number;
  brier_score: number;
  is_well_calibrated: boolean | null;
  num_samples: number;
  bins: CalibrationBinDetail[];
  high_confidence_hallucinations: MiscalibratedAssertionItem[];
  chart_series: Record<string, any>;
}

export interface BoundingBoxCoordinates {
  page: number;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface TextSpanCoordinates {
  page: number;
  bbox: [number, number, number, number]; // [x0, y0, x1, y1] normalized
  is_continuation?: boolean;
}

export interface MultiModalEvidenceAnchor {
  anchor_id: string;
  doc_id: string;
  media_type: "text" | "figure" | "equation" | "table";
  verbatim_text?: string | null;
  char_start?: number | null;
  char_end?: number | null;
  bbox?: BoundingBoxCoordinates | null;
  spans?: TextSpanCoordinates[] | null;
  formula_latex?: string | null;
  image_uri?: string | null;
}

export interface GroundingEvaluationDetail {
  component_id: string;
  component_type: string;
  label: string;
  predicted_anchor?: MultiModalEvidenceAnchor | null;
  reference_anchor?: MultiModalEvidenceAnchor | null;
  iou_score: number;
  grounding_passed: boolean;
  failure_reason?: string | null;
}

export interface LeaderboardEntry {
  run_id: string;
  evaluation_id: string;
  benchmark_id: string;
  model_name?: string | null;
  prompt_strategy?: string | null;
  outcome: string;
  evaluated_at: string;
  metrics: Record<string, number>;
  total_cost_usd?: number | null;
  duration_seconds?: number | null;
  is_pareto_optimal: boolean;
}

export interface ParetoFrontierPoint {
  run_id: string;
  coordinates: Record<string, number>;
  dominated_by: string[];
}

export interface LeaderboardRequest {
  benchmark_id?: string | null;
  run_ids?: string[];
  pareto_axes?: string[];
  sort_by?: string;
  ascending?: boolean;
}

export interface LeaderboardResponse {
  benchmark_id?: string | null;
  total_runs: number;
  entries: LeaderboardEntry[];
  pareto_frontier: ParetoFrontierPoint[];
  summary_markdown: string;
}

export type SupportedPerturbationType = "typo_insertion" | "sentence_shuffle";

export type PerturbationType =
  | SupportedPerturbationType
  | "synonym_replacement"
  | "composite";

export interface PerturbationSweepPoint {
  noise_level: number;
  f1_score: number;
  mcc_score: number;
  poset_dag_valid: boolean;
  rdf_delta: number;
}

export interface NoiseRobustnessReportDetail {
  evaluation_id: string;
  run_id: string;
  overall_rdf: number;
  is_resilient: boolean;
  baseline_f1: number;
  worst_case_f1: number;
  breakdown_by_perturbation: Record<string, PerturbationSweepPoint[]>;
  chart_series: Record<string, any>;
}

export interface RDFPoint {
  metric_name: string;
  domain: string;
  intensity: number;
  higher_is_better: boolean;
  clean_value: number;
  perturbed_value: number;
  rdf?: number | null;
  raw_delta: number;
  guard_reason?: string | null;
}

export interface RobustnessIntensityRun {
  intensity: number;
  run_id: string;
  source_fingerprint?: string | null;
  text_mutated: boolean;
  fingerprint_changed_from_clean: boolean;
  report: ContractEvaluationReport;
  rdf_points: RDFPoint[];
}

export interface RobustnessSweepReport {
  dataset_id: string;
  perturbator_name: string;
  perturbator_fingerprint: string;
  truth_preserving: boolean;
  seed: number;
  intensities: number[];
  clean_run_id: string;
  clean_source_fingerprint?: string | null;
  runs: RobustnessIntensityRun[];
  aupc_by_metric: Record<string, number>;
  all_perturbed_fingerprints_distinct: boolean;
}

export interface RobustnessArtifact {
  schema_version: 1;
  evaluation_id: string;
  sweeps: RobustnessSweepReport[];
}

export interface StressTestRequest {
  benchmark_id: string;
  source_paths: string[];
  perturbation_types?: SupportedPerturbationType[];
  noise_levels?: number[];
  seed?: number;
}

export interface RetrievedCandidateItem {
  rank: number;
  node_id: string;
  label: string;
  class_name?: string | null;
  similarity_score: number;
  is_gold_target: boolean;
}

export interface CompetencyQueryDiagnosticItem {
  query_id: string;
  query_text: string;
  target_category?: string | null;
  expected_gold_nodes: string[];
  retrieved_candidates: RetrievedCandidateItem[];
  first_hit_rank?: number | null;
  reciprocal_rank: number;
  hits_at_1: boolean;
  hits_at_3: boolean;
  hits_at_10: boolean;
  failure_mode?: string | null;
}

export interface RetrievalDiagnosticsResponse {
  evaluation_id: string;
  total_queries: number;
  mrr: number;
  hits_at_1: number;
  hits_at_10: number;
  queries: CompetencyQueryDiagnosticItem[];
}

export interface BenchmarkValidationIssue {
  severity: "error" | "warning";
  rule_id: string;
  message: string;
  location?: string | null;
}

export interface BenchmarkValidationResult {
  is_valid: boolean;
  total_entities: number;
  total_triples: number;
  is_dag: boolean;
  root_element?: string | null;
  issues: BenchmarkValidationIssue[];
}

export interface RegisterBenchmarkRequest {
  id: string;
  name: string;
  description: string;
  task_type?: string;
  gold_standard_jsonld: string;
  queries_yaml?: string | null;
  file_format?: string | null;
  dataset_type?: string | null;
}

import type { components } from "./generated.d.ts";

export type ContractsManifest = components["schemas"]["ContractsManifest"];
export type DocumentBacklink = components["schemas"]["DocumentBacklink"];
export type DocumentChunk = components["schemas"]["DocumentChunk"];
export type DocumentDetail = components["schemas"]["DocumentDetail"];
export type DocumentSummary = components["schemas"]["DocumentSummary"];
export type SearchHit = components["schemas"]["SearchHit"];
export type SearchResponse = components["schemas"]["SearchResponse"];
export type ReviewQueueKind =
  | "conformal_borderline"
  | "dialectical_conflict"
  | "entity_resolution"
  | "unmapped_predicates"
  | "argument_harvesting"
  | "eval_adjudication";
export type ReviewItemStatus = "open" | "staged" | "resolved" | "preserved";
export type ReviewActionKind =
  | "merge"
  | "split"
  | "invert_polarity"
  | "retire_spurious"
  | "map_predicate"
  | "conformal_resolve"
  | "harvest_warrant"
  | "mark_paradigm_tension"
  | "unstage";
export type AblationArtifact = components["schemas"]["AblationArtifact"];
export type AblationStudyResult = components["schemas"]["AblationStudyResult"];
export type AblationTableRow = components["schemas"]["AblationTableRow"];
export type AblationVariantResult = components["schemas"]["AblationVariantResult"];
export type AblationRunTelemetry = components["schemas"]["AblationRunTelemetry"];
export type OracleVsCompoundedResult = components["schemas"]["OracleVsCompoundedResult"];
export type StageAblationRequest = components["schemas"]["StageAblationRequest"];
export type StageAblationVariant = components["schemas"]["StageAblationVariant"];
export type StageAblationStageKey = StageAblationRequest["stage_key"];
export type EvaluationComparison = components["schemas"]["EvaluationComparison"];
export type PairedMetricDelta = components["schemas"]["PairedMetricDelta"];
export type BDUProjection = components["schemas"]["BDUProjection"];
export type ReviewEvidenceAnchor = components["schemas"]["ReviewEvidenceAnchor"];
export type StagedReviewOperation = components["schemas"]["StagedReviewOperation"];
export type ReviewQueueItem = components["schemas"]["ReviewQueueItem"];
export type ReviewQueueCount = components["schemas"]["ReviewQueueCount"];
export type ReviewSummary = components["schemas"]["ReviewSummary"];
export type ReviewQueuePage = components["schemas"]["ReviewQueuePage"];
export type StagedReviewOperationInput = components["schemas"]["StagedReviewOperationInput"];
export type ReviewStagingState = components["schemas"]["ReviewStagingState"];
export type ExportCurationLedgerResponse = components["schemas"]["ExportCurationLedgerResponse"];


