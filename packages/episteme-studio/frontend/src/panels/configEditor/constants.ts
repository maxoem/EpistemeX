import type {InvalidationPreview} from "../../api/types.ts";
import type {ThinkingLevelPreset} from "./types.ts";

export const BASELINE_PREVIEW: InvalidationPreview = {
  invalidated_phases: [],
  reused_phases: [1, 2, 3, 4, 5, 6, 7, 8],
  changed_fingerprints: {},
  reason: "Baseline configuration (all upstream phases cached)",
  estimated_artifact_loss: 0,
};

export const THINKING_LEVEL_PRESETS: ThinkingLevelPreset[] = [
  { id: "off", label: "Off", description: "Standard generation without thinking tokens" },
  { id: "low", label: "Low", description: "Light reasoning for fast extraction and classification" },
  { id: "medium", label: "Medium", description: "Balanced depth for inter-document relation synthesis" },
  { id: "high", label: "High", description: "Maximum reasoning budget for complex philosophical analysis" },
  { id: "custom", label: "Custom...", description: "Specify a custom token budget or reasoning effort level" },
];
