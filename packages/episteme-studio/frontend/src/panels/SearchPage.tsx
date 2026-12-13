import React, { useEffect, useState } from "react";
import { FileText, Layers, Network, Search as SearchIcon } from "lucide-react";
import { Button } from "@/ui/Button";
import { useSearchQuery } from "../api/queries";
import type { SearchHit } from "../api/types";
import { formatLayerBadge, splitSnippetHighlights } from "../shell/omnibarSearch";

export interface SearchPageProps {
  q?: string;
  runId?: string;
  layers?: string;
  onUpdateSearch: (next: { q?: string; runId?: string; layers?: string }) => void;
  onOpenHit: (hit: SearchHit) => void;
}

const LAYER_OPTIONS = [
  { key: "0,1,2,3", label: "All Layers (L0–L3)" },
  { key: "1", label: "L1 Chunks" },
  { key: "2", label: "L2 Entities" },
  { key: "3", label: "L3 Arguments" },
  { key: "0", label: "L0 Runs" },
];

/**
 * Corpus-wide BM25 & neuro-symbolic search workspace (`/search`).
 */
export const SearchPage: React.FC<SearchPageProps> = ({
  q = "",
  runId,
  layers = "0,1,2,3",
  onUpdateSearch,
  onOpenHit,
}) => {
  const [inputValue, setInputValue] = useState(q);

  useEffect(() => {
    setInputValue(q);
  }, [q]);

  const searchQuery = useSearchQuery({
    q,
    runId: runId ?? null,
    layers,
    limit: 100,
  });

  const hits = searchQuery.data?.hits ?? [];

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onUpdateSearch({ q: inputValue.trim() || undefined, runId, layers });
  };

  return (
    <div className="flex flex-col h-full w-full overflow-hidden bg-app-bg">
      <header className="px-6 py-4 border-b border-app-border bg-app-surface shrink-0 space-y-3">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h1 className="text-heading font-semibold text-app-heading">
              Corpus Search
            </h1>
            <p className="text-small text-app-muted">
              Full-text FTS5 &amp; neuro-symbolic lookup across runs, L1 chunks, L2 entities, and L3 arguments.
            </p>
          </div>
          {searchQuery.data && (
            <span className="text-fine font-mono text-app-muted u-num">
              {searchQuery.data.total ?? hits.length} results
            </span>
          )}
        </div>

        <form onSubmit={handleSubmit} className="flex flex-wrap items-center gap-2">
          <div className="relative flex-1 min-w-[240px]">
            <SearchIcon className="w-4 h-4 text-app-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={inputValue}
              onChange={(e) => setInputValue(e.target.value)}
              placeholder="Search entities, claims, L1 chunks, or run IDs..."
              className="app-control w-full pl-9 pr-3 py-1.5 rounded-cell border border-app-border bg-app-bg text-small text-app-heading placeholder:text-app-muted focus:outline-none focus:border-app-heading"
            />
          </div>

          <div className="flex items-center gap-1">
            {LAYER_OPTIONS.map((opt) => {
              const active = layers === opt.key;
              return (
                <Button
                  key={opt.key}
                  type="button"
                  variant={active ? "primary" : "secondary"}
                  className="px-2.5 py-1 text-fine"
                  onClick={() => onUpdateSearch({ q, runId, layers: opt.key })}
                >
                  {opt.label}
                </Button>
              );
            })}
          </div>

          <Button type="submit" variant="primary" className="px-3 py-1.5 text-small">
            Search
          </Button>
        </form>
      </header>

      <div className="flex-1 overflow-y-auto p-6 space-y-2">
        {!q.trim() && (
          <div className="py-12 text-center text-small text-app-muted">
            Enter a query above (or use <kbd className="font-mono px-1.5 py-0.5 rounded-cell border border-app-border bg-app-surface">Cmd+K</kbd>) to search across the indexed corpus.
          </div>
        )}

        {q.trim() && searchQuery.isLoading && (
          <div className="py-12 text-center text-small text-app-muted">
            Searching corpus index…
          </div>
        )}

        {q.trim() && !searchQuery.isLoading && hits.length === 0 && (
          <div className="py-12 text-center text-small text-app-muted">
            No indexed matches found for &ldquo;{q}&rdquo;.
          </div>
        )}

        {hits.map((hit) => {
          const segments = splitSnippetHighlights(hit.snippet || "");
          const badge = formatLayerBadge(hit.layer);
          return (
            <button
              key={`${hit.run_id}-${hit.layer}-${hit.id}`}
              type="button"
              onClick={() => onOpenHit(hit)}
              className="app-control w-full text-left rounded-cell border border-app-border bg-app-surface hover:bg-app-subtle p-3 transition-colors space-y-1.5"
            >
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2 min-w-0">
                  {hit.layer === 1 ? (
                    <FileText className="w-3.5 h-3.5 shrink-0 text-app-muted" />
                  ) : hit.layer === 0 ? (
                    <Layers className="w-3.5 h-3.5 shrink-0 text-app-muted" />
                  ) : (
                    <Network className="w-3.5 h-3.5 shrink-0 text-app-muted" />
                  )}
                  <span className="font-medium text-small text-app-heading truncate">
                    {hit.title || hit.id}
                  </span>
                  <span className="px-1.5 py-0.5 rounded-cell border border-app-border bg-app-bg font-mono text-fine text-app-muted shrink-0">
                    {badge.label}
                  </span>
                </div>
                <span className="font-mono text-fine text-app-muted shrink-0 u-num">
                  {hit.run_id}
                </span>
              </div>

              {segments.length > 0 && (
                <p className="text-small text-app-text line-clamp-2">
                  {segments.map((seg, idx) =>
                    seg.highlighted ? (
                      <mark key={idx} className="u-mark">
                        {seg.text}
                      </mark>
                    ) : (
                      <span key={idx}>{seg.text}</span>
                    ),
                  )}
                </p>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
};
