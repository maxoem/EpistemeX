import {create} from "zustand";
import type {StudioTab} from "../router/searchParams.ts";

export type {StudioTab};

export interface PromptTuningTarget {
  phaseKey?: string;
  promptKey?: string;
  sourceText?: string;
  assertionId?: string;
}

type TabNavigator = (tab: StudioTab) => void;
let registeredTabNavigator: TabNavigator | null = null;

export function registerTabNavigator(navigator: TabNavigator | null): void {
  registeredTabNavigator = navigator;
}

export interface NavigationState {
  activeTab: StudioTab;
  promptTuningTarget: PromptTuningTarget | null;

  setActiveTab: (tab: StudioTab) => void;
  syncActiveTabFromRouter: (tab: StudioTab) => void;
  setPromptTuningTarget: (target: PromptTuningTarget | null) => void;
  resetNavigation: () => void;
}

export const useNavigationStore = create<NavigationState>((set) => ({
  activeTab: "runs",
  promptTuningTarget: null,

  setActiveTab: (tab: StudioTab) => {
    set({ activeTab: tab });
    registeredTabNavigator?.(tab);
  },

  syncActiveTabFromRouter: (tab: StudioTab) => {
    set({ activeTab: tab });
  },

  setPromptTuningTarget: (target: PromptTuningTarget | null) => {
    set({ promptTuningTarget: target });
  },

  resetNavigation: () => {
    set({ activeTab: "runs", promptTuningTarget: null });
  },
}));
