import React, {useId, useState} from "react";
import {ThemePreference, useThemeStore} from "../store/themeStore";
import {useRunsStore} from "../store/runsStore";
import {useGraphSettingsStore} from "../store/graphSettingsStore";
import {useProjectSettingsStore} from "../store/projectSettingsStore";
import {
    BarChart3,
    Check,
    Cpu,
    Database,
    HardDrive,
    Laptop,
    Moon,
    Network,
    RotateCcw,
    SlidersHorizontal,
    Sun,
} from "lucide-react";
import {APP_CONFIG} from "@/config/app.ts";
import {Button} from "@/ui/Button";
import {Dialog, DialogClose} from "@/ui/Dialog";
import {Field, Input} from "@/ui/Field";

interface StudioSettingsModalProps {
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  returnFocusRef: React.RefObject<HTMLElement>;
}

export const StudioSettingsModal: React.FC<StudioSettingsModalProps> = ({
  isOpen,
  onOpenChange,
  returnFocusRef,
}) => {
  const [activeTab, setActiveTab] = useState<"general" | "graph">("general");
  const themeGroup = useId();
  const { themePreference, setThemePreference, theme } = useThemeStore();
  const { capabilities } = useRunsStore();
  const { settings, updateSettings, resetSettings } = useGraphSettingsStore();
  const {
    advancedVisualizations,
    setAdvancedVisualizations,
    confidenceProgressionInterval,
    setConfidenceProgressionInterval,
  } = useProjectSettingsStore();

  const themeOptions: {
    id: ThemePreference;
    label: string;
    description: string;
    icon: React.ReactNode;
  }[] = [
    {
      id: "dark",
      label: "Dark Mode",
      description: "Deep contrast canvas for focused research",
      icon: <Moon className="w-4 h-4 text-app-muted group-hover:text-app-heading" />,
    },
    {
      id: "light",
      label: "Light Mode",
      description: "Clean paper-like white canvas for daylight use",
      icon: <Sun className="w-4 h-4 text-app-muted group-hover:text-app-heading" />,
    },
    {
      id: "system",
      label: "System",
      description: "Synchronizes with operating system scheme",
      icon: <Laptop className="w-4 h-4 text-app-muted group-hover:text-app-heading" />,
    },
  ];

  return (
    <Dialog
      open={isOpen}
      onOpenChange={onOpenChange}
      returnFocusRef={returnFocusRef}
      title="Studio Preferences"
      description="Personalize workbench appearance & graph physics"
      icon={<SlidersHorizontal className="size-4 text-app-heading" aria-hidden="true" />}
    >
        <div
          role="group"
          aria-label="Preferences sections"
          className="flex shrink-0 flex-wrap gap-2 border-b border-app-border px-5 py-1.5"
        >
          <Button
            variant="ghost"
            aria-pressed={activeTab === "general"}
            onClick={() => setActiveTab("general")}
          >
            <SlidersHorizontal className="size-3.5" aria-hidden="true" />
            <span>General & Subsystems</span>
          </Button>
          <Button
            variant="ghost"
            aria-pressed={activeTab === "graph"}
            onClick={() => setActiveTab("graph")}
          >
            <Network className="size-3.5" aria-hidden="true" />
            <span>Graph Canvas Design</span>
          </Button>
        </div>

        {/* Modal Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs select-text">
          {activeTab === "general" ? (
            <>
              {/* Section: Appearance / Theme */}
              <div className="space-y-2">
                <div className="pb-1 border-b border-app-border flex items-center justify-between">
                  <span className="text-xs font-semibold text-app-heading">
                    Appearance & Theme
                  </span>
                  <span className="font-mono text-[10px] text-app-muted">
                    Active: {theme}
                  </span>
                </div>

                <fieldset className="divide-y divide-app-border-subtle">
                  <legend className="sr-only">Theme preference</legend>
                  {themeOptions.map((opt) => {
                    const isSelected = themePreference === opt.id;

                    return (
                      <label
                        key={opt.id}
                        className="group flex cursor-pointer items-center justify-between gap-2 rounded-cell px-2 py-2 hover:bg-app-subtle"
                      >
                        <span className="flex items-center gap-2">
                          <Input
                            type="radio"
                            name={themeGroup}
                            checked={isSelected}
                            onChange={() => setThemePreference(opt.id)}
                          />
                          <span aria-hidden="true" className="p-1 text-app-muted group-hover:text-app-heading">
                            {opt.icon}
                          </span>
                          <span>
                            <span className="font-medium text-app-heading text-xs block">
                              {opt.label}
                            </span>
                            <span className="text-[11px] text-app-muted block">
                              {opt.description}
                            </span>
                          </span>
                        </span>

                        {isSelected && (
                          <span aria-hidden="true" className="flex items-center gap-1 text-[11px] font-mono text-app-heading font-medium">
                            <Check className="w-3.5 h-3.5" />
                            <span>Active</span>
                          </span>
                        )}
                      </label>
                    );
                  })}
                </fieldset>
              </div>

              {/* Section: Subsystems & Capability Status */}
              <div className="space-y-2 pt-2 border-t border-app-border-subtle">
                <div className="pb-1 border-b border-app-border">
                  <span className="text-xs font-semibold text-app-heading">
                    Connected Subsystems
                  </span>
                </div>

                <div className="divide-y divide-app-border-subtle">
                  {/* Artifacts */}
                  <div className="py-2 flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <HardDrive className="w-3.5 h-3.5 text-app-muted" />
                      <div>
                        <span className="font-medium text-app-heading text-xs block">
                          Artifacts Store
                        </span>
                        <span className="text-[10px] text-app-muted font-mono block">
                          Local disk cache & parquet storage
                        </span>
                      </div>
                    </div>
                    <span
                      className={`font-mono text-[10px] font-medium ${
                        capabilities?.artifacts
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-rose-600 dark:text-rose-400"
                      }`}
                    >
                      {capabilities?.artifacts ? "Online" : "Offline"}
                    </span>
                  </div>

                  {/* Neo4j */}
                  <div className="py-2 flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <Database className="w-3.5 h-3.5 text-app-muted" />
                      <div>
                        <span className="font-medium text-app-heading text-xs block">
                          Neo4j Graph Store
                        </span>
                        <span className="text-[10px] text-app-muted font-mono block">
                          Property graph database backend
                        </span>
                      </div>
                    </div>
                    <span
                      className={`font-mono text-[10px] font-medium ${
                        capabilities?.neo4j
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-app-muted"
                      }`}
                    >
                      {capabilities?.neo4j ? "Connected" : "Standby"}
                    </span>
                  </div>

                  {/* Execution Engine */}
                  <div className="py-2 flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <Cpu className="w-3.5 h-3.5 text-app-muted" />
                      <div>
                        <span className="font-medium text-app-heading text-xs block">
                          Pipeline Engine
                        </span>
                        <span className="text-[10px] text-app-muted font-mono block">
                          8-phase runner & model router
                        </span>
                      </div>
                    </div>
                    <span
                      className={`font-mono text-[10px] font-medium ${
                        capabilities?.execution !== false
                          ? "text-emerald-600 dark:text-emerald-400"
                          : "text-app-muted"
                      }`}
                    >
                      {capabilities?.execution !== false ? "Ready" : "Standby"}
                    </span>
                  </div>
                </div>
              </div>

              {/* Section: Advanced Visualizations & Progression Replay */}
              <div className="space-y-2">
                <div className="pb-1 border-b border-app-border flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <BarChart3 className="w-3.5 h-3.5 text-app-muted" />
                    <span className="text-xs font-semibold text-app-heading">
                      Advanced Visualizations & Progression
                    </span>
                  </div>
                  <span className="text-[9px] font-mono uppercase px-1.5 py-0.5 rounded-cell bg-app-subtle text-app-muted border border-app-border">
                    Analytics
                  </span>
                </div>
                <p className="text-[11px] text-app-muted leading-relaxed">
                  Enables progression replayer controls for completed stages and configures data point snapshot granularity.
                </p>

                <div className="space-y-3 rounded-panel border border-app-border bg-app-bg p-3">
                  <Field
                    label="Advanced Visualizations"
                    description="Enable confidence progression replay scrubber on finished phases"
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
                    description="Sample snapshot every N data points (default: 20)"
                    className="flex items-center justify-between gap-3 border-t border-app-border-subtle pt-2"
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
                          className="h-7 w-16 rounded-control border border-app-control-border bg-app-surface px-2 text-right font-mono text-xs text-app-heading"
                        />
                        <span className="font-mono text-xs text-app-muted">pts</span>
                      </div>
                    )}
                  </Field>
                </div>
              </div>

              {/* Section: Workbench Architecture Summary */}
              <div className="py-2 border-l border-app-border pl-3 space-y-1">
                <span className="font-medium text-app-heading text-xs block">
                  Episteme Studio — Theory Graph Workbench
                </span>
                <p className="text-app-muted text-[11px] leading-relaxed">
                  Constructs epistemic theory graphs from scientific literature using argument mining and relation learning. Preferences are persisted locally in browser storage.
                </p>
              </div>
            </>
          ) : (
            <>
              {/* Tab: Graph Canvas Design Header */}
              <div className="flex items-center justify-between pb-1 border-b border-app-border">
                <div>
                  <h3 className="text-xs font-semibold text-app-heading">
                    Graph Layout & Visuals
                  </h3>
                  <p className="text-[11px] text-app-muted">
                    Physics parameters, ontological separation, and relationship edge styling
                  </p>
                </div>
                <Button
                  variant="ghost"
                  onClick={resetSettings}
                  title="Reset all graph visualization settings to research defaults"
                >
                  <RotateCcw className="w-3 h-3" />
                  <span>Reset Defaults</span>
                </Button>
              </div>

              {/* Group 1: Layout & Distances */}
              <div className="space-y-2">
                <div className="pb-1 border-b border-app-border-subtle">
                  <span className="text-xs font-semibold text-app-heading">
                    1. Force Layout & Edge Distances
                  </span>
                </div>

                <div className="divide-y divide-app-border-subtle font-mono text-[11px]">
                  {/* Link Distance */}
                  <Field
                    label="Link Distance"
                    description="Spring base length"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7 space-y-1">
                        <div className="flex justify-between text-[10px]">
                          <span className="text-app-muted">40px</span>
                          <span className="font-bold text-app-heading tabular-nums">{settings.linkDistance}px</span>
                          <span className="text-app-muted">300px</span>
                        </div>
                        <Input
                          {...controlProps}
                          type="range"
                          min={40}
                          max={300}
                          step={5}
                          value={settings.linkDistance}
                          onChange={(e) => updateSettings({ linkDistance: Number(e.target.value) })}
                          className="h-3 w-full cursor-pointer rounded-control"
                        />
                      </div>
                    )}
                  </Field>

                  {/* Node Repulsion */}
                  <Field
                    label="Repulsion Strength"
                    description="Dispersive force"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7 space-y-1">
                        <div className="flex justify-between text-[10px]">
                          <span className="text-app-muted">-500</span>
                          <span className="font-bold text-app-heading tabular-nums">{settings.nodeRepulsion}</span>
                          <span className="text-app-muted">-30</span>
                        </div>
                        <Input
                          {...controlProps}
                          type="range"
                          min={-500}
                          max={-30}
                          step={10}
                          value={settings.nodeRepulsion}
                          onChange={(e) => updateSettings({ nodeRepulsion: Number(e.target.value) })}
                          className="h-3 w-full cursor-pointer rounded-control"
                        />
                      </div>
                    )}
                  </Field>

                  {/* Hierarchical Rank Separation */}
                  <Field
                    label="Layer Spacing"
                    description="Dagre rank separation"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7 space-y-1">
                        <div className="flex justify-between text-[10px]">
                          <span className="text-app-muted">30px</span>
                          <span className="font-bold text-app-heading tabular-nums">{settings.hierarchicalRankSep}px</span>
                          <span className="text-app-muted">250px</span>
                        </div>
                        <Input
                          {...controlProps}
                          type="range"
                          min={30}
                          max={250}
                          step={5}
                          value={settings.hierarchicalRankSep}
                          onChange={(e) => updateSettings({ hierarchicalRankSep: Number(e.target.value) })}
                          className="h-3 w-full cursor-pointer rounded-control"
                        />
                      </div>
                    )}
                  </Field>

                  {/* Live Physics Animation */}
                  <Field
                    label="Live Animation"
                    description="Interactive tick updates"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7">
                        <Input
                          {...controlProps}
                          type="checkbox"
                          checked={settings.forceLayoutAnimated}
                          onChange={(e) => updateSettings({ forceLayoutAnimated: e.target.checked })}
                          className="cursor-pointer"
                        />
                      </div>
                    )}
                  </Field>

                  {/* Force Iterations */}
                  <Field
                    label="Simulation Steps"
                    description="Ticks before settle"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7 space-y-1">
                        <div className="flex justify-between text-[10px]">
                          <span className="text-app-muted">30</span>
                          <span className="font-bold text-app-heading tabular-nums">{settings.forceIterations}</span>
                          <span className="text-app-muted">200</span>
                        </div>
                        <Input
                          {...controlProps}
                          type="range"
                          min={30}
                          max={200}
                          step={5}
                          value={settings.forceIterations}
                          onChange={(e) => updateSettings({ forceIterations: Number(e.target.value) })}
                          className="h-3 w-full cursor-pointer rounded-control"
                        />
                      </div>
                    )}
                  </Field>
                </div>
              </div>

              {/* Group 2: Node Appearance */}
              <div className="space-y-2 pt-2 border-t border-app-border-subtle">
                <div className="pb-1 border-b border-app-border-subtle">
                  <span className="text-xs font-semibold text-app-heading">
                    2. Node Appearance & Typography
                  </span>
                </div>

                <div className="divide-y divide-app-border-subtle font-mono text-[11px]">
                  {/* Node Size Multiplier */}
                  <Field
                    label="Diameter Scale"
                    description="Uniform node scaling"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7 space-y-1">
                        <div className="flex justify-between text-[10px]">
                          <span className="text-app-muted">0.6x</span>
                          <span className="font-bold text-app-heading tabular-nums">{settings.nodeSizeMultiplier.toFixed(1)}x</span>
                          <span className="text-app-muted">2.0x</span>
                        </div>
                        <Input
                          {...controlProps}
                          type="range"
                          min={0.6}
                          max={2.0}
                          step={0.1}
                          value={settings.nodeSizeMultiplier}
                          onChange={(e) => updateSettings({ nodeSizeMultiplier: Number(e.target.value) })}
                          className="h-3 w-full cursor-pointer rounded-control"
                        />
                      </div>
                    )}
                  </Field>

                  {/* Label Max Length */}
                  <Field
                    label="Truncation"
                    description="Max characters"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7 space-y-1">
                        <div className="flex justify-between text-[10px]">
                          <span className="text-app-muted">10</span>
                          <span className="font-bold text-app-heading tabular-nums">{settings.labelMaxLength}</span>
                          <span className="text-app-muted">60</span>
                        </div>
                        <Input
                          {...controlProps}
                          type="range"
                          min={10}
                          max={60}
                          step={2}
                          value={settings.labelMaxLength}
                          onChange={(e) => updateSettings({ labelMaxLength: Number(e.target.value) })}
                          className="h-3 w-full cursor-pointer rounded-control"
                        />
                      </div>
                    )}
                  </Field>

                  {/* Label Font Size */}
                  <Field
                    label="Font Size"
                    description="Node text size"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7 space-y-1">
                        <div className="flex justify-between text-[10px]">
                          <span className="text-app-muted">8px</span>
                          <span className="font-bold text-app-heading tabular-nums">{settings.labelFontSize}px</span>
                          <span className="text-app-muted">16px</span>
                        </div>
                        <Input
                          {...controlProps}
                          type="range"
                          min={8}
                          max={16}
                          step={1}
                          value={settings.labelFontSize}
                          onChange={(e) => updateSettings({ labelFontSize: Number(e.target.value) })}
                          className="h-3 w-full cursor-pointer rounded-control"
                        />
                      </div>
                    )}
                  </Field>

                  {/* Adaptive Label Occlusion */}
                  <Field
                    label="Adaptive Occlusion"
                    description="Hide dense overlaps"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7">
                        <Input
                          {...controlProps}
                          type="checkbox"
                          checked={settings.autoAdaptLabels}
                          onChange={(e) => updateSettings({ autoAdaptLabels: e.target.checked })}
                          className="cursor-pointer"
                        />
                      </div>
                    )}
                  </Field>
                </div>
              </div>

              {/* Group 3: Edge Appearance & Labels */}
              <div className="space-y-2 pt-2 border-t border-app-border-subtle">
                <div className="pb-1 border-b border-app-border-subtle">
                  <span className="text-xs font-semibold text-app-heading">
                    3. Relationship & Edge Styling
                  </span>
                </div>

                <div className="divide-y divide-app-border-subtle font-mono text-[11px]">
                  {/* Edge Thickness */}
                  <Field
                    label="Stroke Width"
                    description="Line thickness scale"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7 space-y-1">
                        <div className="flex justify-between text-[10px]">
                          <span className="text-app-muted">0.5x</span>
                          <span className="font-bold text-app-heading tabular-nums">{settings.edgeThicknessMultiplier.toFixed(2)}x</span>
                          <span className="text-app-muted">3.0x</span>
                        </div>
                        <Input
                          {...controlProps}
                          type="range"
                          min={0.5}
                          max={3.0}
                          step={0.25}
                          value={settings.edgeThicknessMultiplier}
                          onChange={(e) => updateSettings({ edgeThicknessMultiplier: Number(e.target.value) })}
                          className="h-3 w-full cursor-pointer rounded-control"
                        />
                      </div>
                    )}
                  </Field>

                  {/* Show Edge Labels */}
                  <Field
                    label="Predicate Labels"
                    description="Display edge types"
                    className="grid grid-cols-12 items-center gap-3 py-2"
                    labelClassName="col-span-5 text-right font-sans"
                  >
                    {(controlProps) => (
                      <div className="col-span-7">
                        <Input
                          {...controlProps}
                          type="checkbox"
                          checked={settings.showEdgeLabels}
                          onChange={(e) => updateSettings({ showEdgeLabels: e.target.checked })}
                          className="cursor-pointer"
                        />
                      </div>
                    )}
                  </Field>
                </div>
              </div>
            </>
          )}
        </div>

        {/* Modal Footer */}
        <div className="px-5 py-2.5 border-t border-app-border bg-app-surface flex items-center justify-between text-[11px] text-app-muted shrink-0">
          <span className="font-mono text-[10px]">{APP_CONFIG.version} · Theory Graph Workbench</span>
          <DialogClose asChild>
            <Button variant="primary" className="px-3">Done</Button>
          </DialogClose>
        </div>
    </Dialog>
  );
};
