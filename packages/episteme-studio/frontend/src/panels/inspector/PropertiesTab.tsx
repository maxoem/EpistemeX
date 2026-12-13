import React, { useMemo, useState } from "react";
import { Check, Code2, Copy, Search, Table } from "lucide-react";
import { StudioNode } from "../../api/types";
import { Button, IconButton } from "../../ui/Button";
import { Input } from "../../ui/Field";

export interface PropertyEntry {
  key: string;
  value: any;
  category: string;
}

export function buildPropertyEntries(node: StudioNode): PropertyEntry[] {
  const rawProps = node.props || {};
  const entries: PropertyEntry[] = [];

  for (const [k, v] of Object.entries(rawProps)) {
    if (k === "embedding") continue;
    entries.push({ key: k, value: v, category: "Core Properties" });
  }

  const nodeParameters = node.parameters || (node.props as any)?.parameters;
  if (nodeParameters && typeof nodeParameters === "object") {
    for (const [k, v] of Object.entries(nodeParameters)) {
      entries.push({ key: `param:${k}`, value: v, category: "Parameters (Φ)" });
    }
  }

  const nodeTenability = node.tenability || (node.props as any)?.tenability;
  if (nodeTenability && typeof nodeTenability === "object") {
    for (const [k, v] of Object.entries(nodeTenability)) {
      entries.push({ key: `tenability:${k}`, value: v, category: "Tenability" });
    }
  }

  return entries;
}

interface PropertiesTabProps {
  node: StudioNode;
  entries: PropertyEntry[];
  onNotify?: (msg: string) => void;
}

export const PropertiesTab: React.FC<PropertiesTabProps> = ({
  node,
  entries,
  onNotify,
}) => {
  const [searchQuery, setSearchQuery] = useState("");
  const [viewMode, setViewMode] = useState<"table" | "json">("table");
  const [copiedProps, setCopiedProps] = useState(false);

  const filteredEntries = useMemo(() => {
    if (!searchQuery.trim()) return entries;
    const q = searchQuery.toLowerCase();
    return entries.filter(
      (entry) =>
        entry.key.toLowerCase().includes(q) ||
        String(entry.value).toLowerCase().includes(q) ||
        entry.category.toLowerCase().includes(q)
    );
  }, [entries, searchQuery]);

  const categorized = useMemo(() => {
    const groups: Record<string, PropertyEntry[]> = {};
    for (const entry of filteredEntries) {
      if (!groups[entry.category]) groups[entry.category] = [];
      groups[entry.category].push(entry);
    }
    return groups;
  }, [filteredEntries]);

  const jsonPayload = useMemo(
    () => ({
      id: node.id,
      label: node.label,
      layer: node.layer,
      type: node.type,
      props: node.props,
      parameters: node.parameters || (node.props as any)?.parameters,
      tenability: node.tenability || (node.props as any)?.tenability,
    }),
    [node]
  );

  const handleCopyJson = () => {
    navigator.clipboard.writeText(JSON.stringify(jsonPayload, null, 2));
    setCopiedProps(true);
    onNotify?.("Copied properties JSON");
    setTimeout(() => setCopiedProps(false), 1800);
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2 pb-1 border-b border-app-border-subtle">
        <div className="relative flex-1">
          <Search className="w-3.5 h-3.5 absolute left-2 top-1/2 -translate-y-1/2 text-app-muted pointer-events-none" />
          <Input
            type="text"
            placeholder="Filter properties..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full h-7 pl-7 pr-2 text-fine bg-transparent border-app-border-subtle text-app-heading"
          />
        </div>

        <div className="flex items-center gap-1">
          <IconButton
            aria-label="Table View"
            size="compact"
            variant={viewMode === "table" ? "secondary" : "ghost"}
            onClick={() => setViewMode("table")}
            title="Table View"
          >
            <Table className="w-3.5 h-3.5" />
          </IconButton>
          <IconButton
            aria-label="JSON View"
            size="compact"
            variant={viewMode === "json" ? "secondary" : "ghost"}
            onClick={() => setViewMode("json")}
            title="JSON View"
          >
            <Code2 className="w-3.5 h-3.5" />
          </IconButton>
        </div>

        <Button
          variant="ghost"
          onClick={handleCopyJson}
          className="h-6 px-1.5 flex items-center gap-1 text-fine text-app-muted hover:text-app-heading shrink-0"
          title="Copy all properties as JSON"
        >
          {copiedProps ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3 text-app-muted" />}
          <span>JSON</span>
        </Button>
      </div>

      {viewMode === "table" ? (
        filteredEntries.length === 0 ? (
          <div className="py-4 text-center text-small text-app-muted">
            No properties match "{searchQuery}".
          </div>
        ) : (
          <div className="space-y-4">
            {Object.entries(categorized).map(([category, items]) => (
              <div key={category} className="space-y-1">
                <div className="pb-1 border-b border-app-border-subtle flex items-center justify-between">
                  <span className="text-small font-semibold text-app-heading">{category}</span>
                  <span className="text-fine text-app-muted u-num">{items.length}</span>
                </div>
                <div className="divide-y divide-app-border-subtle font-mono text-fine select-text">
                  {items.map((entry) => (
                    <div key={entry.key} className="grid grid-cols-12 gap-3 py-1.5 items-start">
                      <span
                        className="col-span-5 text-right text-app-muted truncate"
                        title={entry.key}
                      >
                        {entry.key}
                      </span>
                      <div className="col-span-7 text-left break-all text-app-heading">
                        {typeof entry.value === "object" && entry.value !== null ? (
                          <pre className="p-1 text-fine font-mono overflow-x-auto whitespace-pre-wrap bg-app-subtle/40">
                            {JSON.stringify(entry.value, null, 2)}
                          </pre>
                        ) : typeof entry.value === "boolean" ? (
                          <span className="font-semibold">{String(entry.value)}</span>
                        ) : typeof entry.value === "number" ? (
                          <span className="u-num font-semibold">{entry.value}</span>
                        ) : (
                          <span>{String(entry.value)}</span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )
      ) : (
        <pre className="p-2 text-fine font-mono text-app-heading overflow-x-auto whitespace-pre-wrap select-text bg-transparent">
          {JSON.stringify(jsonPayload, null, 2)}
        </pre>
      )}
    </div>
  );
};
