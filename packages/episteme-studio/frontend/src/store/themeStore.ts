import {create} from "zustand";

export type Theme = "dark" | "light";
export type ThemePreference = "dark" | "light" | "system";

interface ThemeState {
  theme: Theme;
  themePreference: ThemePreference;
  setTheme: (theme: Theme) => void;
  setThemePreference: (pref: ThemePreference) => void;
  toggleTheme: () => void;
}

// Keep the synchronous bootstrap in index.html aligned with these defaults.
const THEME_KEY = "episteme.theme";
const systemThemeQuery = typeof window === "undefined"
  ? undefined
  : window.matchMedia?.("(prefers-color-scheme: light)");

/** Resolve a preference using the current OS color scheme. */
const resolveTheme = (preference: ThemePreference): Theme =>
  preference === "light" || (preference === "system" && systemThemeQuery?.matches)
    ? "light"
    : "dark";

/** Apply the resolved theme before notifying store subscribers. */
const applyThemeToDOM = (theme: Theme) => {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.theme = theme;
  root.classList.toggle("dark", theme === "dark");
  root.classList.toggle("light", theme === "light");
  root.style.colorScheme = theme;
};

/** Read the persisted preference, defaulting to dark. */
const getInitialPreference = (): ThemePreference => {
  try {
    const stored = typeof window === "undefined" ? null : window.localStorage.getItem(THEME_KEY);
    return stored === "light" || stored === "system" ? stored : "dark";
  } catch {
    return "dark";
  }
};

const initialPref = getInitialPreference();
const initialResolved = resolveTheme(initialPref);
applyThemeToDOM(initialResolved);

export const useThemeStore = create<ThemeState>((set, get) => {
  if (systemThemeQuery) {
    const handler = (event: MediaQueryListEvent) => {
      if (get().themePreference !== "system") return;
      const next: Theme = event.matches ? "light" : "dark";
      applyThemeToDOM(next);
      set({ theme: next });
    };
    if (systemThemeQuery.addEventListener) {
      systemThemeQuery.addEventListener("change", handler);
    } else {
      systemThemeQuery.addListener(handler);
    }
  }

  return {
    theme: initialResolved,
    themePreference: initialPref,

    setThemePreference: (pref: ThemePreference) => {
      try {
        window.localStorage.setItem(THEME_KEY, pref);
      } catch {
        // ignore storage errors
      }

      const resolved = resolveTheme(pref);
      applyThemeToDOM(resolved);
      set({ themePreference: pref, theme: resolved });
    },

    setTheme: (theme: Theme) => {
      get().setThemePreference(theme);
    },

    toggleTheme: () => {
      const next = get().theme === "dark" ? "light" : "dark";
      get().setThemePreference(next);
    },
  };
});
