import React, { useEffect } from "react";
import { useEngineSettingsStore } from "../store/engineSettingsStore";
import { EngineSettingsPage } from "./engine/EngineSettingsPage";

/**
 * TBox Ontology & Polarity Matrix route (`/ontology`).
 * Focuses EngineSettingsPage on the Ontology TBox category.
 */
export const OntologyPage: React.FC = () => {
  const { setActiveCategory } = useEngineSettingsStore();

  useEffect(() => {
    setActiveCategory("ontology");
  }, [setActiveCategory]);

  return <EngineSettingsPage />;
};
