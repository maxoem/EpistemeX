import {useEffect, useId, useRef, useState} from "react";
import {clsx} from "clsx";
import {ExternalLink, FileText, X} from "lucide-react";
import {IconButton} from "./Button";

export interface QuotedTextProps {
  text: string;
  startChar?: number | null;
  endChar?: number | null;
  highlightSubstring?: string | null;
  className?: string;
}

/**
 * Render an L1 source text excerpt with `.u-mark` span or substring highlighting.
 */
export function QuotedText({
  text,
  startChar,
  endChar,
  highlightSubstring,
  className,
}: QuotedTextProps) {
  if (
    typeof startChar === "number" &&
    typeof endChar === "number" &&
    endChar > startChar &&
    startChar >= 0
  ) {
    const start = Math.max(0, startChar);
    const end = Math.min(text.length, endChar);
    return (
      <span className={clsx("select-text", className)}>
        {text.slice(0, start)}
        <mark className="u-mark">{text.slice(start, end)}</mark>
        {text.slice(end)}
      </span>
    );
  }

  if (highlightSubstring) {
    const idx = text.toLowerCase().indexOf(highlightSubstring.toLowerCase());
    if (idx !== -1) {
      return (
        <span className={clsx("select-text", className)}>
          {text.slice(0, idx)}
          <mark className="u-mark">{text.slice(idx, idx + highlightSubstring.length)}</mark>
          {text.slice(idx + highlightSubstring.length)}
        </span>
      );
    }
  }

  return <span className={clsx("select-text", className)}>{text}</span>;
}

export interface PreviewCardProps {
  id?: string;
  chunkId: string;
  spanLabel?: string;
  text: string;
  startChar?: number | null;
  endChar?: number | null;
  highlightSubstring?: string | null;
  onClose?: () => void;
  onJumpToChunk?: () => void;
  className?: string;
}

/**
 * Floating or inline card displaying a grounded L1 chunk excerpt with `.u-mark` highlight.
 */
export function PreviewCard({
  id,
  chunkId,
  spanLabel,
  text,
  startChar,
  endChar,
  highlightSubstring,
  onClose,
  onJumpToChunk,
  className,
}: PreviewCardProps) {
  return (
    <div
      id={id}
      role="region"
      aria-label={`L1 provenance preview for ${chunkId}`}
      className={clsx(
        "rounded-overlay border border-app-border bg-app-surface p-3 text-small text-app-text shadow-lg",
        className,
      )}
    >
      <div className="mb-2 flex items-center justify-between gap-2 border-b border-app-border-subtle pb-1.5">
        <div className="flex min-w-0 items-center gap-1.5 font-mono text-fine text-app-muted">
          <FileText className="size-3 shrink-0" aria-hidden="true" />
          <span className="truncate text-app-heading" title={chunkId}>
            {chunkId}
          </span>
          {spanLabel && <span className="shrink-0 text-app-muted">{spanLabel}</span>}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {onJumpToChunk && (
            <IconButton
              size="compact"
              aria-label={`Jump to ${chunkId}`}
              title="Jump to L1 excerpt"
              onClick={onJumpToChunk}
            >
              <ExternalLink className="size-3" aria-hidden="true" />
            </IconButton>
          )}
          {onClose && (
            <IconButton
              size="compact"
              aria-label="Close provenance preview"
              title="Close preview"
              onClick={onClose}
            >
              <X className="size-3" aria-hidden="true" />
            </IconButton>
          )}
        </div>
      </div>
      <div className="max-h-48 overflow-y-auto text-small leading-relaxed text-app-text">
        <QuotedText
          text={text}
          startChar={startChar}
          endChar={endChar}
          highlightSubstring={highlightSubstring}
        />
      </div>
    </div>
  );
}

export interface CiteChipProps {
  index: number;
  chunkId: string;
  spanLabel?: string;
  text: string;
  startChar?: number | null;
  endChar?: number | null;
  highlightSubstring?: string | null;
  onJumpToChunk?: (chunkId: string) => void;
  className?: string;
}

/**
 * Inline `[n]` citation chip that opens a PreviewCard with the exact L1 excerpt.
 */
export function CiteChip({
  index,
  chunkId,
  spanLabel,
  text,
  startChar,
  endChar,
  highlightSubstring,
  onJumpToChunk,
  className,
}: CiteChipProps) {
  const [open, setOpen] = useState(false);
  const cardId = useId();
  const rootRef = useRef<HTMLSpanElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus({preventScroll: true});
      }
    };
    const handlePointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("mousedown", handlePointerDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("mousedown", handlePointerDown);
    };
  }, [open]);

  return (
    <span ref={rootRef} className={clsx("relative inline-flex items-center", className)}>
      <button
        ref={triggerRef}
        type="button"
        aria-expanded={open}
        aria-controls={open ? cardId : undefined}
        onClick={() => setOpen((prev) => !prev)}
        className="app-control u-num inline-flex items-center rounded-cell border border-app-border bg-app-subtle px-1.5 py-0.5 font-mono text-fine font-medium text-app-heading hover:bg-app-hover"
        title={`Preview L1 source [${index}] (${chunkId})`}
      >
        [{index}]
      </button>
      {open && (
        <PreviewCard
          id={cardId}
          chunkId={chunkId}
          spanLabel={spanLabel}
          text={text}
          startChar={startChar}
          endChar={endChar}
          highlightSubstring={highlightSubstring}
          onClose={() => {
            setOpen(false);
            triggerRef.current?.focus({preventScroll: true});
          }}
          onJumpToChunk={
            onJumpToChunk
              ? () => {
                  setOpen(false);
                  onJumpToChunk(chunkId);
                }
              : undefined
          }
          className="absolute left-0 top-full z-40 mt-1.5 w-80 max-w-[calc(100vw-2rem)]"
        />
      )}
    </span>
  );
}
