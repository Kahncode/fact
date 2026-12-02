import { useEffect, useRef, type RefObject } from "react";

/**
 * Escape and a pointer down outside `root` call `onClose` while `open` (a popover, a menu): `refocus` says Escape
 * closed it, so the focus goes back to its trigger.
 */
export function useDismiss(
  root: RefObject<HTMLElement | null>,
  open: boolean,
  onClose: (refocus: boolean) => void,
) {
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    if (!open) return undefined;
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) close.current(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close.current(true);
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [root, open]);
}
