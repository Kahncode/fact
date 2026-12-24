import { createContext } from "react";

/** On a narrow window, where the shown tab's Search and Download go: beside the tabs' button (`NarrowOutput`). */
export const OutputBarContext = createContext<HTMLElement | null>(null);
