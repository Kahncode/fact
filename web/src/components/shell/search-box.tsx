import { useEffect, useRef } from "react";

function isTyping(target: EventTarget | null) {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  );
}

/** The header's search box; `/` focuses it from anywhere. Results come with the search issue. */
export function SearchBox() {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) {
        return;
      }
      if (isTyping(event.target)) {
        return;
      }
      event.preventDefault();
      input.current?.focus();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  return (
    <div className="relative flex min-w-0 flex-1 items-center sm:max-w-80">
      <input
        ref={input}
        type="search"
        aria-label="Search"
        placeholder="Search or jump to…"
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.currentTarget.blur();
          }
        }}
        className="h-9 w-full min-w-0 rounded-md border bg-card pr-8 pl-3 text-sm placeholder:text-muted-foreground focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
      />
      <kbd className="pointer-events-none absolute right-2 rounded-sm border px-1.5 text-xs text-muted-foreground">
        /
      </kbd>
    </div>
  );
}
