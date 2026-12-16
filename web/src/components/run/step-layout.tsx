import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";

import { PanelHandle } from "@/components/ui/panel-handle";
import { PAGE_CLASSES } from "@/lib/page";
import { SPLIT_PX, usePanelWidth, type PanelType } from "@/lib/use-panel-width";
import { useWindowWidth } from "@/lib/use-window-width";
import { cn } from "@/lib/utils";

// The run page with a step open (docs/spec/11-ui-and-notifications.md, Run graph): from 1280 px a split view across
// the whole window, the page on the left (centered in its room, as wide as it is without the panel at most) and the
// step's panel on the right, sliding open and closed, as tall as the window below the header
// and resizable with its drag handle (480 px to 75% of the window, about half by default, remembered in this
// browser per sort of panel: the run page's step panel, Insights' stage panel); below 1280 px the panel is a sheet
// over the page from the right.

const STEP_PANEL: PanelType = { name: "step panel", storageKey: "fact:step-panel-width" };
const CLOSE_MS = 220; // the closing animation (`--animate-panel-close`)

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
  const sized = usePanelWidth(panelType);
  const { width } = sized;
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
          <PanelHandle name={panelType.name} sized={sized} />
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
