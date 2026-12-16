/**
 * Types and contracts for the Engine Settings panel and Contextual Inspector.
 */

export type SelectedItemType = "node" | "relation" | "component" | "arg_relation" | "unmapped_predicate" | "alias";

export interface SelectedItem {
  type: SelectedItemType;
  id: string;
}
