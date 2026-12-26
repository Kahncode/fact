import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import { api } from "@/api/client";
import { answered, done, refusalText } from "@/api/refusal";
import { http, server } from "@/test/server";

const status = (code: number, statusText = "") => ({ status: code, statusText });

test.each<[string, unknown, number, string]>([
  [
    "a string detail, as it is",
    { detail: "the run is no longer in Temporal" },
    409,
    "the run is no longer in Temporal",
  ],
  [
    "a {message} detail, as it is",
    { detail: { message: "2 dependencies are open", keys: ["a"] } },
    409,
    "2 dependencies are open",
  ],
  [
    "a validation list, each field with its problem",
    {
      detail: [
        {
          loc: ["body", "note"],
          msg: "String should have at most 4000 characters",
          type: "string_too_long",
          ctx: { max_length: 4000 },
        },
        { loc: ["body", "decision"], msg: "Field required", type: "missing" },
      ],
    },
    422,
    "note: at most 4000 characters; decision: required",
  ],
  [
    "a problem it has no words of its own for: Pydantic's",
    {
      detail: [
        { loc: ["query", "limit"], msg: "Input should be a valid integer", type: "int_parsing" },
      ],
    },
    422,
    "limit: Input should be a valid integer",
  ],
  [
    "no words at all: the status with its reason phrase",
    undefined,
    502,
    "the API answered 502 Bad Gateway",
  ],
  [
    "a body that is not JSON, never shown",
    "<html>Bad gateway</html>",
    502,
    "the API answered 502 Bad Gateway",
  ],
  [
    "a detail that is no message, never shown as JSON",
    { detail: { code: 7 } },
    418,
    "the API answered 418",
  ],
])("%s", (_case, error, code, text) => {
  expect(refusalText(error, status(code))).toBe(text);
});

/** A read and a write of the typed client, answered by `answer`. */
function serve(answer: () => Response) {
  server.use(
    http.get("/api/v1/artifacts/{key}", ({ response }) => response.untyped(answer())),
    http.post("/api/v1/auth/logout", ({ response }) => response.untyped(answer())),
  );
  return {
    read: () =>
      api.GET("/api/v1/artifacts/{key}", { params: { path: { key: "note" } }, parseAs: "text" }),
    write: () => api.POST("/api/v1/auth/logout"),
  };
}

test.each(["a note", ""])("answered gives the data, an empty string too: %j", async (body) => {
  const { read } = serve(() => new HttpResponse(body));
  expect(await answered(read())).toBe(body);
});

test("no content is an answer to done, and no data to answered", async () => {
  const { read, write } = serve(() => new HttpResponse(null, { status: 204 }));
  await expect(done(write())).resolves.toBeUndefined();
  await expect(answered(read())).rejects.toThrow("the API answered 204");
});

test.each<[string, () => Response, string]>([
  [
    "with a detail",
    () => HttpResponse.json({ detail: "no such run" }, { status: 404 }),
    "no such run",
  ],
  [
    "with an empty body, for which the client gives no error",
    () => new HttpResponse(null, { status: 502, headers: { "Content-Length": "0" } }),
    "the API answered 502 Bad Gateway",
  ],
])("a refusal %s is thrown, after the words given", async (_case, answer, reason) => {
  const { read, write } = serve(answer);
  await expect(answered(read(), "could not load the note")).rejects.toThrow(
    `could not load the note: ${reason}`,
  );
  await expect(done(write())).rejects.toThrow(reason);
});
