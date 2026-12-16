/**
 * Typed HTTP client for Episteme Studio REST API.
 */

import type {
    AblationArtifact,
  StageAblationRequest,
    ActiveLearningExportResponse,
    AdjudicateAndRecalculateRequest,
    AdjudicateAndRecalculateResponse,
    AdjudicationQueueResponse,
    AdjudicationRequest,
    AdjudicationResponse,
    AvailableInputDoc,
    BenchmarkDescriptor,
    BenchmarkPreviewResponse,
    BenchmarkValidationResult,
    BorderlineDecisionItem,
    CalibrationReportDetail,
    CancelEvaluationJobResponse,
    Capabilities,
    ComparativeEvaluationResponse,
    CompareRunsRequest,
    ComputeOverlayRequest,
    ConfigPatch,
    ConfigView,
    ContractsManifest,
    CypherResult,
    DecisionAdjudicationRequest,
    DecisionEngineStatusResponse,
    DecisionTestRequest,
    DecisionTestResponse,
    DocumentDetail,
    DocumentSummary,
    DynamicsTrajectoryRequest,
    DynamicsTrajectoryResponse,
    EdgeAdjudicationItem,
    EngineSettings,
    EngineSettingsPatch,
    OntologyRevisionSummary,
    OntologyValidateResponse,
    EvaluateManifestRequest,
    EvaluateRunRequest,
    EvaluationGraphOverlay,
    EvaluationJobDescriptor,
    EvaluationReportDetail,
    EvaluationReportSummary,
    EvaluationRubric,
    ExecuteMetricRequest,
    ExecutionStatusResponse,
    ExportCurationLedgerResponse,
    GraphDiffView,
    GraphView,
    GroundingEvaluationDetail,
    InvalidationPreview,
    LangfuseStatusResponse,
    LangfuseTestRequest,
    LeaderboardRequest,
    LeaderboardResponse,
    MetricDescriptor,
    MetricExecutionQueuedResponse,
    MetricResult,
    Neo4jConnectPayload,
    Neo4jConnectResponse,
    Neo4jStatusResponse,
    NodeAdjudicationItem,
    NodeAdjudicationRequest,
    NodeAdjudicationResponse,
    NoiseRobustnessReportDetail,
    Overlay,
    PredicateMapping,
    PromptResolveRequest,
    PromptResolveResponse,
    RegisterBenchmarkRequest,
    RetrievalDiagnosticsResponse,
    ReviewItemStatus,
    ReviewQueueKind,
    ReviewQueuePage,
    ReviewStagingState,
    ReviewSummary,
    RobustnessArtifact,
    RubricAdjudicationItem,
    RubricAdjudicationRequest,
    RubricAdjudicationResponse,
    RunDetail,
    RunLangfuseResponse,
    RunSummary,
    SchemaConfig,
    StagedReviewOperationInput,
    SearchResponse,
    StartRunPayload,
    StressTestRequest,
    UnmappedPredicateInfo,
} from "./types.ts";

const BASE_URL = "";

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let errorData: any;
    try {
      errorData = await res.json();
    } catch {
      errorData = { title: res.statusText, status: res.status };
    }
    throw errorData;
  }
  return res.json();
}

async function handleTextResponse(res: Response): Promise<string> {
  if (!res.ok) {
    let errorData: any;
    try {
      errorData = await res.json();
    } catch {
      errorData = { title: res.statusText, status: res.status };
    }
    throw errorData;
  }
  return res.text();
}

