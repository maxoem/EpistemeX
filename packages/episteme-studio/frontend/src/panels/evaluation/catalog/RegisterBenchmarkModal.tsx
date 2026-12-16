import React, {useRef, useState} from "react";
import {CheckCircle2, FileUp, Info, Plus, Upload, X} from "lucide-react";
import {api} from "../../../api/client";
import {useEvaluationStore} from "../../../store/evaluationStore";
import type {RegisterBenchmarkRequest} from "../../../api/types";

interface RegisterBenchmarkModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess?: (benchmarkId: string) => void;
}

const STARTER_JSONLD = JSON.stringify(
  {
    "@context": {
      "episteme": "https://episteme.org/ontology#",
      "tn": "https://episteme.org/theorynet#",
      "id": "@id",
      "type": "@type",
    },
    "@graph": [
      {
        "id": "tn:T0_root",
        "type": "episteme:TheoryAtom",
        "class_name": "Mp",
        "label": "Fundamental Axiom Core",
      },
    ],
  },
  null,
  2
);

export const RegisterBenchmarkModal: React.FC<RegisterBenchmarkModalProps> = ({
  isOpen,
  onClose,
  onSuccess,
}) => {
  const { fetchBenchmarks, setSelectedBenchmarkId } = useEvaluationStore();

  const [id, setId] = useState<string>("");
  const [name, setName] = useState<string>("");
  const [description, setDescription] = useState<string>("");
  const [taskType, setTaskType] = useState<string>("structuralist");
  const [jsonld, setJsonld] = useState<string>(STARTER_JSONLD);
  const [queriesYaml, setQueriesYaml] = useState<string>("");
  const [fileFormat, setFileFormat] = useState<string | null>(null);
  const [importedFileName, setImportedFileName] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState<boolean>(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const queriesInputRef = useRef<HTMLInputElement | null>(null);

  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  if (!isOpen) return null;

  const handleImportFile = async (file: File) => {
    try {
      const text = await file.text();
      setJsonld(text);
      setImportedFileName(file.name);
      setError(null);

      const lower = file.name.toLowerCase();
      let detectedFormat: string | null = null;
      if (lower.endsWith(".graphqa.json")) {
        detectedFormat = "graphqa.json";
        setTaskType("graph_qa");
      } else if (lower.endsWith(".jsonld")) {
        detectedFormat = "jsonld";
        setTaskType("structuralist");
      } else if (lower.endsWith(".jsonl")) {
        detectedFormat = "jsonl";
      } else if (lower.endsWith(".json")) {
        detectedFormat = "json";
      } else if (lower.endsWith(".yaml") || lower.endsWith(".yml")) {
        detectedFormat = "yaml";
      } else if (lower.endsWith(".xml")) {
        detectedFormat = "xml";
        setTaskType("argumentation");
      }
      setFileFormat(detectedFormat);

      const baseSlug = file.name
        .replace(/\.(graphqa\.json|jsonld|jsonl|json|yaml|yml|xml)$/i, "")
        .toLowerCase()
        .replace(/[^a-z0-9_-]+/g, "_")
        .replace(/^_+|_+$/g, "");
      if (baseSlug && !id.trim()) {
        setId(baseSlug);
      }
      if (baseSlug && !name.trim()) {
        const pretty = baseSlug
          .split(/[_-]+/)
          .filter(Boolean)
          .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
          .join(" ");
        setName(pretty);
      }
    } catch (err: any) {
      setError(err?.message || "Failed to read selected file");
    }
  };

  const handleQueriesFile = async (file: File) => {
    try {
      const text = await file.text();
      setQueriesYaml(text);
      setError(null);
    } catch (err: any) {
      setError(err?.message || "Failed to read queries YAML file");
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!id.trim() || !name.trim() || !jsonld.trim()) {
      setError("ID, Name, and benchmark content are required.");
      return;
    }

    setIsSubmitting(true);
    setError(null);

    try {
      const payload: RegisterBenchmarkRequest = {
        id: id.trim(),
        name: name.trim(),
        description: description.trim(),
        task_type: taskType,
        gold_standard_jsonld: jsonld.trim(),
        queries_yaml: queriesYaml.trim() || null,
        file_format: fileFormat,
      };

      const result = await api.registerBenchmark(payload);
      await fetchBenchmarks();
      setSelectedBenchmarkId(result.id);
      onSuccess?.(result.id);
      onClose();
    } catch (err: any) {
      setError(err?.message || "Failed to register benchmark");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-xs select-none p-4">
      <div className="w-full max-w-xl bg-app-surface border border-app-border rounded-lg flex flex-col overflow-hidden text-app-text animate-in zoom-in-95 duration-150 font-sans">
        {/* Header */}
        <div className="h-12 px-4 border-b border-app-border flex items-center justify-between shrink-0 bg-app-bg/50">
          <div className="flex items-center gap-2">
            <div className="p-1 rounded bg-blue-500/10 text-blue-500 border border-blue-500/30">
              <Plus className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-xs font-semibold text-app-heading">
                Register Gold-Standard Benchmark
              </h2>
              <p className="text-[10px] text-app-muted">
                Add an authoritative scientific reference dataset to the evaluation catalog
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded text-app-muted hover:text-app-text hover:bg-app-subtle transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Form Body */}
        <form onSubmit={handleSubmit} className="p-4 space-y-3 text-xs overflow-y-auto max-h-[75vh]">
          {error && (
            <div className="p-2.5 rounded bg-rose-500/10 border border-rose-500/30 text-rose-600 dark:text-rose-400 text-xs">
              {error}
            </div>
          )}

          <div className="grid grid-cols-2 gap-2.5">
            <div>
              <label className="block text-[11px] font-medium text-app-muted mb-1">
                Benchmark Identifier (slug) *
              </label>
              <input
                type="text"
                value={id}
                onChange={(e) => setId(e.target.value)}
                placeholder="e.g. lakatos-proofs-1976"
                className="w-full bg-app-bg text-app-text px-2.5 py-1.5 rounded border border-app-border text-xs focus:border-blue-500 focus:outline-hidden font-mono"
                required
              />
            </div>

            <div>
              <label className="block text-[11px] font-medium text-app-muted mb-1">
                Task Paradigm
              </label>
              <select
                value={taskType}
                onChange={(e) => setTaskType(e.target.value)}
                className="w-full bg-app-bg text-app-text px-2.5 py-1.5 rounded border border-app-border text-xs focus:border-blue-500 focus:outline-hidden"
              >
                <option value="structuralist">Bourbaki Structuralist (TheoryNet)</option>
                <option value="graph_qa">Graph-QA (Tier 2)</option>
                <option value="extraction">Entity & Relation Extraction</option>
                <option value="argumentation">Dialectical Argument Mining</option>
                <option value="retrieval">Multi-Hop Competency Retrieval</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-medium text-app-muted mb-1">
              Benchmark Name *
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Lakatos Proofs and Refutations (1976)"
              className="w-full bg-app-bg text-app-text px-2.5 py-1.5 rounded border border-app-border text-xs focus:border-blue-500 focus:outline-hidden"
              required
            />
          </div>

          <div>
            <label className="block text-[11px] font-medium text-app-muted mb-1">
              Description & Scientific Grounding
            </label>
            <textarea
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Primary treatise references, historical editions, domain taxonomy..."
              className="w-full bg-app-bg text-app-text p-2 rounded border border-app-border text-xs focus:border-blue-500 focus:outline-hidden resize-none"
            />
          </div>

          <div>
            <div className="flex items-center justify-between mb-1">
              <label className="text-[11px] font-medium text-app-muted">
                Gold-Standard Specification *
              </label>
              <div className="flex items-center gap-2">
                {importedFileName && (
                  <span className="text-[10px] text-blue-600 dark:text-blue-400 font-mono truncate max-w-[160px]">
                    {importedFileName}
                  </span>
                )}
                <span className="text-[10px] text-app-muted font-mono">
                  {jsonld.length} chars
                </span>
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-app-border bg-app-bg hover:bg-app-subtle text-[10px] font-medium text-app-text transition-colors cursor-pointer"
                >
                  <Upload className="w-3 h-3" />
                  <span>Import file</span>
                </button>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".jsonld,.json,.jsonl,.yaml,.yml,.xml"
                  className="hidden"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) void handleImportFile(file);
                    e.target.value = "";
                  }}
                />
              </div>
            </div>
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragging(false);
                const file = e.dataTransfer.files?.[0];
                if (file) void handleImportFile(file);
              }}
              className={`rounded border transition-colors ${
                isDragging ? "border-blue-500 bg-blue-500/5" : "border-app-border"
              }`}
            >
              <textarea
                rows={7}
                value={jsonld}
                onChange={(e) => {
                  setJsonld(e.target.value);
                  setImportedFileName(null);
                  setFileFormat(null);
                }}
                spellCheck={false}
                placeholder="Paste benchmark JSON-LD, Graph-QA JSON, JSONL, YAML, or XML — or drag & drop a file here"
                className="w-full bg-app-bg text-app-text p-2 rounded text-[11px] font-mono leading-relaxed focus:outline-hidden resize-y border-0"
                required
              />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between mb-1">
              <label className="text-[11px] font-medium text-app-muted">
                Competency Queries YAML (optional)
              </label>
              <button
                type="button"
                onClick={() => queriesInputRef.current?.click()}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-app-border bg-app-bg hover:bg-app-subtle text-[10px] font-medium text-app-text transition-colors cursor-pointer"
              >
                <FileUp className="w-3 h-3" />
                <span>Import YAML</span>
              </button>
              <input
                ref={queriesInputRef}
                type="file"
                accept=".yaml,.yml"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) void handleQueriesFile(file);
                  e.target.value = "";
                }}
              />
            </div>
            <textarea
              rows={2}
              value={queriesYaml}
              onChange={(e) => setQueriesYaml(e.target.value)}
              spellCheck={false}
              placeholder="Optional *_queries.yaml sidecar for retrieval evaluation..."
              className="w-full bg-app-bg text-app-text p-2 rounded border border-app-border text-[11px] font-mono leading-relaxed focus:border-blue-500 focus:outline-hidden resize-y"
            />
          </div>

          <div className="flex items-start gap-2 p-2.5 rounded bg-app-bg/70 border border-app-border text-[11px] text-app-muted leading-relaxed">
            <Info className="w-3.5 h-3.5 text-blue-500 shrink-0 mt-0.5" />
            <span>
              Large or multi-file external benchmarks (SciERC, Re-DocRED, SciFact, AbstRCT) can also be placed in{" "}
              <code className="font-mono text-app-text">datasets/</code> with a manifest in{" "}
              <code className="font-mono text-app-text">datasets/manifests/*.yaml</code> for automatic discovery.
            </span>
          </div>

          <div className="pt-2 border-t border-app-border flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-3 py-1.5 rounded text-xs font-medium text-app-muted hover:text-app-text hover:bg-app-subtle transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting || !id || !name}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white disabled:opacity-50 transition-colors cursor-pointer"
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>{isSubmitting ? "Registering..." : "Register Benchmark"}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
