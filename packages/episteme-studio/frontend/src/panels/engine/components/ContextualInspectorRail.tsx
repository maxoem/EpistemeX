import React, { useEffect, useMemo, useState } from "react";
import { useNavigate } from "@tanstack/react-router";
import {
  AlertTriangle,
  ArrowLeftRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Crosshair,
  History,
  Info,
  PlusCircle,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../../../api/client";
import type {
  OntologyRevisionSummary,
  OntologyValidateResponse,
  SchemaConfig,
  SchemaDiagnostic,
  UnmappedPredicateInfo,
} from "../../../api/types";
import { SelectedItem, SelectedItemType } from "../types";
import { computeSchemaSummary, deriveQuickMapTargets } from "../ontologyHelpers";

const SEMANTIC_TYPE_BADGE: Record<
  SelectedItemType,
  { label: string; className: string }
> = {
  node: {
    label: "Entity Class",
    className: "bg-blue-500/10 text-blue-600 dark:text-blue-400 border-blue-500/20",
  },
  component: {
    label: "Theory Component",
    className: "bg-purple-500/10 text-purple-600 dark:text-purple-400 border-purple-500/20",
  },
  relation: {
    label: "Domain Relation",
    className: "bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border-indigo-500/20",
  },
  arg_relation: {
    label: "Argument Relation",
    className: "bg-violet-500/10 text-violet-600 dark:text-violet-400 border-violet-500/20",
  },
  alias: {
    label: "Predicate Alias",
    className: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20",
  },
  unmapped_predicate: {
    label: "Unmapped Predicate",
    className: "bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/20",
  },
};

interface ContextualInspectorRailProps {
  selectedItem: SelectedItem | null;
  onSelectItem?: (item: SelectedItem) => void;
  onDeselect: () => void;
  draftSchema: SchemaConfig;
  onUpdateSchema: (nextSchema: SchemaConfig) => void;
  draftAliases: Record<string, any>;
  onUpdateAliases: (nextAliases: Record<string, any>) => void;
  unmappedPredicates: UnmappedPredicateInfo[];
  onQuickMap: (
    predicate: string,
    polarity: -1 | 0 | 1,
    canonical?: string,
    definition?: string,
  ) => Promise<void>;
  allCanonicalRelations: string[];
  onFocusInGraph?: (classId: string) => void;
  draftModels?: any;
  draftDecisionEngine?: any;
  activeCategory?: string;
}

export const ContextualInspectorRail: React.FC<ContextualInspectorRailProps> = ({
  selectedItem,
  onSelectItem,
  onDeselect,
  draftSchema,
  onUpdateSchema,
  draftAliases,
  onUpdateAliases,
  unmappedPredicates,
  onQuickMap,
  allCanonicalRelations,
  onFocusInGraph,
  draftModels,
  draftDecisionEngine,
  activeCategory,
}) => {
  const navigate = useNavigate();
  const [showPromptPreview, setShowPromptPreview] = useState(false);
  const [unmappedDefDraft, setUnmappedDefDraft] = useState("");
  const [validationResult, setValidationResult] = useState<OntologyValidateResponse | null>(null);
  const [revisions, setRevisions] = useState<OntologyRevisionSummary[]>([]);
  const [revisionsLoaded, setRevisionsLoaded] = useState(false);

  // Reset per-item ephemeral state when selection changes
  useEffect(() => {
    setShowPromptPreview(false);
    setUnmappedDefDraft("");
  }, [selectedItem?.type, selectedItem?.id]);

  // Run live TBox validation on draftSchema (ISSUE-170)
  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(() => {
      api
        .validateOntology(draftSchema)
        .then((res) => {
          if (!cancelled) setValidationResult(res);
        })
        .catch(() => {
          if (!cancelled) setValidationResult(null);
        });
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [draftSchema]);

  // Fetch ontology revision history (ISSUE-169)
  useEffect(() => {
    let cancelled = false;
    const params = selectedItem
      ? {
          item_type: selectedItem.type === "unmapped_predicate" ? undefined : selectedItem.type,
          item_id: selectedItem.type === "unmapped_predicate" ? undefined : selectedItem.id,
        }
      : undefined;
    api
      .listOntologyRevisions(params)
      .then((list) => {
        if (!cancelled) {
          setRevisions(list);
          setRevisionsLoaded(true);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setRevisions([]);
          setRevisionsLoaded(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selectedItem?.type, selectedItem?.id, draftSchema.version]);

  const getItemDefinition = (): string => {
    if (!selectedItem) return "";
    switch (selectedItem.type) {
      case "node":
        return draftSchema.node_definitions?.[selectedItem.id] || "";
      case "relation":
        return draftSchema.relation_definitions?.[selectedItem.id] || "";
      case "component":
        return draftSchema.component_definitions?.[selectedItem.id] || "";
      case "arg_relation":
        return draftSchema.argument_relation_definitions?.[selectedItem.id] || "";
      case "alias": {
        const entry = draftAliases[selectedItem.id];
        return typeof entry === "object" ? entry?.definition || "" : "";
      }
      default:
        return "";
    }
  };

  const handleDefinitionChange = (newDef: string) => {
    if (!selectedItem) return;
    if (selectedItem.type === "node") {
      onUpdateSchema({
        ...draftSchema,
        node_definitions: { ...draftSchema.node_definitions, [selectedItem.id]: newDef },
      });
    } else if (selectedItem.type === "relation") {
      onUpdateSchema({
        ...draftSchema,
        relation_definitions: { ...draftSchema.relation_definitions, [selectedItem.id]: newDef },
      });
    } else if (selectedItem.type === "component") {
      onUpdateSchema({
        ...draftSchema,
        component_definitions: { ...draftSchema.component_definitions, [selectedItem.id]: newDef },
      });
    } else if (selectedItem.type === "arg_relation") {
      onUpdateSchema({
        ...draftSchema,
        argument_relation_definitions: {
          ...draftSchema.argument_relation_definitions,
          [selectedItem.id]: newDef,
        },
      });
    } else if (selectedItem.type === "alias") {
      const prev = draftAliases[selectedItem.id];
      const nextEntry =
        typeof prev === "object"
          ? { ...prev, definition: newDef }
          : { polarity: prev ?? 0, canonical: null, definition: newDef };
      onUpdateAliases({ ...draftAliases, [selectedItem.id]: nextEntry });
    }
  };

  const linkedAliases = useMemo(() => {
    if (!selectedItem || (selectedItem.type !== "relation" && selectedItem.type !== "arg_relation")) {
      return [];
    }
    return Object.entries(draftAliases)
      .filter(([, details]) => typeof details === "object" && details?.canonical === selectedItem.id)
      .map(([alias]) => alias);
  }, [selectedItem, draftAliases]);

  const selectedUnmappedInfo = useMemo(() => {
    if (!selectedItem || selectedItem.type !== "unmapped_predicate") return null;
    return unmappedPredicates.find((p) => p.predicate === selectedItem.id) || null;
  }, [selectedItem, unmappedPredicates]);

  const quickMapTargets = useMemo(() => deriveQuickMapTargets(draftSchema), [draftSchema]);

  const schemaSummary = useMemo(
    () => computeSchemaSummary(draftSchema, draftAliases, unmappedPredicates.length),
    [draftSchema, draftAliases, unmappedPredicates.length],
  );

  const itemDiagnostics: SchemaDiagnostic[] = useMemo(() => {
    if (!validationResult?.diagnostics) return [];
    if (!selectedItem) return validationResult.diagnostics;
    return validationResult.diagnostics.filter(
      (d) => d.item_type === selectedItem.type && d.item_id === selectedItem.id,
    );
  }, [validationResult, selectedItem]);

  const definitionText = getItemDefinition();
  const isSchemaDefinitionType =
    selectedItem?.type === "node" ||
    selectedItem?.type === "component" ||
    selectedItem?.type === "relation" ||
    selectedItem?.type === "arg_relation";

  const isRelationType =
    selectedItem?.type === "relation" || selectedItem?.type === "arg_relation";

  const symmetricSet = useMemo(
    () => new Set(draftSchema.symmetric_relations || []),
    [draftSchema.symmetric_relations],
  );
  const functionalSet = useMemo(
    () => new Set(draftSchema.functional_relations || []),
    [draftSchema.functional_relations],
  );

  const toggleRelationSetField = (
    field: "symmetric_relations" | "functional_relations",
    relId: string,
  ) => {
    const current = new Set(draftSchema[field] || []);
    if (current.has(relId)) {
      current.delete(relId);
    } else {
      current.add(relId);
    }
    onUpdateSchema({
      ...draftSchema,
      [field]: Array.from(current).sort(),
    });
  };

  const handleInverseChange = (relId: string, targetInverse: string) => {
    const nextInverses = { ...(draftSchema.inverse_relations || {}) };
    if (!targetInverse) {
      delete nextInverses[relId];
    } else {
      nextInverses[relId] = targetInverse;
    }
    onUpdateSchema({
      ...draftSchema,
      inverse_relations: nextInverses,
    });
  };

  const currentInverse =
    isRelationType && selectedItem ? draftSchema.inverse_relations?.[selectedItem.id] || "" : "";
  const reciprocalInverse =
    currentInverse ? draftSchema.inverse_relations?.[currentInverse] || "" : "";
  const hasInverseMismatch =
    Boolean(currentInverse) &&
    selectedItem !== null &&
    reciprocalInverse !== selectedItem.id;

  const handleSyncReciprocal = () => {
    if (!selectedItem || !currentInverse) return;
    onUpdateSchema({
      ...draftSchema,
      inverse_relations: {
        ...(draftSchema.inverse_relations || {}),
        [selectedItem.id]: currentInverse,
        [currentInverse]: selectedItem.id,
      },
    });
  };

  // Alias entry helpers
  const aliasEntry =
    selectedItem?.type === "alias" ? draftAliases[selectedItem.id] : undefined;
  const aliasPolarity: number =
    typeof aliasEntry === "number"
      ? aliasEntry
      : aliasEntry?.polarity !== undefined
      ? aliasEntry.polarity
      : 0;
  const aliasCanonical: string =
    typeof aliasEntry === "object" && aliasEntry?.canonical ? aliasEntry.canonical : "";

  const handleAliasPatch = (patch: {
    canonical?: string | null;
    polarity?: number;
    definition?: string;
  }) => {
    if (!selectedItem || selectedItem.type !== "alias") return;
    const prev = draftAliases[selectedItem.id];
    const base =
      typeof prev === "object" && prev !== null
        ? prev
        : { polarity: typeof prev === "number" ? prev : 0, canonical: null, definition: "" };
    onUpdateAliases({
      ...draftAliases,
      [selectedItem.id]: { ...base, ...patch },
    });
  };

  const handleDeleteAlias = () => {
    if (!selectedItem || selectedItem.type !== "alias") return;
    const next = { ...draftAliases };
    delete next[selectedItem.id];
    onUpdateAliases(next);
    onDeselect();
  };

  const handlePromoteUnmapped = (targetKind: "relation" | "arg_relation") => {
    if (!selectedItem || selectedItem.type !== "unmapped_predicate") return;
    const pred = selectedItem.id;
    const def = unmappedDefDraft.trim();
    if (targetKind === "relation") {
      const nextTypes = draftSchema.relation_types.includes(pred)
        ? draftSchema.relation_types
        : [...draftSchema.relation_types, pred];
      onUpdateSchema({
        ...draftSchema,
        relation_types: nextTypes,
        relation_definitions: def
          ? { ...draftSchema.relation_definitions, [pred]: def }
          : draftSchema.relation_definitions,
      });
      onSelectItem?.({ type: "relation", id: pred });
    } else {
      const nextTypes = draftSchema.argument_relation_types.includes(pred)
        ? draftSchema.argument_relation_types
        : [...draftSchema.argument_relation_types, pred];
      onUpdateSchema({
        ...draftSchema,
        argument_relation_types: nextTypes,
        argument_relation_definitions: def
          ? { ...draftSchema.argument_relation_definitions, [pred]: def }
          : draftSchema.argument_relation_definitions,
        relation_polarities: {
          ...draftSchema.relation_polarities,
          [pred]: draftSchema.relation_polarities?.[pred] ?? 0,
        },
      });
      onSelectItem?.({ type: "arg_relation", id: pred });
    }
  };

  const renderDiagnosticsSection = (diagnostics: SchemaDiagnostic[], title: string) => (
    <div className="space-y-2 pt-3 border-t border-app-border">
      <div className="flex items-center justify-between">
        <span className="font-sans text-[12px] font-semibold text-app-text flex items-center gap-1.5">
          <ShieldCheck className="w-3.5 h-3.5 text-app-muted" />
          <span>{title}</span>
        </span>
        <span className="font-mono text-[10px] text-app-muted">
          {diagnostics.length} {diagnostics.length === 1 ? "issue" : "issues"}
        </span>
      </div>

      {diagnostics.length === 0 ? (
        <div className="p-2.5 rounded-[4px] bg-app-bg border border-app-border/70 text-[11px] font-sans text-app-muted flex items-center gap-1.5">
          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
          <span>
            {validationResult
              ? "No TBox diagnostics reported."
              : "TBox validator unavailable offline."}
          </span>
        </div>
      ) : (
        <div className="space-y-1.5">
          {diagnostics.slice(0, 6).map((diag, idx) => {
            const badgeStyles =
              diag.severity === "error"
                ? "bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/20"
                : diag.severity === "warning"
                ? "bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/20"
                : "bg-blue-500/15 text-blue-600 dark:text-blue-400 border-blue-500/20";
            return (
              <div
                key={`${diag.code}-${diag.item_id}-${idx}`}
                className="p-2 rounded-[4px] bg-app-bg border border-app-border/70 space-y-1"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[10px] font-medium text-app-text truncate">
                    {diag.code}
                  </span>
                  <span
                    className={`px-1.5 py-0.2 rounded font-mono text-[9px] font-semibold uppercase border shrink-0 ${badgeStyles}`}
                  >
                    {diag.severity}
                  </span>
                </div>
                <p className="font-sans text-[11px] text-app-muted leading-snug">
                  {diag.message}
                </p>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );

  const renderRevisionsSection = (title: string) => (
    <div className="space-y-2 pt-3 border-t border-app-border">
      <div className="flex items-center justify-between">
        <span className="font-sans text-[12px] font-semibold text-app-text flex items-center gap-1.5">
          <History className="w-3.5 h-3.5 text-app-muted" />
          <span>{title}</span>
        </span>
        <span className="font-mono text-[10px] text-app-muted">
          {revisions.length} {revisions.length === 1 ? "revision" : "revisions"}
        </span>
      </div>

      {revisions.length === 0 ? (
        <div className="p-2.5 rounded-[4px] bg-app-bg border border-app-border/70 text-[11px] font-sans text-app-muted">
          {revisionsLoaded
            ? "No recorded ontology revisions yet."
            : "Revision history unavailable offline."}
        </div>
      ) : (
        <div className="border-l border-app-border pl-3 space-y-2.5 pt-0.5">
          {revisions.slice(0, 5).map((rev) => (
            <div key={rev.revision_id} className="space-y-0.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[11px] font-medium text-app-text truncate">
                  {rev.revision_id.slice(0, 10)}
                </span>
                <span className="font-mono text-[10px] text-app-muted shrink-0">
                  {rev.created_at.slice(0, 16).replace("T", " ")}
                </span>
              </div>
              <p className="font-sans text-[11px] text-app-muted leading-snug">
                {rev.message || `Updated via ${rev.source}`}
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );

  return (
    <div className="w-full h-full flex flex-col bg-app-surface overflow-hidden select-none">
      {/* Compact Header */}
      {selectedItem ? (
        <div className="px-4 py-2.5 border-b border-app-border bg-app-surface flex items-center justify-between gap-2 shrink-0">
          <div className="min-w-0 flex items-center gap-2">
            <h2
              className="font-display text-[14px] font-semibold text-app-text truncate"
              title={selectedItem.id}
            >
              {selectedItem.id}
            </h2>
            <span
              className={`px-1.5 py-0.5 rounded text-[10px] font-mono border shrink-0 ${
                SEMANTIC_TYPE_BADGE[selectedItem.type].className
              }`}
            >
              {SEMANTIC_TYPE_BADGE[selectedItem.type].label}
            </span>
          </div>
          <button
            type="button"
            onClick={onDeselect}
            className="p-1 rounded hover:bg-app-subtle dark:hover:bg-white/10 text-app-muted hover:text-app-text transition-colors cursor-pointer shrink-0"
            title="Close Inspector"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      ) : (
        <div className="px-4 py-2.5 border-b border-app-border bg-app-surface flex items-center justify-between gap-2 shrink-0">
          <span className="font-sans font-semibold text-[13px] text-app-text tracking-tight">
            Schema Summary
          </span>
          <span className="font-mono text-[10px] text-app-muted">
            {schemaSummary.version}
          </span>
        </div>
      )}

      {/* Scrollable Inspector Body */}
      <div className="flex-1 overflow-y-auto p-4 space-y-4 select-text">
        {selectedItem ? (
          <div className="space-y-4">
            {/* Focus in TBox Graph action for classes & components */}
            {(selectedItem.type === "node" || selectedItem.type === "component") &&
              onFocusInGraph && (
                <button
                  type="button"
                  onClick={() => onFocusInGraph(selectedItem.id)}
                  className="w-full h-7 px-2.5 rounded-[4px] border border-app-border bg-app-bg hover:bg-app-subtle text-app-text text-xs font-sans font-medium transition-colors cursor-pointer inline-flex items-center justify-center gap-1.5"
                >
                  <Crosshair className="w-3.5 h-3.5 text-[#2563EB]" />
                  <span>Focus in TBox Graph</span>
                </button>
              )}

            {/* Prompt Guidance Editor (for node, component, relation, arg_relation, alias) */}
            {selectedItem.type !== "unmapped_predicate" && (
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-sans text-[12px] font-semibold text-app-text">
                    Semantic Prompt Guidance
                  </span>
                  <span className="font-mono text-[10px] text-app-muted uppercase">
                    {definitionText.length} CHARS
                  </span>
                </div>

                <textarea
                  value={definitionText}
                  onChange={(e) => handleDefinitionChange(e.target.value)}
                  rows={5}
                  placeholder="Enter extraction criteria and taxonomy boundaries for this element..."
                  className="w-full p-[10px] rounded-[4px] bg-app-subtle text-app-text font-sans text-[13px] leading-[18px] border border-app-border focus:bg-app-bg focus:border-[#2563EB] focus:outline-none placeholder:text-app-muted/50 resize-y transition-colors"
                />

                {isSchemaDefinitionType && !definitionText.trim() && (
                  <div className="flex items-center gap-1.5 text-[11px] font-sans text-amber-600 dark:text-amber-400">
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                    <span>Empty — falls back to &apos;No description provided.&apos;</span>
                  </div>
                )}

                {isSchemaDefinitionType && (
                  <div>
                    <button
                      type="button"
                      onClick={() => setShowPromptPreview((v) => !v)}
                      className="inline-flex items-center gap-1 text-[11px] font-sans text-app-muted hover:text-app-text cursor-pointer"
                    >
                      {showPromptPreview ? (
                        <ChevronDown className="w-3 h-3" />
                      ) : (
                        <ChevronRight className="w-3 h-3" />
                      )}
                      <span>Preview prompt fragment</span>
                    </button>
                    {showPromptPreview && (
                      <pre className="mt-1.5 p-2 rounded-[4px] bg-app-bg border border-app-border font-mono text-[11px] text-app-muted whitespace-pre-wrap break-words">
                        {JSON.stringify(
                          {
                            [selectedItem.id]:
                              definitionText.trim() || "No description provided.",
                          },
                          null,
                          2,
                        )}
                      </pre>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* Component Partition Toggle */}
            {selectedItem.type === "component" && (
              <div className="space-y-2 pt-1">
                <span className="font-sans text-[12px] font-semibold text-app-text block">
                  Theory Partition Assignment
                </span>
                <div className="p-0.5 inline-flex items-center bg-app-subtle/60 rounded-[4px] border border-app-border/60 gap-0.5 text-xs font-mono w-full">
                  <button
                    type="button"
                    onClick={() => {
                      onUpdateSchema({
                        ...draftSchema,
                        component_partitions: {
                          ...draftSchema.component_partitions,
                          [selectedItem.id]: "A",
                        },
                      });
                    }}
                    className={`flex-1 py-1 px-2 rounded-[3px] transition-all cursor-pointer text-center ${
                      draftSchema.component_partitions?.[selectedItem.id] === "A"
                        ? "bg-app-bg text-purple-700 dark:text-purple-400 font-semibold border border-app-border dark:border-purple-500/30 shadow-2xs"
                        : "text-app-muted hover:text-app-text"
                    }`}
                  >
                    Part. A (Core)
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      onUpdateSchema({
                        ...draftSchema,
                        component_partitions: {
                          ...draftSchema.component_partitions,
                          [selectedItem.id]: "B",
                        },
                      });
                    }}
                    className={`flex-1 py-1 px-2 rounded-[3px] transition-all cursor-pointer text-center ${
                      draftSchema.component_partitions?.[selectedItem.id] !== "A"
                        ? "bg-app-bg text-blue-700 dark:text-blue-400 font-semibold border border-app-border dark:border-blue-500/30 shadow-2xs"
                        : "text-app-muted hover:text-app-text"
                    }`}
                  >
                    Part. B (Data)
                  </button>
                </div>
              </div>
            )}

            {/* Relation & Argument Relation Formal Properties */}
            {isRelationType && (
              <div className="space-y-3 pt-2 border-t border-app-border">
                <span className="font-sans text-[12px] font-semibold text-app-text block">
                  Formal Relation Properties
                </span>

                <div className="grid grid-cols-2 gap-1.5">
                  <button
                    type="button"
                    onClick={() =>
                      toggleRelationSetField("symmetric_relations", selectedItem.id)
                    }
                    className={`h-7 px-2 rounded-[4px] border text-xs font-mono transition-colors cursor-pointer ${
                      symmetricSet.has(selectedItem.id)
                        ? "bg-purple-500/15 text-purple-700 dark:text-purple-300 border-purple-500/30 font-semibold"
                        : "bg-app-bg text-app-muted border-app-border hover:text-app-text"
                    }`}
                  >
                    Symmetric
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      toggleRelationSetField("functional_relations", selectedItem.id)
                    }
                    className={`h-7 px-2 rounded-[4px] border text-xs font-mono transition-colors cursor-pointer ${
                      functionalSet.has(selectedItem.id)
                        ? "bg-blue-500/15 text-blue-700 dark:text-blue-300 border-blue-500/30 font-semibold"
                        : "bg-app-bg text-app-muted border-app-border hover:text-app-text"
                    }`}
                  >
                    Functional
                  </button>
                </div>

                <div className="space-y-1">
                  <label className="font-sans text-[11px] font-medium text-app-muted flex items-center gap-1">
                    <ArrowLeftRight className="w-3 h-3" />
                    <span>Inverse Relation</span>
                  </label>
                  <select
                    value={currentInverse}
                    onChange={(e) => handleInverseChange(selectedItem.id, e.target.value)}
                    className="w-full h-7 px-2 rounded-[4px] bg-app-bg text-app-text border border-app-border text-xs font-mono focus:outline-none focus:border-[#2563EB]"
                  >
                    <option value="">None (no inverse)</option>
                    {allCanonicalRelations
                      .filter((r) => r !== selectedItem.id)
                      .map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                  </select>
                  {hasInverseMismatch && (
                    <div className="flex items-center justify-between gap-2 pt-1 text-[11px] text-amber-600 dark:text-amber-400">
                      <span className="truncate">
                        {currentInverse} does not point back to {selectedItem.id}.
                      </span>
                      <button
                        type="button"
                        onClick={handleSyncReciprocal}
                        className="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/30 font-mono text-[10px] shrink-0 cursor-pointer hover:bg-amber-500/25"
                      >
                        Sync
                      </button>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* Dialectical Polarity for arg_relation, or relation when present */}
            {(selectedItem.type === "arg_relation" ||
              (selectedItem.type === "relation" &&
                selectedItem.id in (draftSchema.relation_polarities || {}))) && (
              <div className="space-y-2 pt-1">
                <span className="font-sans text-[12px] font-semibold text-app-text block">
                  Dialectical Polarity Weight
                </span>
                <div className="p-0.5 inline-flex items-center bg-app-subtle/60 rounded-[4px] border border-app-border/60 gap-0.5 text-xs font-mono w-full">
                  {[
                    { val: 1, label: "+1 Support", activeCls: "text-emerald-700 dark:text-emerald-400 dark:border-emerald-500/30" },
                    { val: 0, label: "0 Neutral", activeCls: "text-app-text" },
                    { val: -1, label: "-1 Attack", activeCls: "text-rose-700 dark:text-rose-400 dark:border-rose-500/30" },
                  ].map((opt) => {
                    const currentPol = draftSchema.relation_polarities?.[selectedItem.id] ?? 0;
                    return (
                      <button
                        key={opt.val}
                        type="button"
                        onClick={() =>
                          onUpdateSchema({
                            ...draftSchema,
                            relation_polarities: {
                              ...draftSchema.relation_polarities,
                              [selectedItem.id]: opt.val,
                            },
                          })
                        }
                        className={`flex-1 py-1 rounded-[3px] transition-all cursor-pointer text-center ${
                          currentPol === opt.val
                            ? `bg-app-bg font-semibold border border-app-border shadow-2xs ${opt.activeCls}`
                            : "text-app-muted hover:text-app-text"
                        }`}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Alias Editor (canonical, polarity, delete) */}
            {selectedItem.type === "alias" && (
              <div className="space-y-3 pt-2 border-t border-app-border">
                <div className="space-y-1">
                  <label className="font-sans text-[12px] font-semibold text-app-text block">
                    Canonical Target Relation
                  </label>
                  <select
                    value={aliasCanonical}
                    onChange={(e) =>
                      handleAliasPatch({ canonical: e.target.value || null })
                    }
                    className="w-full h-7 px-2 rounded-[4px] bg-app-bg text-app-text border border-app-border text-xs font-mono focus:outline-none focus:border-[#2563EB]"
                  >
                    <option value="">Unlinked (polarity only)</option>
                    {allCanonicalRelations.map((r) => (
                      <option key={r} value={r}>
                        → {r}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-1.5">
                  <span className="font-sans text-[12px] font-semibold text-app-text block">
                    Alias Polarity
                  </span>
                  <div className="p-0.5 inline-flex items-center bg-app-subtle/60 rounded-[4px] border border-app-border/60 gap-0.5 text-xs font-mono w-full">
                    {[
                      { val: 1, label: "+1 Supp", activeCls: "text-emerald-700 dark:text-emerald-400" },
                      { val: 0, label: "0 Neut", activeCls: "text-app-text" },
                      { val: -1, label: "-1 Atk", activeCls: "text-rose-700 dark:text-rose-400" },
                    ].map((opt) => (
                      <button
                        key={opt.val}
                        type="button"
                        onClick={() => handleAliasPatch({ polarity: opt.val })}
                        className={`flex-1 py-1 rounded-[3px] transition-all cursor-pointer text-center ${
                          aliasPolarity === opt.val
                            ? `bg-app-bg font-semibold border border-app-border shadow-2xs ${opt.activeCls}`
                            : "text-app-muted hover:text-app-text"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>

                <button
                  type="button"
                  onClick={handleDeleteAlias}
                  className="w-full h-7 px-2.5 rounded-[4px] border border-rose-500/30 bg-rose-500/10 hover:bg-rose-500/20 text-rose-600 dark:text-rose-400 text-xs font-sans font-medium transition-colors cursor-pointer inline-flex items-center justify-center gap-1.5"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  <span>Delete Alias</span>
                </button>
              </div>
            )}

            {/* Unmapped Predicate Actions */}
            {selectedItem.type === "unmapped_predicate" && selectedUnmappedInfo && (
              <div className="space-y-3 pt-1 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-sans text-[12px] font-semibold text-app-text">
                    Runtime Occurrences
                  </span>
                  <span className="font-mono font-bold text-amber-600 dark:text-amber-400">
                    {selectedUnmappedInfo.occurrences} hits
                  </span>
                </div>

                <div className="space-y-1">
                  <span className="font-sans text-[12px] font-semibold text-app-text">
                    Sample Runs
                  </span>
                  <div className="p-2 rounded-[4px] bg-app-bg border border-app-border/60 font-mono text-[11px] max-h-24 overflow-y-auto space-y-1">
                    {selectedUnmappedInfo.sample_runs.length === 0 ? (
                      <span className="text-app-muted">No sample runs recorded.</span>
                    ) : (
                      selectedUnmappedInfo.sample_runs.map((runId) => (
                        <div key={runId} className="truncate">
                          <button
                            type="button"
                            onClick={() =>
                              void navigate({ to: "/runs/$runId", params: { runId } })
                            }
                            className="text-[#2563EB] dark:text-blue-400 hover:underline cursor-pointer truncate max-w-full text-left"
                            title={`Open run ${runId}`}
                          >
                            → {runId}
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                <div className="space-y-1.5 pt-2 border-t border-app-border">
                  <label className="font-sans text-[12px] font-semibold text-app-text block">
                    Optional Mapping Definition
                  </label>
                  <input
                    type="text"
                    value={unmappedDefDraft}
                    onChange={(e) => setUnmappedDefDraft(e.target.value)}
                    placeholder="Criteria or rationale for this predicate..."
                    className="w-full h-7 px-2 rounded-[4px] bg-app-bg text-app-text border border-app-border text-xs font-sans focus:outline-none focus:border-[#2563EB]"
                  />
                </div>

                <div className="space-y-1.5">
                  <span className="font-sans text-[12px] font-semibold text-app-text block">
                    Map to Canonical Target
                  </span>
                  <select
                    defaultValue=""
                    onChange={(e) => {
                      const canonical = e.target.value;
                      if (!canonical) return;
                      const pol = draftSchema.relation_polarities?.[canonical] ?? 0;
                      onQuickMap(
                        selectedItem.id,
                        pol as -1 | 0 | 1,
                        canonical,
                        unmappedDefDraft.trim() || undefined,
                      );
                      e.target.value = "";
                    }}
                    className="w-full h-7 px-2 rounded-[4px] bg-app-bg text-app-text border border-app-border text-xs font-mono focus:outline-none focus:border-[#2563EB]"
                  >
                    <option value="">Select Target Relation...</option>
                    {allCanonicalRelations.map((r) => (
                      <option key={r} value={r}>
                        → {r}
                      </option>
                    ))}
                  </select>
                </div>

                {quickMapTargets.length > 0 && (
                  <div className="grid grid-cols-3 gap-1 font-mono text-[11px]">
                    {quickMapTargets.map((target) => {
                      const cls =
                        target.polarity > 0
                          ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 hover:bg-emerald-500/25 border-emerald-500/25"
                          : target.polarity < 0
                          ? "bg-rose-500/15 text-rose-600 dark:text-rose-400 hover:bg-rose-500/25 border-rose-500/25"
                          : "bg-app-bg text-app-muted hover:text-app-text border-app-border";
                      return (
                        <button
                          key={target.canonical}
                          type="button"
                          onClick={() =>
                            onQuickMap(
                              selectedItem.id,
                              target.polarity,
                              target.canonical,
                              unmappedDefDraft.trim() || undefined,
                            )
                          }
                          className={`h-6 px-1 rounded-[4px] border cursor-pointer font-medium truncate ${cls}`}
                          title={`Map to ${target.canonical}`}
                        >
                          {target.label}
                        </button>
                      );
                    })}
                  </div>
                )}

                <div className="space-y-1.5 pt-2 border-t border-app-border">
                  <span className="font-sans text-[12px] font-semibold text-app-text block">
                    Promote to New Canonical Relation
                  </span>
                  <div className="grid grid-cols-2 gap-1.5">
                    <button
                      type="button"
                      onClick={() => handlePromoteUnmapped("relation")}
                      className="h-7 px-2 rounded-[4px] border border-app-border bg-app-bg hover:bg-app-subtle text-app-text text-[11px] font-sans font-medium cursor-pointer inline-flex items-center justify-center gap-1"
                    >
                      <PlusCircle className="w-3 h-3 text-[#2563EB]" />
                      <span>Domain Rel.</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handlePromoteUnmapped("arg_relation")}
                      className="h-7 px-2 rounded-[4px] border border-app-border bg-app-bg hover:bg-app-subtle text-app-text text-[11px] font-sans font-medium cursor-pointer inline-flex items-center justify-center gap-1"
                    >
                      <PlusCircle className="w-3 h-3 text-purple-500" />
                      <span>Arg. Relation</span>
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* Clickable Mapped Aliases List (if relation) */}
            {linkedAliases.length > 0 && (
              <div className="space-y-1.5 pt-2 border-t border-app-border">
                <div className="flex items-center justify-between">
                  <span className="font-sans text-[12px] font-semibold text-app-text">
                    Mapped Aliases
                  </span>
                  <span className="font-mono text-[10px] text-app-muted">
                    {linkedAliases.length} {linkedAliases.length === 1 ? "alias" : "aliases"}
                  </span>
                </div>
                <div className="flex flex-wrap gap-1 pt-0.5">
                  {linkedAliases.map((alias) => (
                    <button
                      key={alias}
                      type="button"
                      onClick={() => onSelectItem?.({ type: "alias", id: alias })}
                      className="px-1.5 py-0.5 rounded-[4px] bg-app-bg hover:bg-app-subtle text-app-text font-mono text-[11px] border border-app-border/70 cursor-pointer transition-colors"
                      title={`Inspect alias "${alias}"`}
                    >
                      {alias}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Typed Slots for ISSUE-170 Diagnostics & ISSUE-169 Revisions */}
            {renderDiagnosticsSection(itemDiagnostics, "Schema Diagnostics & Constraints")}
            {renderRevisionsSection("Revision History")}
          </div>
        ) : (
          /* Honest Schema Summary when selectedItem === null */
          <div className="space-y-4">
            <div className="rounded-[4px] bg-app-bg border border-app-border overflow-hidden divide-y divide-app-border">
              <div className="px-3 py-2 flex items-center justify-between text-xs">
                <span className="font-sans text-app-muted text-[11px]">Entity Classes</span>
                <span className="font-mono font-medium text-app-text">
                  {schemaSummary.nodeCount}
                </span>
              </div>
              <div className="px-3 py-2 flex items-center justify-between text-xs">
                <span className="font-sans text-app-muted text-[11px]">Theory Components</span>
                <span className="font-mono font-medium text-app-text">
                  {schemaSummary.componentCount}
                </span>
              </div>
              <div className="px-3 py-2 flex items-center justify-between text-xs">
                <span className="font-sans text-app-muted text-[11px]">Domain Relations</span>
                <span className="font-mono font-medium text-app-text">
                  {schemaSummary.relationCount}
                </span>
              </div>
              <div className="px-3 py-2 flex items-center justify-between text-xs">
                <span className="font-sans text-app-muted text-[11px]">Argument Relations</span>
                <span className="font-mono font-medium text-app-text">
                  {schemaSummary.argRelationCount}
                </span>
              </div>
              <div className="px-3 py-2 flex items-center justify-between text-xs">
                <span className="font-sans text-app-muted text-[11px]">Missing Definitions</span>
                <span
                  className={`font-mono font-medium ${
                    schemaSummary.missingDefinitionsCount > 0
                      ? "text-amber-600 dark:text-amber-400"
                      : "text-emerald-600 dark:text-emerald-400"
                  }`}
                >
                  {schemaSummary.missingDefinitionsCount}
                </span>
              </div>
              <div className="px-3 py-2 flex items-center justify-between text-xs">
                <span className="font-sans text-app-muted text-[11px]">Mapped Aliases</span>
                <span className="font-mono font-medium text-app-text">
                  {schemaSummary.mappedAliasesCount}
                </span>
              </div>
              <div className="px-3 py-2 flex items-center justify-between text-xs">
                <span className="font-sans text-app-muted text-[11px]">Pending Unmapped</span>
                <span
                  className={`font-mono font-medium ${
                    schemaSummary.pendingUnmappedCount > 0
                      ? "text-amber-600 dark:text-amber-400"
                      : "text-emerald-600 dark:text-emerald-400"
                  }`}
                >
                  {schemaSummary.pendingUnmappedCount}
                </span>
              </div>
              {validationResult?.schema_fingerprint && (
                <div className="px-3 py-2 flex items-center justify-between text-xs gap-2">
                  <span className="font-sans text-app-muted text-[11px] shrink-0">
                    Fingerprint
                  </span>
                  <span
                    className="font-mono text-[11px] text-app-text truncate"
                    title={validationResult.schema_fingerprint}
                  >
                    {validationResult.schema_fingerprint.slice(0, 12)}
                  </span>
                </div>
              )}
            </div>

            {renderDiagnosticsSection(
              validationResult?.diagnostics || [],
              "Schema Diagnostics",
            )}
            {renderRevisionsSection("Recent Revisions")}

            {/* Settings-mode summaries when used outside ontology */}
            {(activeCategory === "models" || activeCategory === "decision") && (
              <div className="space-y-1.5 pt-2 border-t border-app-border">
                <div className="font-sans text-[12px] font-semibold text-app-text flex items-center gap-1.5">
                  <Info className="w-3.5 h-3.5 text-app-muted" />
                  <span>
                    {activeCategory === "decision"
                      ? "Decision Engine"
                      : "Active Engine LLM"}
                  </span>
                </div>
                {activeCategory === "decision" ? (
                  <div className="font-mono text-[11px] text-app-muted space-y-0.5">
                    <div className="text-app-text truncate">
                      {draftDecisionEngine?.model_checkpoint || "aac6fef/laya-mlx"}
                    </div>
                    <div>
                      Provider: {(draftDecisionEngine?.provider || "laya").toUpperCase()}
                    </div>
                  </div>
                ) : (
                  <div className="font-mono text-[11px] text-app-muted">
                    <div className="text-app-text truncate">
                      {draftModels?.llm_model || "openai/gpt-4o-mini"}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
