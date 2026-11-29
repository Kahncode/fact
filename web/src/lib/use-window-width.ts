import { useSyncExternalStore } from "react";

// The window's width, kept current as it resizes (the run page's split view and its panel's bounds).

function subscribe(onChange: () => void) {
  window.addEventListener("resize", onChange);
  return () => {
    window.removeEventListener("resize", onChange);
  };
}

export function useWindowWidth(): number {
  return useSyncExternalStore(subscribe, () => window.innerWidth);
}