export const api = {
  async getHealth(): Promise<{ status: string }> {
    const res = await fetch(`${BASE_URL}/api/health`);
    return handleResponse(res);
  },

  async getCapabilities(): Promise<Capabilities> {
    const res = await fetch(`${BASE_URL}/api/capabilities`);
    return handleResponse(res);
  },

  async getSchema(): Promise<Record<string, any>> {
    const res = await fetch(`${BASE_URL}/api/schema`);
    return handleResponse(res);
  },

  async listRuns(): Promise<RunSummary[]> {
    const res = await fetch(`${BASE_URL}/api/runs`);
    return handleResponse(res);
  },

  async getRun(runId: string): Promise<RunDetail> {
    const res = await fetch(`${BASE_URL}/api/runs/${encodeURIComponent(runId)}`);
    return handleResponse(res);
  },

  async startRun(payload: StartRunPayload): Promise<RunSummary> {
    const res = await fetch(`${BASE_URL}/api/runs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async cancelRun(runId: string): Promise<RunSummary> {
    const res = await fetch(`${BASE_URL}/api/runs/${encodeURIComponent(runId)}/cancel`, {
      method: "POST",
    });
    return handleResponse(res);
  },

  async getRunGraph(runId: string, budget?: number, useRunSchema = false): Promise<GraphView> {
    const params = new URLSearchParams();
    if (budget) params.set("budget", budget.toString());
    if (useRunSchema) params.set("use_run_schema", "true");
    const query = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${BASE_URL}/api/runs/${encodeURIComponent(runId)}/graph${query}`);
    return handleResponse(res);
  },

  async getEvidence(runId: string, nodeId: string): Promise<any> {
    const res = await fetch(
      `${BASE_URL}/api/runs/${encodeURIComponent(runId)}/evidence/${encodeURIComponent(nodeId)}`
    );
    return handleResponse(res);
  },

  async getRunLangfuseStats(
    runId: string,
    options?: { host?: string; publicKey?: string; secretKey?: string; limit?: number }
  ): Promise<RunLangfuseResponse> {
    const params = new URLSearchParams();
    if (options?.host) params.set("host", options.host);
    if (options?.publicKey) params.set("public_key", options.publicKey);
    if (options?.secretKey) params.set("secret_key", options.secretKey);
    if (options?.limit) params.set("limit", options.limit.toString());
    const query = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${BASE_URL}/api/runs/${encodeURIComponent(runId)}/langfuse${query}`);
    return handleResponse(res);
  },

  async executeCypher(query: string, params?: Record<string, any>, limit?: number): Promise<CypherResult> {
    const res = await fetch(`${BASE_URL}/api/graph/cypher`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, params: params || {}, limit }),
    });
    return handleResponse(res);
  },

  async getNeo4jStatus(): Promise<Neo4jStatusResponse> {
    const res = await fetch(`${BASE_URL}/api/graph/status`);
    return handleResponse(res);
  },

  async connectNeo4j(payload: Neo4jConnectPayload): Promise<Neo4jConnectResponse> {
    const res = await fetch(`${BASE_URL}/api/graph/connect`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async disconnectNeo4j(): Promise<{ status: string; neo4j: boolean }> {
    const res = await fetch(`${BASE_URL}/api/graph/disconnect`, {
      method: "POST",
    });
    return handleResponse(res);
  },

  async getNeo4jGraphView(limit?: number, layer?: number): Promise<GraphView> {
    const params = new URLSearchParams();
    if (limit) params.set("limit", limit.toString());
    if (layer) params.set("layer", layer.toString());
    const query = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${BASE_URL}/api/graph/view${query}`);
    return handleResponse(res);
  },

  async expandNeo4jGraph(seeds: string[], depth = 1, limit?: number): Promise<GraphView> {
    const params = new URLSearchParams();
    seeds.forEach((s) => params.append("seeds", s));
    params.set("depth", depth.toString());
    if (limit) params.set("limit", limit.toString());
    const res = await fetch(`${BASE_URL}/api/graph/expand?${params.toString()}`);
    return handleResponse(res);
  },

  async listOverlays(graphVersion?: string): Promise<Overlay[]> {
    const params = new URLSearchParams();
    if (graphVersion) params.set("graph_version", graphVersion);
    const query = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${BASE_URL}/api/overlays${query}`);
    return handleResponse(res);
  },

  async computeOverlay(payload: ComputeOverlayRequest): Promise<Overlay> {
    const res = await fetch(`${BASE_URL}/api/overlays`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async getEffectiveConfig(profileId?: string): Promise<ConfigView> {
    const params = new URLSearchParams();
    if (profileId) params.set("profile_id", profileId);
    const query = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${BASE_URL}/api/config/effective${query}`);
    return handleResponse(res);
  },

  async listProfiles(): Promise<string[]> {
    const res = await fetch(`${BASE_URL}/api/config/profiles`);
    return handleResponse(res);
  },

  async previewInvalidation(payload: ConfigPatch): Promise<InvalidationPreview> {
    const res = await fetch(`${BASE_URL}/api/config/invalidation-preview`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async resolvePrompts(payload: PromptResolveRequest): Promise<PromptResolveResponse> {
    const res = await fetch(`${BASE_URL}/api/config/prompts/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async getAvailableInputs(): Promise<AvailableInputDoc[]> {
    const res = await fetch(`${BASE_URL}/api/config/inputs`);
    return handleResponse(res);
  },

  async uploadInputFile(file: File): Promise<AvailableInputDoc> {
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch(`${BASE_URL}/api/config/inputs/upload`, {
      method: "POST",
      body: formData,
    });
    return handleResponse(res);
  },

  async getLangfuseStatus(): Promise<LangfuseStatusResponse> {
    const res = await fetch(`${BASE_URL}/api/config/langfuse/status`);
    return handleResponse(res);
  },

  async testLangfuseConnection(payload: LangfuseTestRequest): Promise<LangfuseStatusResponse> {
    const res = await fetch(`${BASE_URL}/api/config/langfuse/test`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async getMetricDefinitions(): Promise<MetricDescriptor[]> {
    const res = await fetch(`${BASE_URL}/api/metrics/definitions`);
    return handleResponse(res);
  },

  async executeMetric(
    payload: ExecuteMetricRequest,
    signal?: AbortSignal
  ): Promise<MetricResult | MetricExecutionQueuedResponse> {
    const res = await fetch(`${BASE_URL}/api/metric-executions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal,
    });
    return handleResponse(res);
  },

  async getMetricExecution(
    executionId: string,
    signal?: AbortSignal
  ): Promise<ExecutionStatusResponse> {
    const res = await fetch(`${BASE_URL}/api/metric-executions/${encodeURIComponent(executionId)}`, {
      signal,
    });
    return handleResponse(res);
  },

  async cancelMetricExecution(
    executionId: string
  ): Promise<{ execution_id: string; status: string }> {
    const res = await fetch(`${BASE_URL}/api/metric-executions/${encodeURIComponent(executionId)}`, {
      method: "DELETE",
    });
    return handleResponse(res);
  },

  async getRunDiff(
    baseId: string,
    targetId: string,
    weightShiftThreshold: number = 0.15
  ): Promise<GraphDiffView> {
    const params = new URLSearchParams({
      base_id: baseId,
      target_id: targetId,
      weight_shift_threshold: weightShiftThreshold.toString(),
    });
    const res = await fetch(`${BASE_URL}/api/diff/runs?${params.toString()}`);
    return handleResponse(res);
  },

  async getEngineSettings(): Promise<EngineSettings> {
    const res = await fetch(`${BASE_URL}/api/engine/settings`);
    return handleResponse(res);
  },

  async updateEngineSettings(patch: EngineSettingsPatch): Promise<EngineSettings> {
    const res = await fetch(`${BASE_URL}/api/engine/settings`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
    return handleResponse(res);
  },

  async resetEngineSettings(): Promise<EngineSettings> {
    const res = await fetch(`${BASE_URL}/api/engine/settings/reset`, {
      method: "POST",
    });
    return handleResponse(res);
  },

  async getEngineSchema(): Promise<SchemaConfig> {
    const res = await fetch(`${BASE_URL}/api/engine/schema`);
    return handleResponse(res);
  },

  async getUnmappedPredicates(): Promise<UnmappedPredicateInfo[]> {
    const res = await fetch(`${BASE_URL}/api/engine/unmapped-predicates`);
    return handleResponse(res);
  },

  async mapUnmappedPredicate(mapping: PredicateMapping): Promise<EngineSettings> {
    const res = await fetch(`${BASE_URL}/api/engine/map-predicate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(mapping),
    });
    return handleResponse(res);
  },

  async validateOntology(schemaConfig?: SchemaConfig): Promise<OntologyValidateResponse> {
    const res = await fetch(`${BASE_URL}/api/engine/ontology/validate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(schemaConfig ? { schema_config: schemaConfig } : {}),
    });
    return handleResponse(res);
  },

  async listOntologyRevisions(params?: {
    schema_name?: string;
    item_type?: string;
    item_id?: string;
  }): Promise<OntologyRevisionSummary[]> {
    const qs = new URLSearchParams();
    if (params?.schema_name) qs.set("schema_name", params.schema_name);
    if (params?.item_type) qs.set("item_type", params.item_type);
    if (params?.item_id) qs.set("item_id", params.item_id);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    const res = await fetch(`${BASE_URL}/api/engine/ontology/revisions${suffix}`);
    return handleResponse(res);
  },

  async getDecisionStatus(): Promise<DecisionEngineStatusResponse> {
    const res = await fetch(`${BASE_URL}/api/engine/decision/status`);
    return handleResponse(res);
  },

  async testDecision(payload: DecisionTestRequest): Promise<DecisionTestResponse> {
    const res = await fetch(`${BASE_URL}/api/engine/decision/test`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async getBorderlineDecisions(
    runId: string,
    params?: { phase?: string; primitive?: string; limit?: number }
  ): Promise<BorderlineDecisionItem[]> {
    const q = new URLSearchParams();
    if (params?.phase) q.set("phase", params.phase);
    if (params?.primitive) q.set("primitive", params.primitive);
    if (params?.limit) q.set("limit", params.limit.toString());
    const query = q.toString() ? `?${q.toString()}` : "";
    const res = await fetch(`${BASE_URL}/api/runs/${encodeURIComponent(runId)}/decisions/borderline${query}`);
    return handleResponse(res);
  },

  async adjudicateDecision(
    runId: string,
    decisionId: string,
    payload: DecisionAdjudicationRequest
  ): Promise<BorderlineDecisionItem> {
    const res = await fetch(
      `${BASE_URL}/api/runs/${encodeURIComponent(runId)}/decisions/${encodeURIComponent(decisionId)}/adjudicate`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
    return handleResponse(res);
  },

  async exportActiveLearning(runId: string): Promise<ActiveLearningExportResponse> {
    const res = await fetch(
      `${BASE_URL}/api/runs/${encodeURIComponent(runId)}/decisions/export-active-learning`,
      {
        method: "POST",
      }
    );
    return handleResponse(res);
  },

  // ===========================================================================
  // Evaluation Workbench API (/api/evaluation/*)
  // ===========================================================================

  async listEvaluationReports(params?: {
    run_id?: string;
    outcome?: string;
  }): Promise<EvaluationReportSummary[]> {
    const q = new URLSearchParams();
    if (params?.run_id) q.set("run_id", params.run_id);
    if (params?.outcome) q.set("outcome", params.outcome);
    const query = q.toString() ? `?${q.toString()}` : "";
    const res = await fetch(`${BASE_URL}/api/evaluation/reports${query}`);
    return handleResponse(res);
  },

  async getEvaluationReport(evaluationId: string): Promise<EvaluationReportDetail> {
    const res = await fetch(
      `${BASE_URL}/api/evaluation/reports/${encodeURIComponent(evaluationId)}`
    );
    return handleResponse(res);
  },

  async getEvaluationReportMarkdown(evaluationId: string): Promise<string> {
    const res = await fetch(
      `${BASE_URL}/api/evaluation/reports/${encodeURIComponent(evaluationId)}/markdown`
    );
    return handleTextResponse(res);
  },

  async evaluateRun(payload: EvaluateRunRequest): Promise<EvaluationReportDetail> {
    const res = await fetch(`${BASE_URL}/api/evaluation/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async evaluateManifest(payload: EvaluateManifestRequest): Promise<EvaluationReportDetail> {
    const res = await fetch(`${BASE_URL}/api/evaluation/manifest`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async compareEvaluationRuns(payload: CompareRunsRequest): Promise<ComparativeEvaluationResponse> {
    const res = await fetch(`${BASE_URL}/api/evaluation/compare`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async listBenchmarks(): Promise<BenchmarkDescriptor[]> {
    const res = await fetch(`${BASE_URL}/api/evaluation/benchmarks`);
    return handleResponse(res);
  },

  async getBenchmarkPreview(
    benchmarkId: string,
    limit: number = 50
  ): Promise<BenchmarkPreviewResponse> {
    const res = await fetch(
      `${BASE_URL}/api/evaluation/benchmarks/${encodeURIComponent(benchmarkId)}/preview?limit=${limit}`
    );
    return handleResponse(res);
  },

  async registerBenchmark(payload: RegisterBenchmarkRequest): Promise<BenchmarkDescriptor> {
    const res = await fetch(`${BASE_URL}/api/evaluation/benchmarks`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async validateBenchmark(
    content: string,
    companionContent?: string | null
  ): Promise<BenchmarkValidationResult> {
    const payload: Record<string, string> = { content };
    if (companionContent !== undefined && companionContent !== null) {
      payload.companion_content = companionContent;
    }
    const res = await fetch(`${BASE_URL}/api/evaluation/benchmarks/validate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async listEvaluationManifests(): Promise<Record<string, any>[]> {
    const res = await fetch(`${BASE_URL}/api/evaluation/manifests`);
    return handleResponse(res);
  },

  async calculateDynamicsTrajectory(
    payload: DynamicsTrajectoryRequest
  ): Promise<DynamicsTrajectoryResponse> {
    const res = await fetch(`${BASE_URL}/api/evaluation/dynamics/trajectory`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async submitAdjudications(payload: AdjudicationRequest): Promise<AdjudicationResponse> {
    const res = await fetch(`${BASE_URL}/api/evaluation/adjudications`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async listAdjudications(): Promise<EdgeAdjudicationItem[]> {
    const res = await fetch(`${BASE_URL}/api/evaluation/adjudications`);
    return handleResponse(res);
  },

  async listNodeAdjudications(): Promise<NodeAdjudicationItem[]> {
    const res = await fetch(`${BASE_URL}/api/evaluation/adjudications/nodes`);
    return handleResponse(res);
  },

  async recordNodeAdjudications(
    payload: NodeAdjudicationRequest
  ): Promise<NodeAdjudicationResponse> {
    const res = await fetch(`${BASE_URL}/api/evaluation/adjudications/nodes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async listRubricDefinitions(): Promise<EvaluationRubric[]> {
    const res = await fetch(`${BASE_URL}/api/evaluation/adjudications/rubrics/definitions`);
    return handleResponse(res);
  },

  async listRubricAdjudications(): Promise<RubricAdjudicationItem[]> {
    const res = await fetch(`${BASE_URL}/api/evaluation/adjudications/rubrics`);
    return handleResponse(res);
  },

  async recordRubricAdjudications(
    payload: RubricAdjudicationRequest
  ): Promise<RubricAdjudicationResponse> {
    const res = await fetch(`${BASE_URL}/api/evaluation/adjudications/rubrics`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async startManifestEvaluationJob(
    payload: EvaluateManifestRequest
  ): Promise<EvaluationJobDescriptor> {
    const res = await fetch(`${BASE_URL}/api/evaluation/jobs/manifest`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async startRunEvaluationJob(payload: EvaluateRunRequest): Promise<EvaluationJobDescriptor> {
    const res = await fetch(`${BASE_URL}/api/evaluation/jobs/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async getEvaluationJob(jobId: string): Promise<EvaluationJobDescriptor> {
    const res = await fetch(
      `${BASE_URL}/api/evaluation/jobs/${encodeURIComponent(jobId)}`
    );
    return handleResponse(res);
  },

  async cancelEvaluationJob(jobId: string): Promise<CancelEvaluationJobResponse> {
    const res = await fetch(
      `${BASE_URL}/api/evaluation/jobs/${encodeURIComponent(jobId)}/cancel`,
      { method: "POST" }
    );
    return handleResponse(res);
  },

  async getEvaluationGraphOverlay(
    evaluationId: string,
    runIdOrParams?:
      | string
      | {
          runId?: string;
          benchmarkId?: string;
          includeGhosts?: boolean;
          filterStatus?: string;
        },
    benchmarkId?: string
  ): Promise<EvaluationGraphOverlay> {
    const q = new URLSearchParams();
    if (typeof runIdOrParams === "string") {
      if (runIdOrParams) q.set("run_id", runIdOrParams);
      if (benchmarkId) q.set("benchmark_id", benchmarkId);
    } else if (runIdOrParams) {
      if (runIdOrParams.runId) q.set("run_id", runIdOrParams.runId);
      if (runIdOrParams.benchmarkId) q.set("benchmark_id", runIdOrParams.benchmarkId);
      if (runIdOrParams.includeGhosts !== undefined) {
        q.set("include_ghosts", runIdOrParams.includeGhosts.toString());
      }
      if (runIdOrParams.filterStatus) q.set("filter_status", runIdOrParams.filterStatus);
    }
    const query = q.toString() ? `?${q.toString()}` : "";
    const res = await fetch(
      `${BASE_URL}/api/evaluation/reports/${encodeURIComponent(evaluationId)}/graph-overlay${query}`
    );
    return handleResponse(res);
  },

  async getAdjudicationQueue(
    evaluationId: string,
    params?: {
      status?: "all" | "pending" | "adjudicated";
      min_similarity?: number;
      max_similarity?: number;
      min_sim?: number;
      max_sim?: number;
    }
  ): Promise<AdjudicationQueueResponse> {
    const q = new URLSearchParams();
    if (params?.status) q.set("status", params.status);
    const minVal = params?.min_sim ?? params?.min_similarity;
    if (minVal !== undefined) q.set("min_sim", minVal.toString());
    const maxVal = params?.max_sim ?? params?.max_similarity;
    if (maxVal !== undefined) q.set("max_sim", maxVal.toString());
    const query = q.toString() ? `?${q.toString()}` : "";
    const res = await fetch(
      `${BASE_URL}/api/evaluation/reports/${encodeURIComponent(evaluationId)}/adjudication-queue${query}`
    );
    return handleResponse(res);
  },

  async adjudicateAndRecalculate(
    evaluationId: string,
    payload: AdjudicateAndRecalculateRequest
  ): Promise<AdjudicateAndRecalculateResponse> {
    const res = await fetch(
      `${BASE_URL}/api/evaluation/reports/${encodeURIComponent(evaluationId)}/adjudicate-and-recalculate`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
    return handleResponse(res);
  },

  async getCalibrationReport(
    evaluationId: string,
    params?: {
      num_bins?: number;
      run_id?: string;
      min_confidence?: number;
      limit?: number;
    }
  ): Promise<CalibrationReportDetail> {
    const q = new URLSearchParams();
    if (params?.num_bins !== undefined) q.set("num_bins", params.num_bins.toString());
    if (params?.run_id) q.set("run_id", params.run_id);
    if (params?.min_confidence !== undefined) q.set("min_confidence", params.min_confidence.toString());
    if (params?.limit !== undefined) q.set("limit", params.limit.toString());
    const query = q.toString() ? `?${q.toString()}` : "";
    const res = await fetch(
      `${BASE_URL}/api/evaluation/reports/${encodeURIComponent(evaluationId)}/calibration${query}`
    );
    return handleResponse(res);
  },

  async getGroundingEvidence(
    evaluationId: string,
    componentId: string
  ): Promise<GroundingEvaluationDetail> {
    const res = await fetch(
      `${BASE_URL}/api/evaluation/reports/${encodeURIComponent(
        evaluationId
      )}/evidence/${encodeURIComponent(componentId)}`
    );
    return handleResponse(res);
  },

  async getLeaderboard(params?: {
    benchmark_id?: string;
    sort_by?: string;
    ascending?: boolean;
  }): Promise<LeaderboardResponse> {
    const q = new URLSearchParams();
    if (params?.benchmark_id) q.set("benchmark_id", params.benchmark_id);
    if (params?.sort_by) q.set("sort_by", params.sort_by);
    if (params?.ascending !== undefined) q.set("ascending", params.ascending.toString());
    const query = q.toString() ? `?${q.toString()}` : "";
    const res = await fetch(`${BASE_URL}/api/evaluation/leaderboard${query}`);
    return handleResponse(res);
  },

  async getLeaderboardPost(payload: LeaderboardRequest): Promise<LeaderboardResponse> {
    const res = await fetch(`${BASE_URL}/api/evaluation/leaderboard`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async stressTestEvaluation(payload: StressTestRequest): Promise<RobustnessArtifact> {
    const res = await fetch(`${BASE_URL}/api/evaluation/stress-test`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },

  async getNoiseRobustness(
    evaluationId: string
  ): Promise<RobustnessArtifact | NoiseRobustnessReportDetail> {
    const res = await fetch(
      `${BASE_URL}/api/evaluation/reports/${encodeURIComponent(evaluationId)}/robustness`
    );
    return handleResponse(res);
  },

  async getRetrievalDiagnostics(
    evaluationId: string,
    params?: { failed_only?: boolean; limit?: number }
  ): Promise<RetrievalDiagnosticsResponse> {
    const q = new URLSearchParams();
    if (params?.failed_only !== undefined) q.set("failed_only", params.failed_only.toString());
    if (params?.limit !== undefined) q.set("limit", params.limit.toString());
    const query = q.toString() ? `?${q.toString()}` : "";
    const res = await fetch(
      `${BASE_URL}/api/evaluation/reports/${encodeURIComponent(
        evaluationId
      )}/retrieval-diagnostics${query}`
    );
    return handleResponse(res);
  },

  async exportEvaluationReport(
    evaluationId: string,
    format: "latex" | "csv" | "jsonld" = "latex"
  ): Promise<string> {
    const res = await fetch(
      `${BASE_URL}/api/evaluation/reports/${encodeURIComponent(evaluationId)}/export?format=${format}`
    );
    return handleTextResponse(res);
  },

  async getContractsManifest(): Promise<ContractsManifest> {
    const res = await fetch(`${BASE_URL}/api/contracts/manifest`);
    return handleResponse(res);
  },

  async getConfigSchema(runId?: string | null): Promise<Record<string, any>> {
    const query = runId ? `?run_id=${encodeURIComponent(runId)}` : "";
    const res = await fetch(`${BASE_URL}/api/config/schema${query}`);
    return handleResponse(res);
  },

  async listRunDocuments(runId: string): Promise<DocumentSummary[]> {
    const res = await fetch(`${BASE_URL}/api/runs/${encodeURIComponent(runId)}/documents`);
    return handleResponse(res);
  },

  async getRunDocument(runId: string, docId: string): Promise<DocumentDetail> {
    const res = await fetch(
      `${BASE_URL}/api/runs/${encodeURIComponent(runId)}/documents/${encodeURIComponent(docId)}`
    );
    return handleResponse(res);
  },

  async searchCatalog(params: {
    q: string;
    run_id?: string | null;
    layers?: string | null;
    limit?: number;
    signal?: AbortSignal;
  }): Promise<SearchResponse> {
    const query = new URLSearchParams();
    query.set("q", params.q);
    if (params.run_id) query.set("run_id", params.run_id);
    if (params.layers) query.set("layers", params.layers);
    if (params.limit !== undefined) query.set("limit", String(params.limit));
    const res = await fetch(`${BASE_URL}/api/search?${query.toString()}`, {
      signal: params.signal,
    });
    return handleResponse(res);
  },

  async getReviewSummary(runId: string): Promise<ReviewSummary> {
    const res = await fetch(`${BASE_URL}/api/runs/${encodeURIComponent(runId)}/review/summary`);
    return handleResponse(res);
  },

  async listReviewItems(
    runId: string,
    params?: {
      queue?: ReviewQueueKind | null;
      status?: ReviewItemStatus | null;
      cursor?: string | null;
      limit?: number;
    }
  ): Promise<ReviewQueuePage> {
    const query = new URLSearchParams();
    if (params?.queue) query.set("queue", params.queue);
    if (params?.status) query.set("status", params.status);
    if (params?.cursor) query.set("cursor", params.cursor);
    if (params?.limit !== undefined) query.set("limit", String(params.limit));
    const qs = query.toString();
    const res = await fetch(
      `${BASE_URL}/api/runs/${encodeURIComponent(runId)}/review/items${qs ? `?${qs}` : ""}`
    );
    return handleResponse(res);
  },

  async getReviewStaging(runId: string): Promise<ReviewStagingState> {
    const res = await fetch(`${BASE_URL}/api/runs/${encodeURIComponent(runId)}/review/staging`);
    return handleResponse(res);
  },

  async stageReviewOperations(
    runId: string,
    operations: StagedReviewOperationInput[]
  ): Promise<ReviewStagingState> {
    const res = await fetch(`${BASE_URL}/api/runs/${encodeURIComponent(runId)}/review/stage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ operations }),
    });
    return handleResponse(res);
  },

  async exportReviewLedger(
    runId: string,
    payload?: { reviewer_id?: string; output_filename?: string | null; trigger_replay?: boolean }
  ): Promise<ExportCurationLedgerResponse> {
    const res = await fetch(
      `${BASE_URL}/api/runs/${encodeURIComponent(runId)}/review/export-ledger`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload ?? {}),
      }
    );
    return handleResponse(res);
  },

  async getAblationStudy(studyId: string): Promise<AblationArtifact> {
    const res = await fetch(
      `${BASE_URL}/api/evaluation/ablations/${encodeURIComponent(studyId)}`
    );
    return handleResponse(res);
  },

  async startStageAblationJob(
    payload: StageAblationRequest
  ): Promise<EvaluationJobDescriptor> {
    const res = await fetch(`${BASE_URL}/api/evaluation/jobs/ablation`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handleResponse(res);
  },
};

export const apiClient = api;

