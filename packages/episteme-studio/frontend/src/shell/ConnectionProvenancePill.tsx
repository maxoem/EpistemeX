import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Check,
  ChevronDown,
  Database,
  HardDrive,
  Key,
  Laptop,
  Lock,
  Moon,
  Settings,
  Sun,
} from "lucide-react";
import { api } from "../api/client";
import type { SettingsTabParam } from "../router/searchParams";
import { useCredentialStore } from "../store/credentialStore";
import { useProjectSettingsStore } from "../store/projectSettingsStore";
import { useRunsStore } from "../store/runsStore";
import { useThemeStore } from "../store/themeStore";

interface ConnectionProvenancePillProps {
  onOpenCreds: () => void;
  onOpenSettingsTab: (tab: SettingsTabParam) => void;
}

export const ConnectionProvenancePill: React.FC<ConnectionProvenancePillProps> = ({
  onOpenCreds,
  onOpenSettingsTab,
}) => {
  const [isOpen, setIsOpen] = useState(false);
  const pillRef = useRef<HTMLDivElement>(null);
  const { themePreference, setThemePreference } = useThemeStore();

  const {
    capabilities,
    activeDataSource,
    setActiveDataSource,
    fetchCapabilities,
    selectedRunDetail,
    isStreaming,
  } = useRunsStore();

  const { langfuseStatus } = useProjectSettingsStore();
  const { lastUsedCredentials, getRunCredentials } = useCredentialStore();

  const activeCreds = useMemo(() => {
    if (selectedRunDetail?.run_id) {
      return getRunCredentials(selectedRunDetail.run_id) || lastUsedCredentials;
    }
    return lastUsedCredentials;
  }, [selectedRunDetail?.run_id, getRunCredentials, lastUsedCredentials]);

  const streamHealth = useMemo(() => {
    if (isStreaming) return "green";
    if (langfuseStatus?.connected) return "green";
    if (langfuseStatus?.configured) return "yellow";
    if (capabilities?.artifacts !== false || capabilities?.neo4j) return "green";
    return "red";
  }, [isStreaming, langfuseStatus, capabilities]);

  const condensedLabel = useMemo(() => {
    if (activeDataSource === "neo4j") {
      return activeCreds?.database || "Primary";
    }
    if (selectedRunDetail?.primary_input) {
      const parts = selectedRunDetail.primary_input.split("/");
      return parts[parts.length - 1];
    }
    return "Primary";
  }, [activeDataSource, activeCreds, selectedRunDetail]);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (pillRef.current && !pillRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    };
    if (isOpen) {
      document.addEventListener("mousedown", handleClickOutside);
    }
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [isOpen]);

  const isRunActive = selectedRunDetail?.status === "running";

  const navigateSettings = (tab: SettingsTabParam) => {
    setIsOpen(false);
    onOpenSettingsTab(tab);
  };

  return (
    <div className="relative shrink-0" ref={pillRef}>
      <button
        type="button"
        onClick={() => setIsOpen(!isOpen)}
        className={`app-control h-7 px-2 inline-flex items-center gap-2 rounded-control border border-transparent hover:border-app-border hover:bg-app-subtle/50 text-small transition-colors cursor-pointer select-none shrink-0 ${
          isOpen
            ? "bg-app-subtle border-app-border text-app-heading font-medium"
            : "text-app-muted hover:text-app-heading font-normal"
        }`}
        title={`Environment: ${condensedLabel} · Researcher (${
          streamHealth === "green" ? "Hydrated / Healthy" : streamHealth === "yellow" ? "Standby" : "Offline"
        })`}
        aria-label="Workspace Environment and Quick Menu"
      >
        <span
          className={`w-1.5 h-1.5 rounded-full shrink-0 ${
            streamHealth === "green"
              ? "bg-emerald-500"
              : streamHealth === "yellow"
                ? "bg-amber-400"
                : "bg-red-500"
          }`}
        />
        <span className="truncate max-w-[180px] font-normal text-app-text">
          <span className="font-medium text-app-heading">{condensedLabel}</span>
          <span className="mx-1 text-app-muted/50">·</span>
          <span className="text-app-muted">Researcher</span>
        </span>
        <ChevronDown
          className={`w-3.5 h-3.5 text-app-muted shrink-0 transition-transform duration-150 ${
            isOpen ? "rotate-180 text-app-heading" : ""
          }`}
          aria-hidden="true"
        />
      </button>

      {isOpen && (
        <div className="absolute right-0 top-full mt-1.5 w-72 bg-app-surface border border-app-border rounded-panel shadow-none z-50 text-small select-none overflow-hidden divide-y divide-app-border-subtle animate-in fade-in zoom-in-95 duration-100 font-sans">
          {/* Status Header */}
          <div className="px-3.5 py-2.5 space-y-1">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <span
                  className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                    streamHealth === "green"
                      ? "bg-emerald-500"
                      : streamHealth === "yellow"
                        ? "bg-amber-400"
                        : "bg-red-500"
                  }`}
                />
                <span className="font-medium text-small text-app-heading truncate">
                  {condensedLabel} <span className="text-app-muted/50 font-normal">·</span>{" "}
                  <span className="font-normal text-app-muted">Researcher</span>
                </span>
              </div>
              <span
                className={`px-2 py-0.5 rounded-full text-fine font-mono uppercase tracking-wider font-medium border ${
                  streamHealth === "green"
                    ? "bg-emerald-500/10 text-emerald-500 border-emerald-500/20"
                    : streamHealth === "yellow"
                      ? "bg-amber-400/10 text-amber-400 border-amber-400/20"
                      : "bg-red-500/10 text-red-500 border-red-500/20"
                }`}
              >
                {streamHealth === "green" ? "Hydrated" : streamHealth === "yellow" ? "Standby" : "Offline"}
              </span>
            </div>
            <div className="flex items-center justify-between text-fine text-app-muted font-mono">
              <span>{isStreaming ? "Streaming active" : "Channel OK"}</span>
              <span>
                Langfuse:{" "}
                {langfuseStatus?.connected
                  ? "Connected"
                  : langfuseStatus?.configured
                    ? "Configured"
                    : "Standby"}
              </span>
            </div>
          </div>

          {/* Quick Storage Switcher */}
          <div className="p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-fine font-medium text-app-muted uppercase tracking-wider">
                Storage
              </span>
              {isRunActive && (
                <span className="flex items-center gap-1 text-fine text-amber-500 font-mono">
                  <Lock className="w-3 h-3 shrink-0" /> Locked
                </span>
              )}
            </div>
            <div className="grid grid-cols-2 gap-1.5">
              <button
                type="button"
                disabled={isRunActive}
                onClick={() => !isRunActive && setActiveDataSource("artifacts")}
                className={`px-2.5 py-1.5 rounded-control text-left transition-colors flex items-center justify-between border ${
                  isRunActive
                    ? "opacity-40 cursor-not-allowed border-transparent bg-app-subtle/30"
                    : activeDataSource === "artifacts"
                      ? "bg-app-subtle border-app-border text-app-heading cursor-default"
                      : "border-transparent text-app-muted hover:bg-app-subtle/50 hover:text-app-heading cursor-pointer"
                }`}
              >
                <span className="flex items-center gap-1.5 text-fine font-medium">
                  <HardDrive className="w-3.5 h-3.5 shrink-0" />
                  Artifacts
                </span>
                {activeDataSource === "artifacts" && <Check className="w-3 h-3 text-app-heading" />}
              </button>

              <button
                type="button"
                onClick={() => {
                  if (capabilities?.neo4j) {
                    setActiveDataSource("neo4j");
                  } else {
                    setIsOpen(false);
                    onOpenCreds();
                  }
                }}
                className={`px-2.5 py-1.5 rounded-control text-left transition-colors flex items-center justify-between border ${
                  activeDataSource === "neo4j"
                    ? "bg-app-subtle border-app-border text-app-heading cursor-default"
                    : "border-transparent text-app-muted hover:bg-app-subtle/50 hover:text-app-heading cursor-pointer"
                }`}
              >
                <span className="flex items-center gap-1.5 text-fine font-medium">
                  <Database className="w-3.5 h-3.5 shrink-0" />
                  Neo4j
                </span>
                {activeDataSource === "neo4j" && <Check className="w-3 h-3 text-app-heading" />}
              </button>
            </div>
          </div>

          {/* Quick Theme Switcher */}
          <div className="p-3 space-y-2">
            <span className="text-fine font-medium text-app-muted uppercase tracking-wider block">
              Theme
            </span>
            <div className="grid grid-cols-3 gap-1 bg-app-bg p-0.5 rounded-control border border-app-border">
              <button
                type="button"
                onClick={() => setThemePreference("dark")}
                className={`h-6 rounded-cell text-fine flex items-center justify-center gap-1 transition-colors cursor-pointer ${
                  themePreference === "dark"
                    ? "bg-app-subtle text-app-heading font-medium border border-app-border"
                    : "text-app-muted hover:text-app-heading"
                }`}
              >
                <Moon className="w-3 h-3" /> Dark
              </button>
              <button
                type="button"
                onClick={() => setThemePreference("light")}
                className={`h-6 rounded-cell text-fine flex items-center justify-center gap-1 transition-colors cursor-pointer ${
                  themePreference === "light"
                    ? "bg-app-surface text-app-heading font-medium border border-app-border"
                    : "text-app-muted hover:text-app-heading"
                }`}
              >
                <Sun className="w-3 h-3" /> Light
              </button>
              <button
                type="button"
                onClick={() => setThemePreference("system")}
                className={`h-6 rounded-cell text-fine flex items-center justify-center gap-1 transition-colors cursor-pointer ${
                  themePreference === "system"
                    ? "bg-app-surface text-app-heading font-medium border border-app-border"
                    : "text-app-muted hover:text-app-heading"
                }`}
              >
                <Laptop className="w-3 h-3" /> Auto
              </button>
            </div>
          </div>

          {/* Navigation Actions */}
          <div className="py-1">
            <button
              type="button"
              onClick={() => navigateSettings("workbench")}
              className="w-full flex items-center justify-between px-3.5 py-2 text-small text-app-text hover:text-app-heading hover:bg-app-subtle transition-colors cursor-pointer"
            >
              <span className="flex items-center gap-2">
                <Settings className="w-3.5 h-3.5 text-app-muted shrink-0" />
                <span>Workbench Preferences</span>
              </span>
              <span className="text-fine text-app-muted font-mono bg-app-bg px-1.5 py-0.5 rounded border border-app-border">
                ⌘,
              </span>
            </button>

            <button
              type="button"
              onClick={() => navigateSettings("connections")}
              className="w-full flex items-center justify-between px-3.5 py-2 text-small text-app-text hover:text-app-heading hover:bg-app-subtle transition-colors cursor-pointer"
            >
              <span className="flex items-center gap-2">
                <Activity className="w-3.5 h-3.5 text-app-muted shrink-0" />
                <span>Connections &amp; Telemetry</span>
              </span>
            </button>

            <button
              type="button"
              onClick={() => {
                setIsOpen(false);
                onOpenCreds();
              }}
              className="w-full flex items-center justify-between px-3.5 py-2 text-small text-app-text hover:text-app-heading hover:bg-app-subtle transition-colors cursor-pointer"
            >
              <span className="flex items-center gap-2">
                <Key className="w-3.5 h-3.5 text-app-muted shrink-0" />
                <span>Neo4j Credentials…</span>
              </span>
            </button>

            {capabilities?.neo4j && (
              <button
                type="button"
                onClick={async () => {
                  await api.disconnectNeo4j();
                  setActiveDataSource("artifacts");
                  await fetchCapabilities();
                }}
                className="w-full flex items-center px-3.5 py-2 text-small text-red-500 hover:bg-red-500/10 transition-colors cursor-pointer"
              >
                Disconnect Active Neo4j Session
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
