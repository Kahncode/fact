import { expect, test } from "vitest";

import { refusalText } from "@/api/refusal";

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
