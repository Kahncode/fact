import { useLocation } from "@tanstack/react-router";

/**
 * Whether the project switcher opened this page of `project`, which may then lack what the switch carried over: the
 * page takes its parent's place when it finds so. An address opened by hand or followed from a link never does.
 */
export function useSwitched(project: string): boolean {
  return useLocation({ select: ({ state }) => state.switchedTo === project });
}
