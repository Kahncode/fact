import { textLines } from "@/lib/chat-text";

/**
 * A text in mono with its lines numbered. The numbers are one column beside the text, not a mark on each line, so a
 * long log is two pieces of text and what is selected is the text alone. Phrasing content: a reply's paragraph holds it.
 */
export function NumberedText({ text }: { text: string }) {
  const numbers = textLines(text).map((_, index) => index + 1);
  return (
    <span className="flex w-max min-w-full font-mono text-xs leading-5 whitespace-pre">
      <span
        aria-hidden="true"
        className="sticky left-0 min-w-9 bg-paper-sunken py-3 pr-2 pl-3 text-muted-foreground select-none"
      >
        {numbers.join("\n")}
      </span>
      <span className="py-3 pr-3">{text}</span>
    </span>
  );
}
