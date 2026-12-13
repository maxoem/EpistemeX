import React from "react";
import {clsx} from "clsx";
import {Button} from "./Button";

/**
 * Shared footer geometry for decision-centric HITL curation & adjudication cards.
 * Constructive actions align left; destructive actions sit rightmost (`ml-auto`).
 */
export const CARD_ACTIONS =
  "mt-3 flex flex-wrap items-center gap-2 border-t border-app-border-subtle pt-2.5";

export interface CardActionItem {
  id: string;
  label: string;
  variant?: "primary" | "secondary" | "ghost" | "danger";
  disabled?: boolean;
  active?: boolean;
  title?: string;
  icon?: React.ReactNode;
  onClick: () => void;
}

export interface CardActionsFooterProps {
  constructiveActions: CardActionItem[];
  destructiveAction?: CardActionItem;
  className?: string;
}

/**
 * Uniform decision-card action bar: constructive actions on the left,
 * destructive action (e.g. Reject / Retire) pinned rightmost.
 */
export const CardActionsFooter: React.FC<CardActionsFooterProps> = ({
  constructiveActions,
  destructiveAction,
  className,
}) => {
  if (constructiveActions.length === 0 && !destructiveAction) {
    return null;
  }

  return (
    <div className={clsx(CARD_ACTIONS, className)}>
      {constructiveActions.map((act) => (
        <Button
          key={act.id}
          variant={act.variant ?? (act.active ? "primary" : "secondary")}
          disabled={act.disabled}
          title={act.title}
          onClick={act.onClick}
        >
          {act.icon}
          <span>{act.label}</span>
        </Button>
      ))}
      {destructiveAction && (
        <div className="ml-auto">
          <Button
            variant={destructiveAction.variant ?? "danger"}
            disabled={destructiveAction.disabled}
            title={destructiveAction.title}
            onClick={destructiveAction.onClick}
          >
            {destructiveAction.icon}
            <span>{destructiveAction.label}</span>
          </Button>
        </div>
      )}
    </div>
  );
};
