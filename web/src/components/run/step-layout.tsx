import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react";

import { PAGE_CLASSES } from "@/lib/page";
import { useWindowWidth } from "@/lib/use-window-width";
import { cn } from "@/lib/utils";

// The run page with a step open (docs/spec/11-ui-and-notifications.md, Run graph): from 1280 px a split view across
// the whole window, the page on the left (centered in its room, as wide as it is without the panel at most) and the
// step's panel on the right, sliding open and closed, as tall as the window below the header
// and resizable with its drag handle (480 px to 75% of the window, about half by default, remembered in this
// browser per sort of panel: the run page's step panel, Insights' stage panel); below 1280 px the panel is a sheet
// over the page from the right.

export const SPLIT_PX = 1280;
const MIN_PX = 480;
const MAX_SHARE = 0.75;
const STEP_PX = 32; // an arrow key on the handle
const WIDTH_KEY = "fact:step-panel-width";

/** Which panel the layout holds: its name for the drag handle and where its width is remembered. */
export interface PanelType {
  name: string; // "step panel"
  storageKey: string;
}

const STEP_PANEL: PanelType = { name: "step panel", storageKey: WIDTH_KEY };
const CLOSE_MS = 220; // the closing animation (`--animate-panel-close`)

function stored(key: string): number | undefined {
  try {
    const value = Number(localStorage.getItem(key));
    return value > 0 ? value : undefined;
  } catch {
    return undefined;
  }
}

function store(key: string, width: number) {
  try {
    localStorage.setItem(key, String(Math.round(width)));
  } catch {
    // no storage (a private window): the width lasts for this page only
  }
}

function clamp(width: number, windowWidth: number): number {
  return Math.round(Math.min(Math.max(width, MIN_PX), windowWidth * MAX_SHARE));
}

/** How far below the window's top the split view starts: the header's height until the page scrolls past it. */
function useTopOffset(): [RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    const measure = () => {
      const top = ref.current?.getBoundingClientRect().top ?? 0;
      setOffset(Math.max(0, Math.round(top)));
    };
    measure();
    window.addEventListener("scroll", measure, { passive: true });
    window.addEventListener("resize", measure);
    return () => {
      window.removeEventListener("scroll", measure);
      window.removeEventListener("resize", measure);
    };
  }, []);
  return [ref, offset];
}

function Handle({
  name,
  width,
  windowWidth,
  onWidth,
}: {
  name: string;
  width: number;
  windowWidth: number;
  onWidth: (width: number, save: boolean) => void;
}) {
  const onKeyDown = (event: KeyboardEvent) => {
    const by = { ArrowLeft: STEP_PX, ArrowRight: -STEP_PX }[event.key];
    if (by === undefined) return;
    event.preventDefault();
    onWidth(width + by, true);
  };
  return (
    <div
      role="separator"
      aria-label={`Resize the ${name}`}
      aria-orientation="vertical"
      aria-valuenow={width}
      aria-valuemin={MIN_PX}
      aria-valuemax={Math.round(windowWidth * MAX_SHARE)}
      tabIndex={0}
      onKeyDown={onKeyDown}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        if (event.currentTarget.hasPointerCapture(event.pointerId)) {
          onWidth(windowWidth - event.clientX, false);
        }
      }}
      onPointerUp={(event) => {
        event.currentTarget.releasePointerCapture(event.pointerId);
        onWidth(windowWidth - event.clientX, true);
      }}
      className="group relative w-1.5 shrink-0 cursor-col-resize touch-none focus-visible:outline-none"
    >
      <span
        aria-hidden="true"
        className="absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-line transition-colors group-hover:w-0.5 group-hover:bg-sage group-focus-visible:w-0.5 group-focus-visible:bg-sage"
      />
    </div>
  );
}

function Split({
  main,
  panel,
  closing,
  panelType,
}: {
  main: ReactNode;
  panel: ReactNode;
  closing: boolean;
  panelType: PanelType;
}) {
  const windowWidth = useWindowWidth();
  const [wanted, setWanted] = useState(() => stored(panelType.storageKey) ?? windowWidth / 2);
  const width = clamp(wanted, windowWidth);
  const [ref, offset] = useTopOffset();
  return (
    <div ref={ref} className="flex w-full items-start">
      <div className="min-w-0 flex-1">{main}</div>
      {/* it opens by growing from the right while the page makes room, and closes by shrinking back, its content laid
          out at its full width throughout */}
      <div
        className={cn(
          "sticky top-0 flex shrink-0 justify-end overflow-hidden",
          closing ? "motion-safe:animate-panel-close" : "motion-safe:animate-panel-open",
        )}
        style={{ width: `${String(width)}px`, height: `calc(100dvh - ${String(offset)}px)` }}
      >
        <div className="flex h-full shrink-0" style={{ width: `${String(width)}px` }}>
          <Handle
            name={panelType.name}
            width={width}
            windowWidth={windowWidth}
            onWidth={(next, save) => {
              const bounded = clamp(next, windowWidth);
              setWanted(bounded);
              if (save) store(panelType.storageKey, bounded);
            }}
          />
          <div className="@container min-w-0 flex-1 border-l bg-card">{panel}</div>
        </div>
      </div>
    </div>
  );
}

/** Whether the panel is shown: while open, and for `CLOSE_MS` after it closed (closing, its animation playing). */
function usePresence(open: boolean): { present: boolean; closing: boolean } {
  const [present, setPresent] = useState(open);
  if (open && !present) setPresent(true);
  const closing = !open && present;
  useEffect(() => {
    if (!closing) return;
    const timer = setTimeout(() => {
      setPresent(false);
    }, CLOSE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [closing]);
  return { present, closing };
}

/**
 * The page alone, or with a step open: split from 1280 px, a sheet over it below. The page keeps the same centered
 * width either way, so it only gives room to the panel as it opens and takes it back as it closes.
 */
export function StepLayout({
  main,
  panel,
  open,
  className,
  panelType = STEP_PANEL,
}: {
  /** The page's content. */
  main: ReactNode;
  /** The step's panel: the open one, or the one closing (the last open), if any. */
  panel: ReactNode;
  /** A step is open; when it turns false the panel closes, animated. */
  open: boolean;
  /** The classes of the page's `main`, its width aside. */
  className: string;
  /** The panel's name and where its width is remembered; the run page's step panel by default. */
  panelType?: PanelType;
}) {
  const windowWidth = useWindowWidth();
  const { present, closing } = usePresence(open);
  const page = <main className={cn(className, PAGE_CLASSES.wide)}>{main}</main>;
  if (!present || !panel) return page;
  if (windowWidth >= SPLIT_PX)
    return <Split main={page} panel={panel} closing={closing} panelType={panelType} />;
  return (
    <>
      {page}
      <div
        className={cn(
          "@container fixed inset-y-0 right-0 z-40 w-full max-w-[40rem] border-l bg-card shadow-modal",
          closing
            ? "motion-safe:animate-out motion-safe:duration-200 motion-safe:fill-mode-forwards motion-safe:slide-out-to-right"
            : "motion-safe:animate-in motion-safe:duration-300 motion-safe:slide-in-from-right",
        )}
      >
        {panel}
      </div>
    </>
  );
}
