/**
 * Text whose backticked parts are code, as the API writes a machine's or a pool's name: `studio-mac` reads as a <code>
 * span. A text with an unmatched backtick, as an error sent as it is may hold, stays as it is.
 */
export function CodeSpans({ text }: { text: string }) {
  const parts = text.split("`");
  if (parts.length % 2 === 0) return text;
  return (
    <>
      {parts.map((part, index) =>
        // the parts never reorder: their position is their identity
        index % 2 === 1 ? <code key={index}>{part}</code> : part,
      )}
    </>
  );
}
