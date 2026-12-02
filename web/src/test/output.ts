import { sse } from "msw";

// A step attempt's output stream (`GET /api/v1/runs/<run>/stages/<stage>/attempts/<n>/output/<name>/stream`) as the
// API sends it: `output` events
// carrying the text and the offset to resume from, then `end` unless the step is still running.

export type SendOutput = (text: string) => void;

export function serveOutput(name: "log" | "transcript", chunks: string[], ended = true) {
  let connected: (send: SendOutput) => void = () => undefined;
  const live = new Promise<SendOutput>((resolve) => {
    connected = resolve;
  });
  const url = `${window.location.origin}/api/v1/runs/:runId/stages/:stageId/attempts/:attempt/output/${name}/stream`;
  return {
    handler: sse<{ output: string; end: string }>(url, ({ client }) => {
      let offset = 0;
      const send = (text: string) => {
        offset += new TextEncoder().encode(text).length;
        client.send({
          event: "output",
          id: String(offset),
          data: JSON.stringify({ offset, text }),
        });
      };
      chunks.forEach(send);
      if (ended) client.send({ event: "end", data: "{}" });
      connected(send);
    }),
    live,
  };
}
