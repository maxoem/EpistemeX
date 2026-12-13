import React, { useEffect, useState } from "react";
import { useEngineSchema, useEngineSettingsStore } from "../store/engineSettingsStore";
import { EngineSettingsPage } from "./engine/EngineSettingsPage";
import { OntologySchemaGraph } from "../graph/OntologySchemaGraph";
import type { OntologySectionParam, OntologyViewParam } from "../router/searchParams";

export interface OntologyPageProps {
  view?: OntologyViewParam;
  section?: OntologySectionParam;
  onChangeSearch?: (next: {
    view?: OntologyViewParam;
    section?: OntologySectionParam;
  }) => void;
}

/**
 * TBox Ontology & Unmapped Predicates route (`/ontology?view=diagram|table&section=classes|relations|unmapped`).
 * Shares the Sigma.js v3 WebGL engine in TBox mode alongside the schema editor.
 */
export const OntologyPage: React.FC<OntologyPageProps> = ({
  view = "diagram",
  section = "classes",
  onChangeSearch,
}) => {
  const { setActiveCategory, setOntologySubTab, setUnmappedSubTab } =
    useEngineSettingsStore();
  const { schema } = useEngineSchema();
  const [selectedClassId, setSelectedClassId] = useState<string | null>(null);

  useEffect(() => {
    if (section === "unmapped") {
      setActiveCategory("unmapped");
      setUnmappedSubTab("discovered");
    } else if (section === "relations") {
      setActiveCategory("ontology");
      setOntologySubTab("relations");
    } else {
      setActiveCategory("ontology");
      setOntologySubTab("nodes");
    }
  }, [section, setActiveCategory, setOntologySubTab, setUnmappedSubTab]);

  return (
    <div className="flex flex-col h-full w-full overflow-hidden bg-app-bg">
      <div className="flex items-center justify-between px-4 py-2 border-b border-app-border bg-app-rail shrink-0 gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <span className="text-small font-semibold text-app-heading">
            TBox Ontology &amp; Polarity Matrix
          </span>
          {selectedClassId && (
            <span className="text-fine font-mono px-1.5 py-0.5 rounded bg-app-subtle border border-app-border text-app-heading">
              {selectedClassId}
            </span>
          )}
          <div className="inline-flex items-center p-0.5 rounded bg-app-bg border border-app-border gap-0.5">
            {(
              [
                { id: "classes", label: "Classes" },
                { id: "relations", label: "Relations" },
                { id: "unmapped", label: "Unmapped" },
              ] as const
            ).map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => onChangeSearch?.({ view, section: item.id })}
                className={`px-2 py-0.5 rounded text-fine font-medium cursor-pointer ${
                  section === item.id
                    ? "bg-app-subtle text-app-heading border border-app-border"
                    : "text-app-muted hover:text-app-heading"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>

        <div className="inline-flex items-center p-0.5 rounded bg-app-bg border border-app-border gap-0.5">
          {(
            [
              { id: "diagram", label: "Diagram" },
              { id: "table", label: "Table" },
            ] as const
          ).map((mode) => (
            <button
              key={mode.id}
              type="button"
              onClick={() => onChangeSearch?.({ view: mode.id, section })}
              className={`px-2 py-0.5 rounded text-fine font-medium cursor-pointer ${
                view === mode.id
                  ? "bg-app-subtle text-app-heading border border-app-border"
                  : "text-app-muted hover:text-app-heading"
              }`}
            >
              {mode.label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 flex min-h-0 overflow-hidden">
        {view === "diagram" && (
          <div className="w-1/2 p-3 min-w-0 border-r border-app-border">
            <OntologySchemaGraph
              schema={schema}
              selectedClassId={selectedClassId}
              onSelectClass={setSelectedClassId}
            />
          </div>
        )}
        <div className={view === "table" ? "flex-1 min-w-0 overflow-auto" : "w-1/2 min-w-0 overflow-auto"}>
          <EngineSettingsPage mode="ontology" />
        </div>
      </div>
    </div>
  );
};
