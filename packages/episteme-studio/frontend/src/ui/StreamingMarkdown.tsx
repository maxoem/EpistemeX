import React, { useMemo } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import remend from "remend";
import { clsx } from "clsx";

export interface StreamingMarkdownProps {
  content: string;
  streaming?: boolean;
  className?: string;
}

/**
 * Normalize/heal incomplete Markdown tokens during live SSE streaming via `remend`.
 */
export function healStreamingMarkdown(
  content: string,
  streaming = false,
): string {
  if (!content) return "";
  return streaming ? remend(content) : content;
}

/**
 * Render Markdown (GFM tables, code highlighting, and live SSE streaming)
 * with `remend` token healing for reasoning logs, ProofStep chains, and Langfuse traces.
 */
export const StreamingMarkdown: React.FC<StreamingMarkdownProps> = ({
  content,
  streaming = false,
  className,
}) => {
  const normalized = useMemo(
    () => healStreamingMarkdown(content, streaming),
    [content, streaming],
  );

  return (
    <div
      className={clsx(
        "prose prose-sm max-w-none text-small text-app-text dark:prose-invert",
        "prose-headings:text-app-heading prose-code:font-mono prose-code:text-fine",
        "prose-pre:bg-app-bg prose-pre:border prose-pre:border-app-border prose-pre:rounded-cell",
        className,
      )}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[rehypeHighlight]}
      >
        {normalized}
      </ReactMarkdown>
    </div>
  );
};

export interface ProofStepItem {
  step?: number;
  rule?: string;
  label?: string;
  rationale?: string;
  conclusion?: string;
  confidence?: number | null;
}

export interface ProofTraceViewProps {
  steps: ProofStepItem[];
  streaming?: boolean;
  className?: string;
}

/**
 * Render an ordered chain of `ProofStep` reasoning entries with streaming Markdown.
 */
export const ProofTraceView: React.FC<ProofTraceViewProps> = ({
  steps,
  streaming = false,
  className,
}) => {
  if (steps.length === 0) {
    return (
      <div className="text-small text-app-muted py-3">
        No proof steps recorded.
      </div>
    );
  }

  return (
    <ol className={clsx("space-y-2", className)}>
      {steps.map((item, idx) => {
        const stepNumber = item.step ?? idx + 1;
        return (
          <li
            key={`proof-step-${stepNumber}-${idx}`}
            className="rounded-cell border border-app-border bg-app-bg p-2.5 space-y-1.5"
          >
            <div className="flex items-center justify-between gap-2 text-fine font-mono text-app-muted">
              <div className="flex items-center gap-2 min-w-0">
                <span className="px-1.5 py-0.5 rounded-cell bg-app-subtle border border-app-border text-app-heading font-semibold u-num">
                  #{stepNumber}
                </span>
                {(item.rule || item.label) && (
                  <span className="truncate text-app-heading font-medium">
                    {item.rule || item.label}
                  </span>
                )}
              </div>
              {typeof item.confidence === "number" && (
                <span className="u-num shrink-0">
                  conf {(item.confidence * 100).toFixed(0)}%
                </span>
              )}
            </div>

            {item.rationale && (
              <StreamingMarkdown content={item.rationale} streaming={streaming} />
            )}

            {item.conclusion && (
              <div className="pt-1 border-t border-app-border-subtle text-small text-app-heading">
                <StreamingMarkdown content={item.conclusion} streaming={streaming} />
              </div>
            )}
          </li>
        );
      })}
    </ol>
  );
};
