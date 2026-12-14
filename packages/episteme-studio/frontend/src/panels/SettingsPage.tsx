import React, { useEffect, useId, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Check,
  CheckCircle2,
  Cpu,
  Database,
  Eye,
  EyeOff,
  HardDrive,
  Key,
  Laptop,
  Moon,
  Network,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sliders,
  SlidersHorizontal,
  Sun,
  Terminal,
} from "lucide-react";
import { APP_CONFIG } from "@/config/app.ts";
import { Button } from "@/ui/Button";
import { Field, Input } from "@/ui/Field";
import { api } from "../api/client";
import type { SettingsTabParam } from "../router/searchParams";
import { useCredentialStore } from "../store/credentialStore";
import { useEngineSettingsStore } from "../store/engineSettingsStore";
import { useGraphSettingsStore } from "../store/graphSettingsStore";
import { useProjectSettingsStore } from "../store/projectSettingsStore";
import { useRunsStore } from "../store/runsStore";
import { ThemePreference, useThemeStore } from "../store/themeStore";
import { EngineSettingsPage } from "./engine/EngineSettingsPage";
import { RunCredentialsModal } from "./RunCredentialsModal";

const CypherConsole = React.lazy(() =>
  import("../console/CypherConsole").then((m) => ({ default: m.CypherConsole })),
);

export interface SettingsPageProps {
  tab?: SettingsTabParam;
  onChangeTab: (tab: SettingsTabParam) => void;
}

