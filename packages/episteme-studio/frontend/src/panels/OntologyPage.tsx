import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CheckCircle2, Loader2, MoreHorizontal, RotateCcw, Save, Undo2 } from "lucide-react";
import { DangerConfirm } from "@/ui/DangerConfirm";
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
    settings,
    draftSchema,
    draftAliases,
    isSaving,
    saveOntologyDraft,
    discardOntologyDraft,
    resetEngineSettings,
    selectedItem,
    setSelectedItem,
    setActiveCategory,
    setOntologySubTab,
    setUnmappedSubTab,
  } = useEngineSettingsStore();
  const { schema } = useEngineSchema();

  const [saveSuccess, setSaveSuccess] = useState(false);
  const [isOverflowOpen, setIsOverflowOpen] = useState(false);
  const [isFactoryResetOpen, setIsFactoryResetOpen] = useState(false);
  const [focusRequest, setFocusRequest] = useState<{ id: string; seq: number } | null>(null);
  const resetOpenerRef = useRef<HTMLElement | null>(null);

  const hasUnsavedChanges = useMemo(() => {
    if (!settings) return false;
    const schemaChanged = JSON.stringify(draftSchema) !== JSON.stringify(settings.schema_config);
    const aliasesChanged =
      JSON.stringify(draftAliases) !== JSON.stringify(settings.predicate_aliases || {});
    return schemaChanged || aliasesChanged;
  }, [draftSchema, draftAliases, settings]);

  const handleSave = useCallback(async () => {
    try {
      await saveOntologyDraft();
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch {
      // Handled by store
    }
  }, [saveOntologyDraft]);

  const handleFocusInGraph = useCallback(
    (classId: string) => {
      setFocusRequest((prev) => ({ id: classId, seq: (prev?.seq ?? 0) + 1 }));
    },
    [],
  );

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
          <span className="text-small font-semibold text-app-heading truncate">
            TBox Ontology &amp; Polarity Matrix
          </span>
          {hasUnsavedChanges ? (
            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-500/10 border border-amber-500/20 text-[10px] font-mono text-amber-600 dark:text-amber-400 shrink-0">
              <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
              Unsaved draft
            </span>
          ) : saveSuccess ? (
            <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-emerald-500/10 border border-emerald-500/20 text-[10px] font-mono text-emerald-600 dark:text-emerald-400 shrink-0">
              <CheckCircle2 className="w-3 h-3" />
              Saved
            </span>
          ) : null}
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

        <div className="flex items-center gap-2 shrink-0">
          {hasUnsavedChanges && (
            <button
              type="button"
              onClick={discardOntologyDraft}
              disabled={isSaving}
              className="h-7 px-2.5 rounded-[4px] border border-app-border bg-app-bg hover:bg-app-subtle text-app-muted hover:text-app-heading text-xs font-sans font-medium transition-colors cursor-pointer disabled:opacity-40 inline-flex items-center gap-1"
              title="Discard unsaved local ontology edits"
            >
              <Undo2 className="w-3 h-3" />
              <span>Discard Draft</span>
            </button>
          )}

          <button
            type="button"
            onClick={handleSave}
            disabled={isSaving || !hasUnsavedChanges}
            className="h-7 px-3 rounded-[4px] bg-[#2563EB] hover:bg-blue-600 text-white text-xs font-sans font-medium transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed inline-flex items-center gap-1.5"
            title={hasUnsavedChanges ? "Save ontology changes" : "No unsaved ontology changes"}
          >
            {isSaving ? (
              <>
                <Loader2 className="w-3 h-3 animate-spin" />
                <span>Saving...</span>
              </>
            ) : (
              <>
                <Save className="w-3 h-3" />
                <span>Save</span>
              </>
            )}
          </button>

          <div className="relative">
            <button
              type="button"
              onClick={() => setIsOverflowOpen((v) => !v)}
              className="h-7 w-7 rounded-[4px] border border-app-border bg-app-bg hover:bg-app-subtle text-app-muted hover:text-app-heading inline-flex items-center justify-center cursor-pointer"
              title="Ontology workspace actions"
              aria-label="Ontology workspace actions"
            >
              <MoreHorizontal className="w-3.5 h-3.5" />
            </button>
            {isOverflowOpen && (
              <div
                className="absolute right-0 mt-1 w-52 rounded-[6px] border border-app-border bg-app-surface shadow-lg py-1 z-50"
                onMouseLeave={() => setIsOverflowOpen(false)}
              >
                <button
                  type="button"
                  onClick={() => {
                    setIsOverflowOpen(false);
                    resetOpenerRef.current =
                      document.activeElement instanceof HTMLElement
                        ? document.activeElement
                        : null;
                    setIsFactoryResetOpen(true);
                  }}
                  className="w-full px-3 py-1.5 text-left text-xs font-sans text-rose-600 dark:text-rose-400 hover:bg-rose-500/10 inline-flex items-center gap-2 cursor-pointer"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  <span>Reset to Factory Defaults</span>
                </button>
              </div>
            )}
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
                schema={draftSchema}
                selectedClassId={selectedClassId}
                onSelectClass={handleSelectClass}
                focusRequest={focusRequest}
              />
            </div>
          </ResizablePanel>
        )}
        <div className="flex-1 min-w-0 overflow-hidden">
          <EngineSettingsPage
            mode="ontology"
            hideLeftRail
            onFocusInGraph={view === "diagram" ? handleFocusInGraph : undefined}
          />
        </div>
      </div>

      <DangerConfirm
        open={isFactoryResetOpen}
        onOpenChange={setIsFactoryResetOpen}
        returnFocusRef={resetOpenerRef}
        title="Reset all engine settings to factory defaults?"
        description="This resets ontology schema definitions, predicate aliases, model defaults, and decision engine settings back to factory defaults."
        confirmLabel="Reset to Factory Defaults"
        onConfirm={resetEngineSettings}
      />
    </div>
  );
};
