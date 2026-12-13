/**
 * @file NoiseRobustnessPlot.tsx
 * @description Sub-View 3.6: Measured Pre-Stage-1 Noise Robustness (`RobustnessArtifact`)
 * & Pre-Stage-1 Stress-Test Sweep Launcher.
 *
 * Reference: ISSUE-161 / Suite 15 `ISSUE-131`
 */

import React, {useEffect, useMemo, useRef, useState} from "react";
import * as echarts from "echarts/core";
import {LineChart} from "echarts/charts";
import {GridComponent, LegendComponent, TitleComponent, TooltipComponent,} from "echarts/components";
import {CanvasRenderer} from "echarts/renderers";
import {
  Activity,
  AlertTriangle,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import {useEvaluationStore} from "../../../../store/evaluationStore";
import {useThemeStore} from "../../../../store/themeStore";
import {useCapabilitiesQuery, useContractsManifestQuery} from "../../../../api/queries";
import {deriveCapabilityGates} from "../../../../api/contractForms";
import {api} from "../../../../api/client";
import type {StressTestRequest, SupportedPerturbationType} from "../../../../api/types";
import {
  normalizeRobustnessPayload,
  parseApiProblem,
  parseNoiseLevels,
  parseSourcePaths,
  type NormalizedRobustnessView,
} from "./robustnessUtils";

echarts.use([
  LineChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  TitleComponent,
  CanvasRenderer,
]);

export interface NoiseRobustnessPlotProps {
  runId?: string;
}

type PlotSeriesMode = "perturbed_value" | "rdf" | "raw_delta";

const SUPPORTED_OPERATORS: Array<{ id: SupportedPerturbationType; label: string }> = [
  { id: "typo_insertion", label: "Typo Insertion" },
  { id: "sentence_shuffle", label: "Sentence Shuffle" },
];

export const NoiseRobustnessPlot: React.FC<NoiseRobustnessPlotProps> = () => {
  const { activeReport, benchmarks, fetchBenchmarks } = useEvaluationStore();
  const evaluationId = activeReport?.evaluation_id || "";

  const { theme } = useThemeStore();
  const isDark = theme === "dark";

  const capabilitiesQuery = useCapabilitiesQuery();
  const manifestQuery = useContractsManifestQuery();
  const capabilityGates = deriveCapabilityGates(
    capabilitiesQuery.data,
    manifestQuery.data,
  );
  const workerUnavailable =
    Boolean(capabilitiesQuery.data) && !capabilityGates.evalWorkerAvailable;

  const chartRef = useRef<HTMLDivElement>(null);
  const chartInstanceRef = useRef<echarts.ECharts | null>(null);

  const [view, setView] = useState<NormalizedRobustnessView | null>(null);
  const [selectedMetric, setSelectedMetric] = useState<string>("");
  const [seriesMode, setSeriesMode] = useState<PlotSeriesMode>("perturbed_value");
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [notFound, setNotFound] = useState<boolean>(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  // StressTestRequest form state
  const [isSweeping, setIsSweeping] = useState<boolean>(false);
  const [sweepError, setSweepError] = useState<string | null>(null);
  const [showLauncher, setShowLauncher] = useState<boolean>(false);
  const [benchmarkId, setBenchmarkId] = useState<string>(
    activeReport?.dataset_ref || benchmarks[0]?.id || "stnb_cpm_pilot",
  );
  const [sourcePathsRaw, setSourcePathsRaw] = useState<string>("");
  const [selectedTypes, setSelectedTypes] = useState<SupportedPerturbationType[]>([
    "typo_insertion",
    "sentence_shuffle",
  ]);
  const [noiseLevelsRaw, setNoiseLevelsRaw] = useState<string>("0.0, 0.05, 0.1, 0.2");
  const [seed, setSeed] = useState<number>(42);

  useEffect(() => {
    if (benchmarks.length === 0) {
      fetchBenchmarks();
    }
  }, [benchmarks.length, fetchBenchmarks]);

  useEffect(() => {
    if (activeReport?.dataset_ref) {
      setBenchmarkId(activeReport.dataset_ref);
    } else if (benchmarks.length > 0 && !benchmarks.some((b) => b.id === benchmarkId)) {
      setBenchmarkId(benchmarks[0].id);
    }
  }, [activeReport?.dataset_ref, benchmarks, benchmarkId]);

  const fetchRobustness = async () => {
    if (!evaluationId) return;
    setIsLoading(true);
    setNotFound(false);
    setLoadError(null);
    try {
      const data = await api.getNoiseRobustness(evaluationId);
      const normalized = normalizeRobustnessPayload(data);
      if (!normalized) {
        setView(null);
        setLoadError("Received unrecognized robustness payload schema.");
        return;
      }
      setView(normalized);
      setSelectedMetric((prev) =>
        prev && normalized.available_metrics.includes(prev)
          ? prev
          : normalized.available_metrics[0] || "",
      );
    } catch (err) {
      const problem = parseApiProblem(err);
      setView(null);
      if (problem.isNotFound) {
        setNotFound(true);
      } else {
        setLoadError(problem.message);
      }
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    void fetchRobustness();
  }, [evaluationId]);

  const activeMetric = useMemo(() => {
    if (!view) return "";
    if (selectedMetric && view.available_metrics.includes(selectedMetric)) {
      return selectedMetric;
    }
    return view.available_metrics[0] || "";
  }, [view, selectedMetric]);

  const toggleOperator = (op: SupportedPerturbationType) => {
    setSelectedTypes((prev) => {
      if (prev.includes(op)) {
        return prev.length > 1 ? prev.filter((item) => item !== op) : prev;
      }
      return [...prev, op];
    });
  };

  const handleTriggerStressTest = async () => {
    const parsedPaths = parseSourcePaths(sourcePathsRaw);
    const parsedLevels = parseNoiseLevels(noiseLevelsRaw);
    if (!benchmarkId.trim()) {
      setSweepError("Select or enter a target benchmark_id.");
      return;
    }
    if (parsedPaths.length === 0) {
      setSweepError("Provide at least one server-local corpus path in source_paths.");
      return;
    }
    if (parsedLevels.length === 0 || Math.max(...parsedLevels) <= 0) {
      setSweepError("Provide at least one positive noise level in (0, 1].");
      return;
    }

    setSweepError(null);
    setIsSweeping(true);
    try {
      const payload: StressTestRequest = {
        benchmark_id: benchmarkId.trim(),
        source_paths: parsedPaths,
        perturbation_types: selectedTypes,
        noise_levels: parsedLevels,
        seed: Number.isFinite(seed) ? seed : 42,
      };
      const result = await api.stressTestEvaluation(payload);
      const normalized = normalizeRobustnessPayload(result);
      if (normalized) {
        setView(normalized);
        setNotFound(false);
        setLoadError(null);
        setShowLauncher(false);
        setSelectedMetric(normalized.available_metrics[0] || "");
      }
    } catch (err) {
      const problem = parseApiProblem(err);
      if (problem.isWorkerUnavailable) {
        setSweepError(
          `Worker extra required (501 worker-extra-required): ${problem.message}`,
        );
      } else {
        setSweepError(problem.message);
      }
    } finally {
      setIsSweeping(false);
    }
  };

  // Render ECharts Line/Area Chart
  useEffect(() => {
    if (!chartRef.current) return;

    if (!chartInstanceRef.current) {
      chartInstanceRef.current = echarts.init(chartRef.current);
    }

    const chart = chartInstanceRef.current;

    if (!view || view.sweeps.length === 0 || !activeMetric) {
      chart.clear();
      return;
    }

    const noiseLevels = Array.from(
      new Set(
        view.sweeps.flatMap((sw) =>
          (sw.points_by_metric[activeMetric] ?? []).map((pt) => pt.intensity),
        ),
      ),
    ).sort((a, b) => a - b);

    const xLabels = noiseLevels.map((lvl) => `${Math.round(lvl * 100)}%`);

    const palette: Array<{ stroke: string; fill: string }> = [
      { stroke: "#10B981", fill: "rgba(16, 185, 129, 0.15)" },
      { stroke: "#F59E0B", fill: "rgba(245, 158, 11, 0.15)" },
      { stroke: "#3B82F6", fill: "rgba(59, 130, 246, 0.15)" },
      { stroke: "#8B5CF6", fill: "rgba(139, 92, 246, 0.15)" },
    ];

    const series = view.sweeps.map((sw, idx) => {
      const pts = sw.points_by_metric[activeMetric] ?? [];
      const data = noiseLevels.map((lvl) => {
        const pt = pts.find((p) => p.intensity === lvl);
        if (!pt) return null;
        if (seriesMode === "rdf") return pt.rdf;
        if (seriesMode === "raw_delta") return pt.raw_delta;
        return pt.perturbed_value;
      });

      const colors = palette[idx % palette.length];
      const readableName = sw.perturbator_name
        .replace(/_/g, " ")
        .replace(/\b\w/g, (c) => c.toUpperCase());

      return {
        name: readableName,
        type: "line",
        smooth: false,
        data,
        symbol: "circle",
        symbolSize: 6,
        lineStyle: { width: 2.5, color: colors.stroke },
        itemStyle: { color: colors.stroke },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: colors.fill },
            { offset: 1, color: "rgba(0, 0, 0, 0)" },
          ]),
        },
      };
    });

    const yAxisName =
      seriesMode === "rdf"
        ? `RDF (${activeMetric})`
        : seriesMode === "raw_delta"
          ? `Δ (${activeMetric})`
          : activeMetric;

    const option: echarts.EChartsCoreOption = {
      backgroundColor: "transparent",
      tooltip: {
        trigger: "axis",
        backgroundColor: isDark ? "#18181b" : "#ffffff",
        borderColor: isDark ? "rgba(255, 255, 255, 0.1)" : "#e2e8f0",
        textStyle: {
          color: isDark ? "#f4f4f5" : "#09090b",
          fontFamily: "Inter, sans-serif",
          fontSize: 11,
        },
        valueFormatter: (val: unknown) =>
          typeof val === "number" ? val.toFixed(3) : val == null ? "guarded" : String(val),
      },
      legend: {
        top: 6,
        right: 12,
        textStyle: {
          color: isDark ? "#a1a1aa" : "#64748b",
          fontFamily: "Inter, sans-serif",
          fontSize: 11,
        },
        icon: "roundRect",
      },
      grid: { top: 40, left: 56, right: 24, bottom: 36 },
      xAxis: {
        type: "category",
        data: xLabels,
        name: "Perturbation Intensity",
        nameLocation: "middle",
        nameGap: 22,
        nameTextStyle: {
          color: isDark ? "#71717a" : "#94a3b8",
          fontSize: 10,
          fontFamily: "Inter, sans-serif",
        },
        axisLabel: {
          color: isDark ? "#a1a1aa" : "#64748b",
          fontFamily: "Inter, monospace",
          fontSize: 10,
        },
        axisLine: {
          lineStyle: {
            color: isDark ? "rgba(255, 255, 255, 0.1)" : "#e2e8f0",
          },
        },
      },
      yAxis: {
        type: "value",
        name: yAxisName,
        nameTextStyle: {
          color: isDark ? "#71717a" : "#94a3b8",
          fontSize: 10,
          fontFamily: "Inter, sans-serif",
        },
        axisLabel: {
          color: isDark ? "#a1a1aa" : "#64748b",
          fontFamily: "Inter, monospace",
          fontSize: 10,
        },
        splitLine: {
          lineStyle: {
            color: isDark ? "rgba(255, 255, 255, 0.06)" : "#f1f5f9",
          },
        },
      },
      series,
    };

    chart.setOption(option, true);

    const handleResize = () => chart.resize();
    window.addEventListener("resize", handleResize);
    return () => {
      window.removeEventListener("resize", handleResize);
    };
  }, [view, activeMetric, seriesMode, isDark]);

  useEffect(() => {
    return () => {
      if (chartInstanceRef.current) {
        chartInstanceRef.current.dispose();
        chartInstanceRef.current = null;
      }
    };
  }, []);

  const hasDistinctWarning = Boolean(
    view?.sweeps.some((sw) => sw.all_perturbed_fingerprints_distinct === false),
  );

  return (
    <div className="flex flex-col h-full bg-app-surface select-text overflow-hidden border-t border-app-border">
      {/* Header and Controls */}
      <div className="min-h-12 px-4 py-2 border-b border-app-border flex flex-wrap items-center justify-between gap-2 bg-app-surface/90 shrink-0">
        <div className="flex flex-wrap items-center gap-2">
          <Activity className="w-4 h-4 text-emerald-500" />
          <h3 className="text-xs font-semibold text-app-heading uppercase tracking-wider">
            Measured Pre-Stage-1 Noise Robustness
          </h3>
          {view?.kind === "legacy_demo" && (
            <span className="rounded px-2 py-0.5 text-[10px] font-mono bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/30">
              Historical Demo Fixture
            </span>
          )}
          {hasDistinctWarning && (
            <span
              className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-[10px] font-mono bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/30"
              title="all_perturbed_fingerprints_distinct is false: some perturbed inputs collided with clean or sibling intensities."
            >
              <AlertTriangle className="w-3 h-3" />
              <span>Fingerprint Collision</span>
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {view && view.available_metrics.length > 0 && (
            <>
              <select
                value={activeMetric}
                onChange={(e) => setSelectedMetric(e.target.value)}
                className="h-7 px-2 rounded bg-app-bg border border-app-border text-[11px] font-mono text-app-heading"
                aria-label="Select robustness metric"
              >
                {view.available_metrics.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>

              <div className="inline-flex rounded border border-app-border bg-app-bg p-0.5 text-[10px] font-mono">
                {(
                  [
                    ["perturbed_value", "Score"],
                    ["rdf", "RDF"],
                    ["raw_delta", "Δ"],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setSeriesMode(key)}
                    className={`px-2 py-0.5 rounded cursor-pointer ${
                      seriesMode === key
                        ? "bg-app-surface font-semibold text-app-heading"
                        : "text-app-muted hover:text-app-heading"
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </>
          )}

          <button
            type="button"
            onClick={() => setShowLauncher((v) => !v)}
            className="flex items-center gap-1.5 px-3 py-1 rounded text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white transition-colors cursor-pointer"
          >
            <Play className="w-3 h-3 fill-white" />
            <span>{showLauncher ? "Hide Sweep Launcher" : "New Measured Sweep"}</span>
          </button>
        </div>
      </div>

      {/* Collapsible Pre-Stage-1 Sweep Launcher */}
      {showLauncher && (
        <div className="px-4 py-3 border-b border-app-border bg-app-bg/70 space-y-3 shrink-0 text-xs">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <div className="space-y-1">
              <label className="text-[11px] font-medium text-app-heading block">
                Benchmark ID (<code>benchmark_id</code>)
              </label>
              {benchmarks.length > 0 ? (
                <select
                  value={benchmarkId}
                  onChange={(e) => setBenchmarkId(e.target.value)}
                  className="w-full h-7 px-2 rounded bg-app-surface border border-app-border text-[11px] font-mono text-app-heading"
                >
                  {benchmarks.map((bm) => (
                    <option key={bm.id} value={bm.id}>
                      {bm.name} ({bm.id})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  value={benchmarkId}
                  onChange={(e) => setBenchmarkId(e.target.value)}
                  className="w-full h-7 px-2 rounded bg-app-surface border border-app-border text-[11px] font-mono text-app-heading"
                  placeholder="stnb_cpm_pilot"
                />
              )}
            </div>

            <div className="space-y-1 md:col-span-2">
              <label className="text-[11px] font-medium text-app-heading block">
                Server-Local Corpus Paths (<code>source_paths</code>)
              </label>
              <input
                type="text"
                value={sourcePathsRaw}
                onChange={(e) => setSourcePathsRaw(e.target.value)}
                placeholder="/path/to/doc1.txt, /path/to/doc2.txt"
                className="w-full h-7 px-2 rounded bg-app-surface border border-app-border text-[11px] font-mono text-app-heading"
              />
            </div>

            <div className="space-y-1">
              <label className="text-[11px] font-medium text-app-heading block">
                Intensities &amp; Seed
              </label>
              <div className="flex items-center gap-1.5">
                <input
                  type="text"
                  value={noiseLevelsRaw}
                  onChange={(e) => setNoiseLevelsRaw(e.target.value)}
                  placeholder="0.0, 0.05, 0.1, 0.2"
                  className="flex-1 h-7 px-2 rounded bg-app-surface border border-app-border text-[11px] font-mono text-app-heading"
                />
                <input
                  type="number"
                  value={seed}
                  onChange={(e) => setSeed(Number(e.target.value))}
                  className="w-16 h-7 px-2 rounded bg-app-surface border border-app-border text-[11px] font-mono text-app-heading"
                  title="Deterministic RNG seed"
                />
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[11px] text-app-muted">Operators:</span>
              {SUPPORTED_OPERATORS.map((op) => {
                const active = selectedTypes.includes(op.id);
                return (
                  <button
                    key={op.id}
                    type="button"
                    onClick={() => toggleOperator(op.id)}
                    className={`px-2 py-0.5 rounded border text-[11px] font-mono cursor-pointer ${
                      active
                        ? "bg-blue-600/15 border-blue-500/60 text-app-heading"
                        : "bg-app-surface border-app-border text-app-muted"
                    }`}
                  >
                    {op.label}
                  </button>
                );
              })}
            </div>

            <div className="flex items-center gap-2">
              {workerUnavailable && (
                <span className="text-[11px] font-mono text-amber-600 dark:text-amber-400">
                  [worker] unavailable (501 worker-extra-required)
                </span>
              )}
              <button
                type="button"
                onClick={() => void handleTriggerStressTest()}
                disabled={isSweeping || workerUnavailable}
                className="flex items-center gap-1.5 px-3 py-1 rounded text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isSweeping ? (
                  <>
                    <RefreshCw className="w-3 h-3 animate-spin" />
                    <span>Running Sweep...</span>
                  </>
                ) : (
                  <>
                    <Play className="w-3 h-3 fill-white" />
                    <span>Run Pre-Stage-1 Sweep</span>
                  </>
                )}
              </button>
            </div>
          </div>

          {sweepError && (
            <div className="rounded border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-[11px] text-rose-600 dark:text-rose-400 font-mono">
              {sweepError}
            </div>
          )}
        </div>
      )}

      {/* Main Content */}
      {isLoading ? (
        <div className="flex-1 flex items-center justify-center text-xs text-app-muted">
          Loading measured robustness artifact...
        </div>
      ) : notFound ? (
        <div className="flex-1 flex flex-col items-center justify-center p-6 text-center space-y-3">
          <ShieldCheck className="w-7 h-7 text-app-muted" />
          <div className="space-y-1 max-w-md">
            <h4 className="text-xs font-semibold text-app-heading">
              No measured robustness study
            </h4>
            <p className="text-[11px] text-app-muted">
              No persisted <code>RobustnessArtifact</code> exists for evaluation{" "}
              <code className="font-mono">{evaluationId || "—"}</code>. Launch a pre-Stage-1
              sweep with server-local corpus paths to measure real degradation curves.
            </p>
          </div>
          {!showLauncher && (
            <button
              type="button"
              onClick={() => setShowLauncher(true)}
              className="px-3 py-1.5 rounded text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white cursor-pointer"
            >
              Configure Pre-Stage-1 Sweep
            </button>
          )}
        </div>
      ) : loadError ? (
        <div className="flex-1 flex flex-col items-center justify-center p-6 text-center space-y-2">
          <ShieldAlert className="w-6 h-6 text-rose-500" />
          <p className="text-xs font-semibold text-app-heading">
            Failed to load robustness artifact
          </p>
          <p className="text-[11px] font-mono text-rose-600 dark:text-rose-400 max-w-lg">
            {loadError}
          </p>
        </div>
      ) : (
        <div className="flex-1 flex overflow-hidden">
          {/* Left ECharts Chart */}
          <div className="flex-1 h-full p-2 relative">
            <div ref={chartRef} className="w-full h-full" />
          </div>

          {/* Right Sweep Matrix */}
          <div className="w-96 border-l border-app-border bg-app-surface/50 flex flex-col h-full overflow-hidden text-xs">
            <div className="h-8 px-3 border-b border-app-border flex items-center justify-between bg-app-surface text-[10px] uppercase font-semibold text-app-muted tracking-wider shrink-0">
              <span>Sweep Matrix ({activeMetric || "—"})</span>
              <span>AUPC / Guardrails</span>
            </div>

            <div className="flex-1 overflow-y-auto p-2 space-y-2.5">
              {view?.sweeps.map((sw) => {
                const pts = sw.points_by_metric[activeMetric] ?? [];
                const aupc = sw.aupc_by_metric[activeMetric];
                return (
                  <div
                    key={sw.perturbator_name}
                    className="p-2.5 rounded bg-app-bg border border-app-border space-y-2"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1">
                      <span className="font-semibold text-app-heading text-[11px] capitalize">
                        {sw.perturbator_name.replace(/_/g, " ")}
                      </span>
                      <div className="flex flex-wrap items-center gap-1 text-[10px] font-mono">
                        {aupc !== undefined && (
                          <span className="px-1.5 py-0.5 rounded bg-app-surface border border-app-border text-app-heading">
                            AUPC: {aupc.toFixed(3)}
                          </span>
                        )}
                        {sw.truth_preserving !== null && (
                          <span
                            className={`px-1.5 py-0.5 rounded border ${
                              sw.truth_preserving
                                ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-600 dark:text-emerald-400"
                                : "bg-amber-500/10 border-amber-500/30 text-amber-600 dark:text-amber-400"
                            }`}
                          >
                            {sw.truth_preserving ? "truth-preserving" : "non-preserving"}
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 text-[10px] font-mono text-app-muted">
                      {sw.seed !== null && <span>seed={sw.seed}</span>}
                      {sw.clean_run_id && (
                        <span className="truncate max-w-44" title={sw.clean_run_id}>
                          clean={sw.clean_run_id}
                        </span>
                      )}
                      {sw.all_perturbed_fingerprints_distinct === false && (
                        <span className="text-rose-500">distinct_fp=false</span>
                      )}
                    </div>

                    <div className="space-y-1 text-[10px] font-mono tabular-nums">
                      {pts.map((pt, idx) => (
                        <div
                          key={`${pt.intensity}-${idx}`}
                          className="flex flex-col gap-0.5 p-1.5 rounded bg-app-surface border border-app-border/40"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-app-muted">
                              {Math.round(pt.intensity * 100)}%
                            </span>
                            <span className="font-semibold text-app-text">
                              {pt.perturbed_value.toFixed(3)}
                            </span>
                            <span className="text-app-muted">
                              Δ {pt.raw_delta >= 0 ? "+" : ""}
                              {pt.raw_delta.toFixed(3)}
                            </span>
                            <span className="text-app-muted">
                              {pt.rdf !== null ? `RDF ${pt.rdf.toFixed(3)}` : "RDF —"}
                            </span>
                          </div>
                          {(pt.guard_reason || pt.run_id || pt.poset_dag_valid !== null) && (
                            <div className="flex flex-wrap items-center justify-between gap-1 text-[9px] text-app-muted">
                              {pt.run_id && (
                                <span className="truncate max-w-36" title={pt.run_id}>
                                  run={pt.run_id}
                                </span>
                              )}
                              {pt.guard_reason && (
                                <span
                                  className="px-1 rounded bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/30"
                                  title={pt.guard_reason}
                                >
                                  guarded: {pt.guard_reason}
                                </span>
                              )}
                              {pt.poset_dag_valid !== null && (
                                <span
                                  className={
                                    pt.poset_dag_valid ? "text-emerald-500" : "text-rose-500"
                                  }
                                >
                                  {pt.poset_dag_valid ? "[DAG OK]" : "[CYCLE]"}
                                </span>
                              )}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
