import React, { useEffect, useState } from "react";
import { Activity, Cpu, Database, HardDrive, Key, Sliders, Terminal } from "lucide-react";
import { useEngineSettingsStore } from "../store/engineSettingsStore";
import { useRunsStore } from "../store/runsStore";
import { useProjectSettingsStore } from "../store/projectSettingsStore";
import { useCredentialStore } from "../store/credentialStore";
import { EngineSettingsPage } from "./engine/EngineSettingsPage";
import { RunCredentialsModal } from "./RunCredentialsModal";
import type { SettingsTabParam } from "../router/searchParams";

const CypherConsole = React.lazy(() =>
  import("../console/CypherConsole").then((m) => ({ default: m.CypherConsole })),
);

export interface SettingsPageProps {
  tab?: SettingsTabParam;
  onChangeTab: (tab: SettingsTabParam) => void;
}

const SETTINGS_TABS: {
  id: SettingsTabParam;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  { id: "models", label: "Models", icon: Cpu },
  { id: "decision", label: "Decision Engine", icon: Sliders },
  { id: "cypher", label: "Cypher Console", icon: Terminal },
  { id: "connections", label: "Connections", icon: Database },
];

/**
 * Consolidated Lab Settings page (`/settings?tab=models|decision|cypher|connections`).
 */
export const SettingsPage: React.FC<SettingsPageProps> = ({
  tab = "models",
  onChangeTab,
}) => {
  const { setActiveCategory } = useEngineSettingsStore();
  const { capabilities, activeDataSource, setActiveDataSource, selectedRunDetail } =
    useRunsStore();
  const { langfuseStatus, openProjectSettings } = useProjectSettingsStore();
  const { lastUsedCredentials, getRunCredentials } = useCredentialStore();
  const [isCredsOpen, setIsCredsOpen] = useState(false);

  useEffect(() => {
    if (tab === "models" || tab === "decision") {
      setActiveCategory(tab);
    }
  }, [tab, setActiveCategory]);

  const activeCreds = selectedRunDetail?.run_id
    ? getRunCredentials(selectedRunDetail.run_id) || lastUsedCredentials
    : lastUsedCredentials;

  return (
    <div className="flex flex-col h-full w-full overflow-hidden bg-app-bg">
      <div className="h-11 px-4 border-b border-app-border bg-app-surface flex items-center justify-between shrink-0">
        <div className="flex items-center gap-1">
          {SETTINGS_TABS.map((item) => {
            const Icon = item.icon;
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onChangeTab(item.id)}
                className={`px-3 py-1.5 rounded-control text-small font-medium inline-flex items-center gap-1.5 transition-colors cursor-pointer ${
                  active
                    ? "bg-app-subtle text-app-heading border border-app-border"
                    : "text-app-muted hover:text-app-heading border border-transparent"
                }`}
              >
                <Icon className="w-3.5 h-3.5 shrink-0" />
                <span>{item.label}</span>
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

      <div className="flex-1 min-h-0 overflow-hidden">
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

        {tab === "connections" && (
          <div className="p-6 max-w-3xl mx-auto space-y-6 overflow-y-auto h-full">
            <div>
              <h1 className="text-heading font-semibold text-app-heading">
                Connections &amp; Provenance
              </h1>
              <p className="text-small text-app-muted mt-1">
                Configure active graph data source, Neo4j credentials, and telemetry integrations.
              </p>
            </div>

            <div className="rounded-lg border border-app-border bg-app-surface p-4 space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <HardDrive className="w-4 h-4 text-app-heading" />
                  <span className="text-small font-semibold text-app-heading">
                    Active Data Source
                  </span>
                </div>
                <div className="inline-flex items-center p-0.5 rounded-control bg-app-bg border border-app-border gap-0.5">
                  <button
                    type="button"
                    onClick={() => setActiveDataSource("artifacts")}
                    className={`px-2.5 py-1 rounded text-fine font-medium cursor-pointer ${
                      activeDataSource === "artifacts"
                        ? "bg-app-subtle text-app-heading border border-app-border"
                        : "text-app-muted hover:text-app-heading"
                    }`}
                  >
                    Artifacts (Offline)
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveDataSource("neo4j")}
                    disabled={!capabilities?.neo4j}
                    className={`px-2.5 py-1 rounded text-fine font-medium cursor-pointer disabled:opacity-50 ${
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
            </div>

            <div className="rounded-lg border border-app-border bg-app-surface p-4 flex items-center justify-between gap-4">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <Key className="w-4 h-4 text-app-heading" />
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
                <p className="text-fine text-app-muted font-mono">
                  {activeCreds?.url || "bolt://localhost:7687"} · db: {activeCreds?.database || "neo4j"}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setIsCredsOpen(true)}
                className="px-3 py-1.5 rounded-control border border-app-border bg-app-bg hover:bg-app-subtle text-small font-medium text-app-heading cursor-pointer shrink-0"
              >
                Configure Neo4j
              </button>
            </div>

            <div className="rounded-lg border border-app-border bg-app-surface p-4 flex items-center justify-between gap-4">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <Activity className="w-4 h-4 text-app-heading" />
                  <span className="text-small font-semibold text-app-heading">
                    Langfuse Telemetry &amp; Infrastructure
                  </span>
                  <span
                    className={`text-fine px-1.5 py-0.5 rounded font-mono ${
                      langfuseStatus?.connected
                        ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                        : "bg-app-subtle text-app-muted"
                    }`}
                  >
                    {langfuseStatus?.connected
                      ? "Connected"
                      : langfuseStatus?.configured
                        ? "Configured"
                        : "Not Configured"}
                  </span>
                </div>
                <p className="text-fine text-app-muted">
                  Configure Langfuse host, project keys, and trace observability.
                </p>
              </div>
              <button
                type="button"
                onClick={() => openProjectSettings()}
                className="px-3 py-1.5 rounded-control border border-app-border bg-app-bg hover:bg-app-subtle text-small font-medium text-app-heading cursor-pointer shrink-0"
              >
                Project Settings
              </button>
            </div>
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
