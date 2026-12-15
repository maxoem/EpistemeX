import React, {useEffect, useMemo, useState} from "react";
import {AlertCircle, Copy, Download, RefreshCw, Search, Table as TableIcon,} from "lucide-react";
import {api} from "../../../api/client";
import type {BenchmarkDescriptor, BenchmarkPreviewRecord, BenchmarkPreviewResponse,} from "../../../api/types";

interface BenchmarkDataViewerProps {
  benchmark: BenchmarkDescriptor;
}

export const BenchmarkDataViewer: React.FC<BenchmarkDataViewerProps> = ({
  benchmark,
}) => {
  const [previewData, setPreviewData] = useState<BenchmarkPreviewResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [filterText, setFilterText] = useState<string>("");
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [selectedRecord, setSelectedRecord] = useState<BenchmarkPreviewRecord | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const loadPreview = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await api.getBenchmarkPreview(benchmark.id, 100);
      setPreviewData(data);
    } catch (err: any) {
      setError(err?.message || "Failed to load benchmark preview data.");
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    loadPreview();
  }, [benchmark.id]);

  const filteredRecords = useMemo(() => {
    if (!previewData) return [];
    return previewData.records.filter((rec) => {
      if (typeFilter !== "all" && rec.type.toLowerCase() !== typeFilter.toLowerCase()) {
        return false;
      }
      if (!filterText.trim()) return true;
      const q = filterText.toLowerCase();
      return (
        rec.record_id.toLowerCase().includes(q) ||
        rec.class_or_category.toLowerCase().includes(q) ||
        rec.label_or_text.toLowerCase().includes(q) ||
        (rec.source_doc && rec.source_doc.toLowerCase().includes(q))
      );
    });
  }, [previewData, filterText, typeFilter]);

  const handleCopyId = (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    navigator.clipboard.writeText(id);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 1500);
  };

  const handleExportJson = () => {
    if (!previewData) return;
    const blob = new Blob([JSON.stringify(previewData.records, null, 2)], {
      type: "application/json;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${benchmark.id}_preview_records.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  const uniqueTypes = useMemo(() => {
    if (!previewData) return [];
    return Array.from(new Set(previewData.records.map((r) => r.type)));
  }, [previewData]);

  return (
    <div className="flex-1 flex flex-col h-full w-full bg-app-bg text-app-text font-sans overflow-hidden">
      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* Data Viewer Header Strip (Hugging Face Style)                      */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      <div className="h-10 px-4 border-b border-app-border bg-app-surface/60 shrink-0 flex items-center justify-between gap-3 text-xs select-none">
        <div className="flex items-center gap-2">
          <TableIcon className="w-3.5 h-3.5 text-app-muted" />
          <span className="font-display font-medium text-sm text-app-heading">Dataset Records Viewer</span>
          {previewData && (
            <span className="px-2 py-0.5 rounded text-[11px] font-sans tabular-nums bg-app-subtle border border-app-border text-app-muted">
              Showing {filteredRecords.length} of {previewData.total_records} records ({previewData.format.toUpperCase()})
            </span>
          )}
        </div>

        {/* Search, Type Filter & Actions */}
        <div className="flex items-center gap-2">
          {/* Quick Filter */}
          <div className="relative">
            <Search className="w-3 h-3 absolute left-2 top-1/2 -translate-y-1/2 text-app-muted" />
            <input
              type="text"
              placeholder="Search records in dataset..."
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              className="pl-7 pr-2 py-0.8 text-xs rounded bg-app-bg border border-app-border text-app-text placeholder:text-app-muted/60 focus:outline-hidden focus:border-blue-500 w-48"
            />
          </div>

          {/* Type Filter */}
          {uniqueTypes.length > 1 && (
            <select
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              className="px-2 py-0.8 text-xs rounded bg-app-bg border border-app-border text-app-text cursor-pointer focus:outline-hidden"
            >
              <option value="all">All Types</option>
              {uniqueTypes.map((t) => (
                <option key={t} value={t}>
                  {t.toUpperCase()}
                </option>
              ))}
            </select>
          )}

          <button
            onClick={loadPreview}
            disabled={isLoading}
            className="p-1 rounded hover:bg-app-subtle text-app-muted hover:text-app-text transition-colors cursor-pointer"
            title="Reload dataset preview"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? "animate-spin" : ""}`} />
          </button>

          <button
            onClick={handleExportJson}
            disabled={!previewData || previewData.records.length === 0}
            className="flex items-center gap-1 px-2 py-0.8 rounded text-[11px] font-medium bg-app-surface text-app-text border border-app-border hover:bg-app-subtle transition-colors cursor-pointer"
          >
            <Download className="w-3 h-3 text-app-muted" />
            <span>Export JSON</span>
          </button>
        </div>
      </div>

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* GraphQABenchmarkReference Metadata Strip (Tier 2)                   */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      {benchmark.graph_qa_details && (
        <div className="px-4 py-1.5 border-b border-app-border bg-app-surface/40 shrink-0 flex flex-wrap items-center gap-2 text-[11px]">
          <span className="px-2 py-0.5 rounded font-medium bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/30">
            Regime: {benchmark.graph_qa_details.corpus_regime}
          </span>
          <span className="px-2 py-0.5 rounded font-medium bg-app-subtle text-app-heading border border-app-border">
            Upper Bound: {benchmark.graph_qa_details.upper_bound_kind ?? "unspecified"}
          </span>
          {benchmark.graph_qa_details.has_canonical_closed_book_mask ? (
            <span className="px-2 py-0.5 rounded font-mono bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30">
              ClosedBook Mask ({benchmark.graph_qa_details.canonical_closed_book_mask_size})
              {benchmark.graph_qa_details.canonical_mask_reader_fingerprint
                ? ` · ${benchmark.graph_qa_details.canonical_mask_reader_fingerprint}`
                : ""}
            </span>
          ) : (
            <span className="px-2 py-0.5 rounded font-mono bg-app-subtle text-app-muted border border-app-border">
              No ClosedBook Mask
            </span>
          )}
        </div>
      )}

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* Main Table Content / Loading / Error                                */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      <div className="flex-1 overflow-auto">
        {isLoading ? (
          <div className="flex flex-col items-center justify-center h-48 space-y-2 text-app-muted">
            <RefreshCw className="w-6 h-6 animate-spin text-blue-500" />
            <p className="text-xs">Parsing benchmark records for tabular inspection...</p>
          </div>
        ) : error ? (
          <div className="p-6 text-center text-rose-500 space-y-2">
            <AlertCircle className="w-6 h-6 mx-auto" />
            <p className="text-xs font-semibold">{error}</p>
            <button
              onClick={loadPreview}
              className="px-3 py-1 rounded text-xs bg-rose-500/10 border border-rose-500/30 hover:bg-rose-500/20 text-rose-600 dark:text-rose-400 transition-colors"
            >
              Retry
            </button>
          </div>
        ) : filteredRecords.length === 0 ? (
          <div className="p-8 text-center text-app-muted">
            <p className="text-xs">No records found matching current criteria.</p>
          </div>
        ) : (
          <table className="w-full text-left border-collapse select-none">
            <thead className="sticky top-0 z-10 bg-app-surface border-b border-app-border text-[11px] font-semibold uppercase tracking-[0.05em] text-app-muted">
              <tr className="h-8">
                <th className="px-4 py-0 w-48">Identifier</th>
                <th className="px-3 py-0 w-24">Type</th>
                <th className="px-3 py-0 w-36">Class / Predicate</th>
                <th className="px-3 py-0">Content / Label</th>
                <th className="px-3 py-0 w-52">Provenance Document</th>
                <th className="px-3 py-0 w-24 text-right">Anchor</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-app-border/60 text-xs">
              {filteredRecords.map((rec, idx) => (
                <tr
                  key={`${rec.record_id}-${idx}`}
                  onClick={() => setSelectedRecord(rec)}
                  className={`h-9 hover:bg-app-subtle/50 transition-colors cursor-pointer ${
                    selectedRecord?.record_id === rec.record_id ? "bg-app-subtle" : ""
                  }`}
                >
                  {/* ID */}
                  <td className="px-4 py-1">
                    <div className="flex items-center gap-1.5 font-mono text-[11px] text-app-text">
                      <span className="truncate max-w-[170px]" title={rec.record_id}>
                        {rec.record_id}
                      </span>
                      <button
                        onClick={(e) => handleCopyId(e, rec.record_id)}
                        className="opacity-0 group-hover:opacity-100 hover:text-blue-500 transition-opacity"
                        title="Copy ID"
                      >
                        <Copy className="w-2.5 h-2.5" />
                      </button>
                      {copiedId === rec.record_id && (
                        <span className="text-[10px] text-emerald-500">✓</span>
                      )}
                    </div>
                  </td>

                  {/* Type */}
                  <td className="px-3 py-1 font-sans">
                    <span className="px-1.5 py-0.2 rounded text-[10px] font-sans uppercase font-medium bg-app-subtle border border-app-border text-app-muted">
                      {rec.type}
                    </span>
                  </td>

                  {/* Class / Predicate */}
                  <td className="px-3 py-1 font-mono text-[11px] font-medium text-app-heading">
                    <span className="truncate block max-w-[140px]" title={rec.class_or_category}>
                      {rec.class_or_category}
                    </span>
                  </td>

                  {/* Label / Content */}
                  <td className="px-3 py-1">
                    <p className="text-xs text-app-text line-clamp-1" title={rec.label_or_text}>
                      {rec.label_or_text}
                    </p>
                  </td>

                  {/* Document */}
                  <td className="px-3 py-1 text-app-muted font-mono text-[11px]">
                    <span className="truncate block max-w-[190px]" title={rec.source_doc || "None"}>
                      {rec.source_doc || "—"}
                    </span>
                  </td>

                  {/* Anchor / Page / Dataset-Specific Summary */}
                  <td className="px-3 py-1 text-right text-app-muted font-mono text-[11px] tabular-nums">
                    {rec.page !== null && rec.page !== undefined ? (
                      <span>p. {rec.page}</span>
                    ) : rec.bbox ? (
                      <span>bbox</span>
                    ) : Array.isArray(rec.extra?.spans) ? (
                      <span>
                        {(rec.extra.spans as [number, number][])
                          .map(([s, e]) => `${s}:${e}`)
                          .join(";")}
                      </span>
                    ) : Array.isArray(rec.extra?.edu_ids) ? (
                      <span>{(rec.extra.edu_ids as string[]).length} EDUs</span>
                    ) : Array.isArray(rec.extra?.triples) ? (
                      <span>{(rec.extra.triples as unknown[]).length} triples</span>
                    ) : Array.isArray(rec.extra?.vertexSet) ? (
                      <span>{(rec.extra.vertexSet as unknown[]).length} clusters</span>
                    ) : rec.extra?.reasoning_hop_count ? (
                      <span>{rec.extra.reasoning_hop_count}-hop</span>
                    ) : (
                      <span>—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* ─────────────────────────────────────────────────────────────────── */}
      {/* Bottom Drawer: Selected Record Inspector                           */}
      {/* ─────────────────────────────────────────────────────────────────── */}
      {selectedRecord && (
        <div className="h-52 border-t border-app-border bg-app-surface p-3 flex flex-col justify-between shrink-0 select-text font-mono text-xs">
          <div className="flex items-center justify-between pb-1.5 border-b border-app-border/60">
            <div className="flex items-center gap-2">
              <span className="text-[11px] uppercase font-semibold text-app-muted">Record Detail:</span>
              <span className="font-bold text-app-heading">{selectedRecord.record_id}</span>
              <span className="px-1.5 py-0.2 rounded text-[10px] bg-app-subtle border border-app-border text-app-muted">
                {selectedRecord.type} · {selectedRecord.class_or_category}
              </span>
            </div>
            <button
              onClick={() => setSelectedRecord(null)}
              className="text-app-muted hover:text-app-text text-xs cursor-pointer font-sans"
            >
              ✕ Close
            </button>
          </div>

          <div className="grid grid-cols-2 gap-4 py-2 overflow-y-auto text-[11px] flex-1">
            <div className="space-y-2">
              <div>
                <span className="text-app-muted">Label / Representation:</span>
                <p className="text-app-text font-sans font-medium mt-0.5">{selectedRecord.label_or_text}</p>
              </div>
              <div>
                <span className="text-app-muted">Provenance & Grounding:</span>
                <p className="text-app-text mt-0.5">
                  {selectedRecord.source_doc || "None"}{" "}
                  {selectedRecord.page ? `· Page ${selectedRecord.page}` : ""}
                </p>
                {selectedRecord.bbox && (
                  <p className="text-[10px] text-app-muted">
                    BBox: [{selectedRecord.bbox.join(", ")}]
                  </p>
                )}
              </div>
            </div>

            <div className="space-y-1.5 overflow-y-auto">
              <RecordExtraDetail benchmark={benchmark} record={selectedRecord} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

const RecordExtraDetail: React.FC<{
  benchmark: BenchmarkDescriptor;
  record: BenchmarkPreviewRecord;
}> = ({ benchmark, record }) => {
  const extra = record.extra ?? {};
  const datasetType = benchmark.dataset_type;

  // Arg-Microtexts: EDU/ADU & und/add relations
  if (datasetType === "arg_microtexts") {
    return (
      <div className="space-y-1">
        {Array.isArray(extra.edu_ids) && (
          <div>
            <span className="text-app-muted">EDU Segments: </span>
            <span className="text-app-heading">{(extra.edu_ids as string[]).join(", ")}</span>
          </div>
        )}
        {extra.source && extra.target && (
          <div>
            <span className="text-app-muted">Argument Edge ({record.class_or_category}): </span>
            <span className="text-app-heading">
              {String(extra.source)} → {String(extra.target)}
            </span>
          </div>
        )}
      </div>
    );
  }

  // AbstRCT: discontinuous BRAT spans & relation source_label
  if (datasetType === "abstrct") {
    return (
      <div className="space-y-1">
        {Array.isArray(extra.spans) && (
          <div>
            <span className="text-app-muted">BRAT Spans: </span>
            <span className="text-app-heading">
              {(extra.spans as [number, number][])
                .map(([s, e]) => `[${s}, ${e})`)
                .join(" ; ")}
            </span>
          </div>
        )}
        {extra.source && extra.target && (
          <div>
            <span className="text-app-muted">
              Relation ({String(extra.source_label || record.class_or_category)}):{" "}
            </span>
            <span className="text-app-heading">
              {String(extra.source)} → {String(extra.target)}
            </span>
          </div>
        )}
      </div>
    );
  }

  // SciFact: verdict + rationale sentences
  if (datasetType === "scifact") {
    const evidence = (extra.evidence ?? {}) as Record<
      string,
      Array<{ label: string; sentences: number[]; sentence_text?: string[] }>
    >;
    return (
      <div className="space-y-1.5">
        {Array.isArray(extra.cited_doc_ids) && (
          <div>
            <span className="text-app-muted">Cited Docs: </span>
            <span className="text-app-heading">
              {(extra.cited_doc_ids as number[]).join(", ") || "None"}
            </span>
          </div>
        )}
        {Object.entries(evidence).map(([docId, groups]) => (
          <div key={docId} className="space-y-0.5 border-l-2 border-app-border pl-2">
            <span className="text-app-muted">Doc {docId}:</span>
            {groups.map((g, idx) => (
              <div key={idx} className="font-sans text-[11px] text-app-text">
                <span className="font-mono text-[10px] font-semibold mr-1">{g.label}</span>
                <span className="text-app-muted mr-1">[{g.sentences.join(", ")}]</span>
                {g.sentence_text && g.sentence_text.length > 0 && (
                  <span>{g.sentence_text.join(" ")}</span>
                )}
              </div>
            ))}
          </div>
        ))}
      </div>
    );
  }

  // Re-DocRED: clusters + relation names
  if (datasetType === "redocred") {
    const clusters = (extra.vertexSet ?? []) as Array<Array<{ name: string; type: string }>>;
    const labels = (extra.labels ?? []) as Array<{ h: number; t: number; r: string; evidence?: number[] }>;
    const relNames = (extra.relation_names ?? {}) as Record<string, string>;
    return (
      <div className="space-y-1">
        {extra.title && (
          <div>
            <span className="text-app-muted">Title: </span>
            <span className="font-sans text-app-heading">{String(extra.title)}</span>
          </div>
        )}
        <div>
          <span className="text-app-muted">Coref Clusters ({clusters.length}): </span>
          <span className="font-sans text-app-text">
            {clusters
              .slice(0, 5)
              .map((c) => `${c[0]?.name ?? "?"} (${c[0]?.type ?? "?"})`)
              .join(", ")}
            {clusters.length > 5 ? " …" : ""}
          </span>
        </div>
        <div>
          <span className="text-app-muted">Relations ({labels.length}): </span>
          <span className="font-sans text-app-text">
            {labels
              .slice(0, 4)
              .map((l) => `${clusters[l.h]?.[0]?.name ?? l.h} —[${relNames[l.r] ?? l.r}]→ ${clusters[l.t]?.[0]?.name ?? l.t}`)
              .join("; ")}
          </span>
        </div>
      </div>
    );
  }

  // Text2KGBench: ontology triples
  if (datasetType === "text2kgbench" && Array.isArray(extra.triples)) {
    return (
      <div className="space-y-1">
        <span className="text-app-muted">Ontology Triples:</span>
        {(extra.triples as [string, string, string][]).map(([s, p, o], idx) => (
          <div key={idx} className="text-app-heading">
            ({s}, <span className="text-blue-500">{p}</span>, {o})
          </div>
        ))}
      </div>
    );
  }

  // Tier 2 Graph-QA
  if (benchmark.task_type === "graph_qa" || benchmark.graph_qa_details) {
    return (
      <div className="space-y-1">
        {extra.gold_answer !== undefined && (
          <div>
            <span className="text-app-muted">Gold Answer: </span>
            <span className="font-sans text-app-heading font-medium">{String(extra.gold_answer)}</span>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          {extra.reasoning_hop_count !== undefined && (
            <span className="text-app-muted">Hops: {String(extra.reasoning_hop_count)}</span>
          )}
          {extra.expected_conclusion_polarity && (
            <span className="text-app-muted">
              Polarity: {String(extra.expected_conclusion_polarity)}
            </span>
          )}
        </div>
        {Array.isArray(extra.supporting_facts) && extra.supporting_facts.length > 0 && (
          <div>
            <span className="text-app-muted">Supporting Facts: </span>
            <span className="font-sans text-app-text">
              {(extra.supporting_facts as string[]).join("; ")}
            </span>
          </div>
        )}
      </div>
    );
  }

  // Fallback for STNB / Retrieval / SciERC
  const keys = Object.keys(extra);
  if (keys.length === 0) {
    return <span className="text-app-muted">No additional record metadata.</span>;
  }
  return (
    <pre className="text-[10px] text-app-text whitespace-pre-wrap break-words">
      {JSON.stringify(extra, null, 2)}
    </pre>
  );
};
