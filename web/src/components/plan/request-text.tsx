import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";

// What an agent asks to do in fact, or did, in fact's own words (docs/spec/chat-access.md, How it asks): on its card
// (`RequestCard`) and in its row of the conversation (`requestRows`).

type ChatRequest = Schemas["ChatRequestOut"];

/** `text`, the object linked where `{}` marks it. */
export function RequestText({ text, object }: { text: string; object: ChatRequest["object"] }) {
  const [before, ...after] = text.split("{}");
  return (
    <>
      {before}
      {after.length > 0 &&
        object &&
        (object.url ? (
          <Link to={object.url} className="text-sage-ink hover:underline">
            {object.text}
          </Link>
        ) : (
          object.text
        ))}
      {after.join("")}
    </>
  );
}
