import type { BenchmarkDescriptor, BenchmarkTier } from "../../../api/types";

export interface TierFilterOption {
  id: "all" | BenchmarkTier;
  label: string;
}

export const TIER_FILTER_OPTIONS: readonly TierFilterOption[] = [
  { id: "all", label: "All" },
  { id: "tier1_external", label: "Tier 1 · External" },
  { id: "tier2_graph_qa", label: "Tier 2 · Graph-QA" },
  { id: "tier3_stnb", label: "Tier 3 · STNB" },
];

export interface CompanionRequirement {
  splitName: string;
  label: string;
  placeholder: string;
}

const PAIRED_COMPANIONS: Record<string, CompanionRequirement> = {
  redocred: {
    splitName: "rel_info",
    label: "Re-DocRED Relation Map (rel_info.json)",
    placeholder: '{\n  "P17": "country",\n  "P571": "inception"\n}',
  },
  text2kgbench: {
    splitName: "ontology",
    label: "Text2KGBench Ontology (ontology.json)",
    placeholder:
      '{\n  "concepts": [{"qid": "Q5"}],\n  "relations": [{"label": "bornIn", "pid": "P19"}]\n}',
  },
  scifact: {
    splitName: "corpus",
    label: "SciFact Corpus Abstracts (corpus.jsonl)",
    placeholder:
      '{"doc_id": 1, "title": "Sample Study", "abstract": ["Sentence one."]}',
  },
  abstrct: {
    splitName: "text",
    label: "AbstRCT Source Text (.txt)",
    placeholder: "Paste the exact source abstract text matching BRAT offsets...",
  },
};

export function getTierLabel(tier?: BenchmarkTier | null): string {
  switch (tier) {
    case "tier1_external":
      return "Tier 1 · External";
    case "tier2_graph_qa":
      return "Tier 2 · Graph-QA";
    case "tier3_stnb":
      return "Tier 3 · STNB";
    default:
      return "Unassigned";
  }
}

export function getTaskTypeLabel(taskType: string): string {
  switch (taskType) {
    case "structuralist":
      return "TheoryNet";
    case "retrieval":
      return "Retrieval";
    case "extraction":
      return "Extraction";
    case "graph_qa":
      return "Graph-QA";
    case "argumentation":
      return "Argumentation";
    case "claim_verification":
      return "Claim Verification";
    default:
      return taskType;
  }
}

export function getCompanionRequirement(
  datasetType?: string | null
): CompanionRequirement | null {
  if (!datasetType) return null;
  return PAIRED_COMPANIONS[datasetType] ?? null;
}

export function getAvailabilityDiagnostics(b: BenchmarkDescriptor): {
  available: boolean;
  label: string;
  missingHint?: string;
} {
  if (b.available) {
    return { available: true, label: "Available" };
  }
  const splits = b.splits ?? {};
  const companionReq = getCompanionRequirement(b.dataset_type);
  if (!splits["gold"]) {
    return {
      available: false,
      label: "Missing Resource",
      missingHint: "Missing gold file",
    };
  }
  if (companionReq && !splits[companionReq.splitName]) {
    return {
      available: false,
      label: "Missing Resource",
      missingHint: `Missing ${companionReq.splitName}`,
    };
  }
  return {
    available: false,
    label: "Missing Resource",
    missingHint: "Resource unavailable",
  };
}

export function filterBenchmarks(
  benchmarks: BenchmarkDescriptor[],
  opts: {
    tierFilter: string;
    taskFilter: string;
    searchQuery: string;
  }
): BenchmarkDescriptor[] {
  const q = opts.searchQuery.trim().toLowerCase();
  return benchmarks.filter((b) => {
    if (opts.tierFilter !== "all" && b.tier !== opts.tierFilter) {
      return false;
    }
    if (
      opts.taskFilter !== "all" &&
      b.task_type.toLowerCase() !== opts.taskFilter.toLowerCase()
    ) {
      return false;
    }
    if (!q) return true;
    return (
      b.name.toLowerCase().includes(q) ||
      b.id.toLowerCase().includes(q) ||
      (b.domain && b.domain.toLowerCase().includes(q)) ||
      (b.description && b.description.toLowerCase().includes(q)) ||
      (b.dataset_type && b.dataset_type.toLowerCase().includes(q)) ||
      (b.graph_qa_details?.corpus_regime &&
        b.graph_qa_details.corpus_regime.toLowerCase().includes(q))
    );
  });
}
