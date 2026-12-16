import { useState } from "react";

import { useWindowWidth } from "@/lib/use-window-width";

// The width of a side panel at the window's edge (at its right the run page's step panel, Insights' stage panel and a
// chat's plan, at its left the Chats list): dragged with its `PanelHandle`, kept within its bounds as the window resizes and remembered in this browser
// per sort of panel.

/** The window's width from which a panel sits beside the page. */
export const SPLIT_PX = 1280;

/** Which panel it is: its name for the drag handle, where its width is remembered and its bounds. */
export interface PanelType {
  name: string; // "step panel"
  storageKey: string;
  /** The window's edge it sits at, the right by default. */
  side?: "left" | "right";
  /** The narrowest it goes, 480 px by default. */
  minPx?: number;
  /** The widest, as a share of the window, 0.75 by default. */
  maxShare?: number;
  /** Its width until it is dragged, as a share of the window, half by default. */
  defaultShare?: number;
}

export interface PanelWidth {
  side: "left" | "right";
  width: number;
  min: number;
  max: number;
  windowWidth: number;
  /** Takes a new width, kept within the bounds; `save` remembers it. */
  resize: (width: number, save: boolean) => void;
}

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

export function usePanelWidth({
  storageKey,
  side = "right",
  minPx = 480,
  maxShare = 0.75,
  defaultShare = 0.5,
}: PanelType): PanelWidth {
  const windowWidth = useWindowWidth();
  const [wanted, setWanted] = useState(() => stored(storageKey) ?? windowWidth * defaultShare);
  const max = Math.round(windowWidth * maxShare);
  const clamp = (width: number) => Math.round(Math.min(Math.max(width, minPx), max));
  return {
    side,
    width: clamp(wanted),
    min: minPx,
    max,
    windowWidth,
    resize: (next, save) => {
      const bounded = clamp(next);
      setWanted(bounded);
      if (save) store(storageKey, bounded);
    },
  };
}
