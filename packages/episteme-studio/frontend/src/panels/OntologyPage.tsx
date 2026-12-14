import React, { useCallback, useEffect } from "react";
import { useEngineSchema, useEngineSettingsStore } from "../store/engineSettingsStore";
import { EngineSettingsPage } from "./engine/EngineSettingsPage";
import { OntologySchemaGraph } from "../graph/OntologySchemaGraph";
import { ResizablePanel } from "./ResizablePanel";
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
  const {
    selectedItem,
    setSelectedItem,
    setActiveCategory,
    setOntologySubTab,
    setUnmappedSubTab,
  } = useEngineSettingsStore();
  const { schema } = useEngineSchema();

  const selectedClassId =
    selectedItem && (selectedItem.type === "node" || selectedItem.type === "component")
      ? selectedItem.id
      : null;

  const handleSelectClass = useCallback(
    (classId: string | null) => {
      if (!classId) {
        if (selectedItem?.type === "node" || selectedItem?.type === "component") {
          setSelectedItem(null);
        }
        return;
      }
      const isNodeType = schema?.node_types?.includes(classId);
      const isComponentType = !isNodeType && schema?.component_types?.includes(classId);
      setActiveCategory("ontology");
      if (isComponentType) {
        setOntologySubTab("components");
        setSelectedItem({ type: "component", id: classId });
      } else {
        setOntologySubTab("nodes");
        setSelectedItem({ type: "node", id: classId });
      }
    },
    [schema, selectedItem, setActiveCategory, setOntologySubTab, setSelectedItem],
  );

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
          <ResizablePanel
            side="left"
            storageKey="episteme.ontology-graph-width"
            defaultWidth={440}
            minWidth={300}
            maxWidth={760}
            collapsible={true}
            collapsedWidth={40}
            collapsedLabel="TBox Schema"
            showFooter={false}
            className="!bg-app-bg !border-r !border-app-border"
          >
            <div className="h-full w-full p-2.5 min-w-0">
              <OntologySchemaGraph
                schema={schema}
                selectedClassId={selectedClassId}
                onSelectClass={handleSelectClass}
              />
            </div>
          </ResizablePanel>
        )}
        <div className="flex-1 min-w-0 overflow-hidden">
          <EngineSettingsPage mode="ontology" hideLeftRail />
        </div>
      </div>
    </div>
  );
};