interface NavItem {
  id: SettingsTabParam;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

const SETTINGS_GROUPS: { group: string; items: NavItem[] }[] = [
  {
    group: "Studio",
    items: [
      { id: "workbench", label: "Workbench", icon: SlidersHorizontal },
      { id: "graph", label: "Graph Canvas", icon: Network },
    ],
  },
  {
    group: "Infrastructure",
    items: [
      { id: "connections", label: "Connections", icon: Database },
      { id: "governance", label: "Governance", icon: ShieldCheck },
    ],
  },
  {
    group: "Engine & Console",
    items: [
      { id: "models", label: "Models", icon: Cpu },
      { id: "decision", label: "Decision Engine", icon: Sliders },
      { id: "cypher", label: "Cypher Console", icon: Terminal },
    ],
  },
];

const THEME_OPTIONS: {
  id: ThemePreference;
  label: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  {
    id: "dark",
    label: "Dark Mode",
    description: "Deep contrast canvas for focused research",
    icon: Moon,
  },
  {
    id: "light",
    label: "Light Mode",
    description: "Clean paper-like white canvas for daylight use",
    icon: Sun,
  },
  {
    id: "system",
    label: "System",
    description: "Synchronizes with operating system scheme",
    icon: Laptop,
  },
];

/**
 * Consolidated Lab Settings page (`/settings?tab=...`) with left-rail section navigation.
 */
export const SettingsPage: React.FC<SettingsPageProps> = ({
  tab = "workbench",
  onChangeTab,
}) => {
  const themeGroup = useId();
  const promptGroup = useId();
  const { setActiveCategory } = useEngineSettingsStore();
  const {
    capabilities,
    activeDataSource,
    setActiveDataSource,
    fetchCapabilities,
    selectedRunDetail,
  } = useRunsStore();
  const { themePreference, setThemePreference, theme } = useThemeStore();
  const { settings: graphSettings, updateSettings: updateGraphSettings, resetSettings: resetGraphSettings } =
    useGraphSettingsStore();
  const {
    langfuseHost,
    setLangfuseHost,
    langfusePublicKey,
    setLangfusePublicKey,
    langfuseSecretKey,
    setLangfuseSecretKey,
    langfuseStatus,
    isTesting,
    isLangfuseDirty,
    testFeedback,
    testConnection,
    fetchLangfuseStatus,
    promptProvider,
    setPromptProvider,
    promptLabel,
    setPromptLabel,
    stageRefreshIntervalSeconds,
    setStageRefreshIntervalSeconds,
    advancedVisualizations,
    setAdvancedVisualizations,
    confidenceProgressionInterval,
    setConfidenceProgressionInterval,
  } = useProjectSettingsStore();
  const { lastUsedCredentials, getRunCredentials } = useCredentialStore();

  const [isCredsOpen, setIsCredsOpen] = useState(false);
  const [showSecretKey, setShowSecretKey] = useState(false);

  useEffect(() => {
    if (tab === "models" || tab === "decision") {
      setActiveCategory(tab);
    }
    if (tab === "connections") {
      void fetchLangfuseStatus();
    }
  }, [tab, setActiveCategory, fetchLangfuseStatus]);

  const activeCreds = selectedRunDetail?.run_id
    ? getRunCredentials(selectedRunDetail.run_id) || lastUsedCredentials
    : lastUsedCredentials;

  const isRunActive = selectedRunDetail?.status === "running";

  const langfuseBadge = isLangfuseDirty
    ? { label: "Unsaved / Untested", tone: "bg-amber-500/10 text-amber-600 dark:text-amber-400" }
    : langfuseStatus?.connected
      ? { label: "Connected", tone: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400" }
      : langfuseStatus?.configured
        ? { label: "Configured", tone: "bg-app-subtle text-app-heading" }
        : { label: "Not Configured", tone: "bg-app-subtle text-app-muted" };

  return (
    <div className="flex h-full w-full overflow-hidden bg-app-bg">
      {/* Left Rail Navigation */}
      <aside
        aria-label="Settings sections"
        className="w-56 shrink-0 border-r border-app-border bg-app-surface py-4 px-2.5 space-y-5 overflow-y-auto select-none"
      >
        {SETTINGS_GROUPS.map((group) => (
          <div key={group.group} className="space-y-1">
            <div className="px-2.5 pb-1 text-fine font-semibold uppercase tracking-wider text-app-muted">
              {group.group}
            </div>
            <div className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = tab === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onChangeTab(item.id)}
                    aria-current={active ? "page" : undefined}
                    className={`w-full px-2.5 py-1.5 rounded-control text-small inline-flex items-center justify-between transition-colors cursor-pointer ${
                      active
                        ? "bg-app-subtle text-app-heading font-medium border border-app-border"
                        : "text-app-muted hover:text-app-heading hover:bg-app-subtle/50 border border-transparent"
                    }`}
                  >
                    <span className="inline-flex items-center gap-2 min-w-0">
                      <Icon className="w-3.5 h-3.5 shrink-0" />
                      <span className="truncate">{item.label}</span>
                    </span>
                    {item.id === "cypher" && !capabilities?.neo4j && (
                      <span
                        className="w-1.5 h-1.5 rounded-full bg-amber-500 shrink-0"
                        title="Neo4j connection offline"
                      />
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </aside>

      {/* Main Content Pane */}
      <div className="flex-1 min-w-0 overflow-hidden bg-app-bg">
        {tab === "workbench" && (
          <div className="p-6 max-w-3xl mx-auto space-y-6 overflow-y-auto h-full">
            <div>
              <h1 className="text-heading font-semibold text-app-heading">
                Workbench Preferences
              </h1>
              <p className="text-small text-app-muted mt-1">
                Appearance, progression analytics, and local subsystem health.
              </p>
            </div>

            {/* Appearance & Theme */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 space-y-3">
              <div className="flex items-center justify-between pb-2 border-b border-app-border-subtle">
                <span className="text-body font-semibold text-app-heading">
                  Appearance &amp; Theme
                </span>
                <span className="text-fine font-mono text-app-muted">
                  Active: {theme}
                </span>
              </div>

              <fieldset className="divide-y divide-app-border-subtle">
                <legend className="sr-only">Theme preference</legend>
                {THEME_OPTIONS.map((opt) => {
                  const Icon = opt.icon;
                  const isSelected = themePreference === opt.id;
                  return (
                    <label
                      key={opt.id}
                      className="group flex cursor-pointer items-center justify-between gap-3 rounded-cell px-2 py-2.5 hover:bg-app-subtle"
                    >
                      <span className="flex items-center gap-2.5">
                        <Input
                          type="radio"
                          name={themeGroup}
                          checked={isSelected}
                          onChange={() => setThemePreference(opt.id)}
                        />
                        <Icon className="w-4 h-4 text-app-muted group-hover:text-app-heading shrink-0" />
                        <span>
                          <span className="font-medium text-app-heading text-small block">
                            {opt.label}
                          </span>
                          <span className="text-fine text-app-muted block">
                            {opt.description}
                          </span>
                        </span>
                      </span>
                      {isSelected && (
                        <span className="flex items-center gap-1 text-fine text-app-heading font-medium">
                          <Check className="w-3.5 h-3.5" />
                          <span>Active</span>
                        </span>
                      )}
                    </label>
                  );
                })}
              </fieldset>
            </section>

            {/* Advanced Visualizations & Progression Replay (Single Source of Truth) */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 space-y-3">
              <div className="flex items-center justify-between pb-2 border-b border-app-border-subtle">
                <div className="flex items-center gap-2">
                  <BarChart3 className="w-4 h-4 text-app-muted" />
                  <span className="text-body font-semibold text-app-heading">
                    Advanced Visualizations &amp; Progression Replay
                  </span>
                </div>
                <span className="text-fine uppercase px-1.5 py-0.5 rounded-cell bg-app-subtle text-app-muted border border-app-border">
                  Analytics
                </span>
              </div>
              <p className="text-fine text-app-muted leading-relaxed">
                Enables the confidence progression replay scrubber on completed phases and configures snapshot granularity.
              </p>

              <div className="space-y-3 rounded-panel border border-app-border bg-app-bg p-3">
                <Field
                  label="Advanced Visualizations"
                  description="Show confidence progression replay controls on completed phases"
                  className="flex items-center justify-between gap-3"
                >
                  {(controlProps) => (
                    <Button
                      {...controlProps}
                      variant="ghost"
                      onClick={() => setAdvancedVisualizations(!advancedVisualizations)}
                      className="group h-5 w-9 shrink-0 justify-start rounded-full border-app-control-border bg-app-subtle p-0.5 aria-checked:justify-end aria-checked:bg-app-heading"
                      role="switch"
                      aria-checked={advancedVisualizations}
                    >
                      <span className="size-3.5 rounded-full bg-app-heading group-aria-checked:bg-app-bg" />
                    </Button>
                  )}
                </Field>

                <Field
                  label="Progression Snapshot Interval"
                  description="Sample snapshot every N emitted data points (default: 20, range: 5 – 200)"
                  className="flex items-center justify-between gap-3 border-t border-app-border-subtle pt-2.5"
                >
                  {(controlProps) => (
                    <div className="flex shrink-0 items-center gap-1.5">
                      <Input
                        {...controlProps}
                        type="number"
                        min={5}
                        max={200}
                        step={5}
                        value={confidenceProgressionInterval}
                        onChange={(e) => setConfidenceProgressionInterval(Number(e.target.value))}
                        className="h-7 w-16 rounded-control border border-app-control-border bg-app-surface px-2 text-right text-small u-num text-app-heading"
                      />
                      <span className="text-fine text-app-muted">pts</span>
                    </div>
                  )}
                </Field>
              </div>
            </section>

            {/* Connected Subsystems */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 space-y-2">
              <div className="flex items-center justify-between pb-2 border-b border-app-border-subtle">
                <span className="text-body font-semibold text-app-heading">
                  Connected Subsystems
                </span>
                <span className="text-fine font-mono text-app-muted">
                  {APP_CONFIG.version} · Theory Graph Workbench
                </span>
              </div>

              <div className="divide-y divide-app-border-subtle">
                <div className="py-2.5 flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <HardDrive className="w-4 h-4 text-app-muted" />
                    <div>
                      <span className="font-medium text-app-heading text-small block">
                        Artifacts Store
                      </span>
                      <span className="text-fine text-app-muted block">
                        Local disk cache &amp; parquet storage
                      </span>
                    </div>
                  </div>
                  <span
                    className={`text-fine font-medium ${
                      capabilities?.artifacts
                        ? "text-emerald-600 dark:text-emerald-400"
                        : "text-rose-600 dark:text-rose-400"
                    }`}
                  >
                    {capabilities?.artifacts ? "Online" : "Offline"}
                  </span>
                </div>

                <div className="py-2.5 flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <Database className="w-4 h-4 text-app-muted" />
                    <div>
                      <span className="font-medium text-app-heading text-small block">
                        Neo4j Graph Store
                      </span>
                      <span className="text-fine text-app-muted block">
                        Property graph database backend
                      </span>
                    </div>
                  </div>
                  <span
                    className={`text-fine font-medium ${
                      capabilities?.neo4j
                        ? "text-emerald-600 dark:text-emerald-400"
                        : "text-app-muted"
                    }`}
                  >
                    {capabilities?.neo4j ? "Connected" : "Standby"}
                  </span>
                </div>

                <div className="py-2.5 flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <Cpu className="w-4 h-4 text-app-muted" />
                    <div>
                      <span className="font-medium text-app-heading text-small block">
                        Pipeline Engine
                      </span>
                      <span className="text-fine text-app-muted block">
                        8-phase runner &amp; model router
                      </span>
                    </div>
                  </div>
                  <span
                    className={`text-fine font-medium ${
                      capabilities?.execution !== false
                        ? "text-emerald-600 dark:text-emerald-400"
                        : "text-app-muted"
                    }`}
                  >
                    {capabilities?.execution !== false ? "Ready" : "Standby"}
                  </span>
                </div>
              </div>
            </section>
          </div>
        )}

        {tab === "graph" && (
          <div className="p-6 max-w-3xl mx-auto space-y-6 overflow-y-auto h-full">
            <div className="flex items-start justify-between gap-4">
              <div>
                <h1 className="text-heading font-semibold text-app-heading">
                  Graph Canvas Design
                </h1>
                <p className="text-small text-app-muted mt-1">
                  Physics parameters, ontological separation, and relationship edge styling.
                </p>
              </div>
              <Button
                variant="ghost"
                onClick={resetGraphSettings}
                title="Reset all graph visualization settings to research defaults"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Reset Defaults</span>
              </Button>
            </div>

            {/* 1. Force Layout & Edge Distances */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 space-y-2">
              <div className="pb-2 border-b border-app-border-subtle">
                <span className="text-body font-semibold text-app-heading">
                  1. Force Layout &amp; Edge Distances
                </span>
              </div>
              <div className="divide-y divide-app-border-subtle">
                <Field
                  label="Link Distance"
                  description="Spring base length"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7 space-y-1">
                      <div className="flex justify-between text-fine u-num">
                        <span className="text-app-muted">40px</span>
                        <span className="font-bold text-app-heading">{graphSettings.linkDistance}px</span>
                        <span className="text-app-muted">300px</span>
                      </div>
                      <Input
                        {...controlProps}
                        type="range"
                        min={40}
                        max={300}
                        step={5}
                        value={graphSettings.linkDistance}
                        onChange={(e) => updateGraphSettings({ linkDistance: Number(e.target.value) })}
                        className="h-3 w-full cursor-pointer rounded-control"
                      />
                    </div>
                  )}
                </Field>

                <Field
                  label="Repulsion Strength"
                  description="Dispersive force"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7 space-y-1">
                      <div className="flex justify-between text-fine u-num">
                        <span className="text-app-muted">-500</span>
                        <span className="font-bold text-app-heading">{graphSettings.nodeRepulsion}</span>
                        <span className="text-app-muted">-30</span>
                      </div>
                      <Input
                        {...controlProps}
                        type="range"
                        min={-500}
                        max={-30}
                        step={10}
                        value={graphSettings.nodeRepulsion}
                        onChange={(e) => updateGraphSettings({ nodeRepulsion: Number(e.target.value) })}
                        className="h-3 w-full cursor-pointer rounded-control"
                      />
                    </div>
                  )}
                </Field>

                <Field
                  label="Layer Spacing"
                  description="Dagre rank separation"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7 space-y-1">
                      <div className="flex justify-between text-fine u-num">
                        <span className="text-app-muted">30px</span>
                        <span className="font-bold text-app-heading">{graphSettings.hierarchicalRankSep}px</span>
                        <span className="text-app-muted">250px</span>
                      </div>
                      <Input
                        {...controlProps}
                        type="range"
                        min={30}
                        max={250}
                        step={5}
                        value={graphSettings.hierarchicalRankSep}
                        onChange={(e) =>
                          updateGraphSettings({ hierarchicalRankSep: Number(e.target.value) })
                        }
                        className="h-3 w-full cursor-pointer rounded-control"
                      />
                    </div>
                  )}
                </Field>

                <Field
                  label="Live Animation"
                  description="Interactive tick updates"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7">
                      <Input
                        {...controlProps}
                        type="checkbox"
                        checked={graphSettings.forceLayoutAnimated}
                        onChange={(e) => updateGraphSettings({ forceLayoutAnimated: e.target.checked })}
                        className="cursor-pointer"
                      />
                    </div>
                  )}
                </Field>

                <Field
                  label="Simulation Steps"
                  description="Ticks before settle"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7 space-y-1">
                      <div className="flex justify-between text-fine u-num">
                        <span className="text-app-muted">30</span>
                        <span className="font-bold text-app-heading">{graphSettings.forceIterations}</span>
                        <span className="text-app-muted">200</span>
                      </div>
                      <Input
                        {...controlProps}
                        type="range"
                        min={30}
                        max={200}
                        step={5}
                        value={graphSettings.forceIterations}
                        onChange={(e) => updateGraphSettings({ forceIterations: Number(e.target.value) })}
                        className="h-3 w-full cursor-pointer rounded-control"
                      />
                    </div>
                  )}
                </Field>
              </div>
            </section>

            {/* 2. Node Appearance & Typography */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 space-y-2">
              <div className="pb-2 border-b border-app-border-subtle">
                <span className="text-body font-semibold text-app-heading">
                  2. Node Appearance &amp; Typography
                </span>
              </div>
              <div className="divide-y divide-app-border-subtle">
                <Field
                  label="Diameter Scale"
                  description="Uniform node scaling"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7 space-y-1">
                      <div className="flex justify-between text-fine u-num">
                        <span className="text-app-muted">0.6x</span>
                        <span className="font-bold text-app-heading">
                          {graphSettings.nodeSizeMultiplier.toFixed(1)}x
                        </span>
                        <span className="text-app-muted">2.0x</span>
                      </div>
                      <Input
                        {...controlProps}
                        type="range"
                        min={0.6}
                        max={2.0}
                        step={0.1}
                        value={graphSettings.nodeSizeMultiplier}
                        onChange={(e) =>
                          updateGraphSettings({ nodeSizeMultiplier: Number(e.target.value) })
                        }
                        className="h-3 w-full cursor-pointer rounded-control"
                      />
                    </div>
                  )}
                </Field>

                <Field
                  label="Truncation"
                  description="Max characters"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7 space-y-1">
                      <div className="flex justify-between text-fine u-num">
                        <span className="text-app-muted">10</span>
                        <span className="font-bold text-app-heading">{graphSettings.labelMaxLength}</span>
                        <span className="text-app-muted">60</span>
                      </div>
                      <Input
                        {...controlProps}
                        type="range"
                        min={10}
                        max={60}
                        step={2}
                        value={graphSettings.labelMaxLength}
                        onChange={(e) => updateGraphSettings({ labelMaxLength: Number(e.target.value) })}
                        className="h-3 w-full cursor-pointer rounded-control"
                      />
                    </div>
                  )}
                </Field>

