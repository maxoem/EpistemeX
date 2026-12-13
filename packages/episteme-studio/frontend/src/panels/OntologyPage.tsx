import React, { useEffect, useState } from "react";
import { useEngineSchema, useEngineSettingsStore } from "../store/engineSettingsStore";
import { EngineSettingsPage } from "./engine/EngineSettingsPage";
import { OntologySchemaGraph } from "../graph/OntologySchemaGraph";

/**
 * TBox Ontology & Polarity Matrix route (`/ontology`).
 * Shares the Sigma.js v3 WebGL engine in TBox mode alongside the schema editor.
 */
export const OntologyPage: React.FC = () => {
  const { setActiveCategory } = useEngineSettingsStore();
  const { schema } = useEngineSchema();
  const [viewMode, setViewMode] = useState<"split" | "graph" | "table">("split");
  const [selectedClassId, setSelectedClassId] = useState<string | null>(null);

  useEffect(() => {
    setActiveCategory("ontology");
  }, [setActiveCategory]);

  return (
    <div className="flex flex-col h-full w-full overflow-hidden bg-app-bg">
      <div className="flex items-center justify-between px-4 py-2 border-b border-app-border bg-app-rail shrink-0">
        <div className="flex items-center gap-2">
          <span className="text-small font-semibold text-app-heading">
            TBox Ontology & Polarity Matrix
          </span>
          {selectedClassId && (
            <span className="text-fine font-mono px-1.5 py-0.5 rounded bg-app-subtle border border-app-border text-app-heading">
              {selectedClassId}
            </span>
          )}
        </div>
        <div className="inline-flex items-center p-0.5 rounded bg-app-bg border border-app-border gap-0.5">
          {(["split", "graph", "table"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              onClick={() => setViewMode(mode)}
              className={`px-2 py-0.5 rounded text-fine font-medium cursor-pointer ${
                viewMode === mode
                  ? "bg-app-subtle text-app-heading border border-app-border"
                  : "text-app-muted hover:text-app-heading"
              }`}
            >
              {mode === "split" ? "Split" : mode === "graph" ? "TBox Graph" : "Matrix"}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 flex min-h-0 overflow-hidden">
        {viewMode !== "table" && (
          <div className={viewMode === "graph" ? "flex-1 p-3 min-w-0" : "w-1/2 p-3 min-w-0 border-r border-app-border"}>
            <OntologySchemaGraph
              schema={schema}
              selectedClassId={selectedClassId}
              onSelectClass={setSelectedClassId}
            />
          </div>
        )}
        {viewMode !== "graph" && (
          <div className={viewMode === "table" ? "flex-1 min-w-0 overflow-auto" : "w-1/2 min-w-0 overflow-auto"}>
            <EngineSettingsPage />
          </div>
        )}
      </div>
    </div>
  );
};