                <Field
                  label="Font Size"
                  description="Node text size"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7 space-y-1">
                      <div className="flex justify-between text-fine u-num">
                        <span className="text-app-muted">8px</span>
                        <span className="font-bold text-app-heading">{graphSettings.labelFontSize}px</span>
                        <span className="text-app-muted">16px</span>
                      </div>
                      <Input
                        {...controlProps}
                        type="range"
                        min={8}
                        max={16}
                        step={1}
                        value={graphSettings.labelFontSize}
                        onChange={(e) => updateGraphSettings({ labelFontSize: Number(e.target.value) })}
                        className="h-3 w-full cursor-pointer rounded-control"
                      />
                    </div>
                  )}
                </Field>

                <Field
                  label="Adaptive Occlusion"
                  description="Hide dense overlaps"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7">
                      <Input
                        {...controlProps}
                        type="checkbox"
                        checked={graphSettings.autoAdaptLabels}
                        onChange={(e) => updateGraphSettings({ autoAdaptLabels: e.target.checked })}
                        className="cursor-pointer"
                      />
                    </div>
                  )}
                </Field>
              </div>
            </section>

            {/* 3. Relationship & Edge Styling */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 space-y-2">
              <div className="pb-2 border-b border-app-border-subtle">
                <span className="text-body font-semibold text-app-heading">
                  3. Relationship &amp; Edge Styling
                </span>
              </div>
              <div className="divide-y divide-app-border-subtle">
                <Field
                  label="Stroke Width"
                  description="Line thickness scale"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7 space-y-1">
                      <div className="flex justify-between text-fine u-num">
                        <span className="text-app-muted">0.5x</span>
                        <span className="font-bold text-app-heading">
                          {graphSettings.edgeThicknessMultiplier.toFixed(2)}x
                        </span>
                        <span className="text-app-muted">3.0x</span>
                      </div>
                      <Input
                        {...controlProps}
                        type="range"
                        min={0.5}
                        max={3.0}
                        step={0.25}
                        value={graphSettings.edgeThicknessMultiplier}
                        onChange={(e) =>
                          updateGraphSettings({ edgeThicknessMultiplier: Number(e.target.value) })
                        }
                        className="h-3 w-full cursor-pointer rounded-control"
                      />
                    </div>
                  )}
                </Field>

                <Field
                  label="Predicate Labels"
                  description="Display edge types"
                  className="grid grid-cols-12 items-center gap-3 py-2.5"
                  labelClassName="col-span-5 text-right font-sans"
                >
                  {(controlProps) => (
                    <div className="col-span-7">
                      <Input
                        {...controlProps}
                        type="checkbox"
                        checked={graphSettings.showEdgeLabels}
                        onChange={(e) => updateGraphSettings({ showEdgeLabels: e.target.checked })}
                        className="cursor-pointer"
                      />
                    </div>
                  )}
                </Field>
              </div>
            </section>
          </div>
        )}

        {tab === "connections" && (
          <div className="p-6 max-w-3xl mx-auto space-y-6 overflow-y-auto h-full">
            <div>
              <h1 className="text-heading font-semibold text-app-heading">
                Connections &amp; Telemetry
              </h1>
              <p className="text-small text-app-muted mt-1">
                Configure active graph data source, Neo4j credentials, and Langfuse observability.
              </p>
            </div>

            {/* Active Data Source */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 space-y-3">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <HardDrive className="w-4 h-4 text-app-heading" />
                  <span className="text-small font-semibold text-app-heading">
                    Active Data Source
                  </span>
                </div>
                <div className="inline-flex items-center p-0.5 rounded-control bg-app-bg border border-app-border gap-0.5">
                  <button
                    type="button"
                    disabled={isRunActive}
                    onClick={() => !isRunActive && setActiveDataSource("artifacts")}
                    className={`px-2.5 py-1 rounded text-fine font-medium cursor-pointer disabled:opacity-50 ${
                      activeDataSource === "artifacts"
                        ? "bg-app-subtle text-app-heading border border-app-border"
                        : "text-app-muted hover:text-app-heading"
                    }`}
                  >
                    Artifacts (Offline)
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      if (capabilities?.neo4j) {
                        setActiveDataSource("neo4j");
                      } else {
                        setIsCredsOpen(true);
                      }
                    }}
                    className={`px-2.5 py-1 rounded text-fine font-medium cursor-pointer ${
                      activeDataSource === "neo4j"
                        ? "bg-app-subtle text-app-heading border border-app-border"
                        : "text-app-muted hover:text-app-heading"
                    }`}
                  >
                    Neo4j Live
                  </button>
                </div>
              </div>
              <p className="text-fine text-app-muted">
                Artifact store reads local JSON-LD / Parquet snapshots; Neo4j Live queries the configured graph database directly.
              </p>
            </section>

            {/* Neo4j Connection & Credentials */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 flex items-center justify-between gap-4">
              <div className="space-y-1 min-w-0">
                <div className="flex items-center gap-2">
                  <Key className="w-4 h-4 text-app-heading shrink-0" />
                  <span className="text-small font-semibold text-app-heading">
                    Neo4j Connection &amp; Credentials
                  </span>
                  <span
                    className={`text-fine px-1.5 py-0.5 rounded font-mono ${
                      capabilities?.neo4j
                        ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                        : "bg-amber-500/10 text-amber-600 dark:text-amber-400"
                    }`}
                  >
                    {capabilities?.neo4j ? "Connected" : "Offline"}
                  </span>
                </div>
                <p className="text-fine text-app-muted font-mono truncate">
                  {activeCreds?.url || "bolt://localhost:7687"} · db: {activeCreds?.database || "neo4j"}
                </p>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {capabilities?.neo4j && (
                  <button
                    type="button"
                    onClick={async () => {
                      await api.disconnectNeo4j();
                      setActiveDataSource("artifacts");
                      await fetchCapabilities();
                    }}
                    className="px-2.5 py-1.5 rounded-control border border-red-500/20 bg-red-500/5 hover:bg-red-500/10 text-small font-medium text-red-500 cursor-pointer"
                  >
                    Disconnect
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => setIsCredsOpen(true)}
                  className="px-3 py-1.5 rounded-control border border-app-border bg-app-bg hover:bg-app-subtle text-small font-medium text-app-heading cursor-pointer"
                >
                  Configure Neo4j
                </button>
              </div>
            </section>

            {/* Langfuse Observability & Telemetry (Inline, Per-Card State) */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 space-y-4">
              <div className="flex items-center justify-between pb-2 border-b border-app-border-subtle gap-3">
                <div className="flex items-center gap-2">
                  <Activity className="w-4 h-4 text-app-heading" />
                  <span className="text-small font-semibold text-app-heading">
                    Langfuse Observability &amp; Telemetry
                  </span>
                  <span className={`text-fine px-1.5 py-0.5 rounded font-mono ${langfuseBadge.tone}`}>
                    {langfuseBadge.label}
                  </span>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => void fetchLangfuseStatus()}
                    disabled={isTesting}
                    className="h-7 px-2.5 inline-flex items-center gap-1 rounded-control border border-app-border bg-app-bg hover:bg-app-subtle text-fine text-app-muted hover:text-app-heading transition-colors cursor-pointer disabled:opacity-50"
                    title="Reload configuration from .env file"
                  >
                    <RefreshCw className={`w-3 h-3 ${isTesting ? "animate-spin" : ""}`} />
                    <span>Reload .env</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void testConnection()}
                    disabled={isTesting}
                    className="h-7 px-2.5 inline-flex items-center gap-1 rounded-control bg-app-heading text-app-bg hover:opacity-90 text-fine font-medium transition-opacity cursor-pointer disabled:opacity-50"
                    title="Test connection against Langfuse host"
                  >
                    <Activity className="w-3 h-3" />
                    <span>{isTesting ? "Testing..." : "Test Connection"}</span>
                  </button>
                </div>
              </div>

              <p className="text-fine text-app-muted leading-relaxed">
                Langfuse captures multi-phase LLM trace spans, token counts, and cost telemetry. Browser-entered overrides are stored in localStorage for local development and do not invalidate cached artifacts.
              </p>

              {testFeedback && (
                <div
                  className={`p-2.5 rounded-control text-fine flex items-center gap-2 border ${
                    testFeedback.success
                      ? "bg-emerald-500/10 border-emerald-500/30 text-emerald-600 dark:text-emerald-400"
                      : "bg-red-500/10 border-red-500/30 text-red-600 dark:text-red-400"
                  }`}
                >
                  {testFeedback.success ? (
                    <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                  ) : (
                    <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                  )}
                  <span>{testFeedback.message}</span>
                </div>
              )}

              <div className="space-y-3">
                <div className="space-y-1">
                  <label className="block text-fine font-medium text-app-heading">
                    Langfuse Host URL
                  </label>
                  <Input
                    type="text"
                    value={langfuseHost}
                    onChange={(e) => setLangfuseHost(e.target.value)}
                    placeholder="http://localhost:3000"
                    className="w-full h-8 px-2.5 rounded-control bg-app-bg text-app-heading border border-app-border text-small font-mono"
                  />
                  <span className="text-fine text-app-muted block">
                    Self-hosted server address or cloud endpoint (e.g. https://cloud.langfuse.com)
                  </span>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div className="space-y-1">
                    <label className="block text-fine font-medium text-app-heading">
                      Public API Key <span className="font-mono text-app-muted">(LANGFUSE_PUBLIC_KEY)</span>
                    </label>
                    <Input
                      type="text"
                      value={langfusePublicKey}
                      onChange={(e) => setLangfusePublicKey(e.target.value)}
                      placeholder={langfuseStatus?.public_key_preview || "pk-lf-..."}
                      className="w-full h-8 px-2.5 rounded-control bg-app-bg text-app-heading border border-app-border text-small font-mono"
                    />
                  </div>

                  <div className="space-y-1">
                    <div className="flex items-center justify-between">
                      <label className="text-fine font-medium text-app-heading">
                        Secret API Key <span className="font-mono text-app-muted">(LANGFUSE_SECRET_KEY)</span>
                      </label>
                      <button
                        type="button"
                        onClick={() => setShowSecretKey(!showSecretKey)}
                        className="flex items-center gap-1 text-fine text-app-muted hover:text-app-heading cursor-pointer"
                      >
                        {showSecretKey ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                        <span>{showSecretKey ? "Hide" : "Show"}</span>
                      </button>
                    </div>
                    <Input
                      type={showSecretKey ? "text" : "password"}
                      value={langfuseSecretKey}
                      onChange={(e) => setLangfuseSecretKey(e.target.value)}
                      placeholder={
                        langfuseStatus?.has_secret_key
                          ? "•••••••••••••••• (prepopulated from .env)"
                          : "sk-lf-..."
                      }
                      className="w-full h-8 px-2.5 rounded-control bg-app-bg text-app-heading border border-app-border text-small font-mono"
                    />
                  </div>
                </div>
              </div>
            </section>
          </div>
        )}

        {tab === "governance" && (
          <div className="p-6 max-w-3xl mx-auto space-y-6 overflow-y-auto h-full">
            <div>
              <h1 className="text-heading font-semibold text-app-heading">
                Pipeline &amp; Prompt Governance
              </h1>
              <p className="text-small text-app-muted mt-1">
                Prompt resolution policies and live execution polling cadence.
              </p>
            </div>

            {/* Prompt Governance Source of Truth */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 space-y-3">
              <div className="pb-2 border-b border-app-border-subtle">
                <h2 className="text-body font-semibold text-app-heading">
                  Prompt Governance Source of Truth
                </h2>
              </div>
              <p className="text-fine text-app-muted leading-relaxed">
                Define whether computational stages resolve static built-in templates from code or fetch versioned prompt releases from the remote Langfuse prompt registry.
              </p>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                <label
                  className={`flex items-start gap-2.5 p-3 rounded-panel border cursor-pointer select-none transition-colors ${
                    promptProvider === "default"
                      ? "bg-app-subtle border-app-border"
                      : "bg-app-bg border-app-border-subtle hover:bg-app-subtle/50"
                  }`}
                >
                  <Input
                    type="radio"
                    name={promptGroup}
                    value="default"
                    checked={promptProvider === "default"}
                    onChange={() => setPromptProvider("default")}
                    className="mt-0.5 cursor-pointer"
                  />
                  <div>
                    <span className="font-medium text-app-heading text-small block">
                      Built-in Default
                    </span>
                    <span className="text-fine text-app-muted block">
                      Locally editable templates in repository
                    </span>
                  </div>
                </label>

                <label
                  className={`flex items-start gap-2.5 p-3 rounded-panel border cursor-pointer select-none transition-colors ${
                    promptProvider === "langfuse"
                      ? "bg-app-subtle border-app-border"
                      : "bg-app-bg border-app-border-subtle hover:bg-app-subtle/50"
                  }`}
                >
                  <Input
                    type="radio"
                    name={promptGroup}
                    value="langfuse"
                    checked={promptProvider === "langfuse"}
                    onChange={() => setPromptProvider("langfuse")}
                    className="mt-0.5 cursor-pointer"
                  />
                  <div>
                    <span className="font-medium text-app-heading text-small block">
                      Langfuse Managed
                    </span>
                    <span className="text-fine text-app-muted block">
                      Versioned releases from remote registry
                    </span>
                  </div>
                </label>
              </div>

              {promptProvider === "langfuse" && (
                <div className="p-3 rounded-panel bg-app-bg border border-app-border space-y-1.5">
                  <label className="block text-fine font-medium text-app-heading">
                    Release Label / Version Tag
                  </label>
                  <Input
                    type="text"
                    value={promptLabel}
                    onChange={(e) => setPromptLabel(e.target.value)}
                    placeholder="production"
                    className="w-56 h-8 px-2.5 rounded-control bg-app-surface text-app-heading border border-app-border text-small font-mono"
                  />
                  <span className="text-fine text-app-muted block">
                    Stages will dynamically bind prompts marked with this label (e.g. <code>production</code> or <code>staging</code>).
                  </span>
                </div>
              )}
            </section>

            {/* Telemetry & Live Execution Refresh */}
            <section className="rounded-panel border border-app-border bg-app-surface p-4 space-y-3">
              <div className="pb-2 border-b border-app-border-subtle">
                <h2 className="text-body font-semibold text-app-heading">
                  Live Execution Refresh
                </h2>
              </div>
              <p className="text-fine text-app-muted leading-relaxed">
                Configure how frequently the stage detail view polls on-disk artifact yields and structural statistics while a pipeline execution run is active.
              </p>

              <div className="p-3 rounded-panel bg-app-bg border border-app-border flex items-center justify-between gap-3">
                <div>
                  <label className="text-small font-medium text-app-heading block">
                    Stage Detail Refresh Interval
                  </label>
                  <span className="text-fine text-app-muted block">
                    Interval in seconds (default: 30s, range: 5s – 300s)
                  </span>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <Input
                    type="number"
                    min={5}
                    max={300}
                    value={stageRefreshIntervalSeconds}
                    onChange={(e) => setStageRefreshIntervalSeconds(Number(e.target.value))}
                    className="w-20 h-8 px-2 text-right rounded-control bg-app-surface text-app-heading border border-app-border text-small font-mono u-num"
                  />
                  <span className="text-fine text-app-muted font-mono">sec</span>
                </div>
              </div>
            </section>
          </div>
        )}

        {(tab === "models" || tab === "decision") && (
          <EngineSettingsPage mode="settings" hideLeftRail={true} />
        )}

        {tab === "cypher" && (
          <div className="p-3 h-full">
            <React.Suspense
              fallback={
                <div className="flex items-center justify-center h-full text-xs text-app-muted">
                  Loading Cypher Console...
                </div>
              }
            >
              <CypherConsole neo4jAvailable={capabilities?.neo4j || false} />
            </React.Suspense>
          </div>
        )}
      </div>

      {isCredsOpen && (
        <RunCredentialsModal
          isOpen={isCredsOpen}
          onClose={() => setIsCredsOpen(false)}
          runId={selectedRunDetail?.run_id}
        />
      )}
    </div>
  );
};
