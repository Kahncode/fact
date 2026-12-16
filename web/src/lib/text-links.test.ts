import { expect, test } from "vitest";

import { splitLinks } from "@/lib/text-links";

const JOB = "https://github.com/o/r/actions/runs/4/job/5";

test.each([
  [`- test (1/2): ${JOB}\n- images`, ["- test (1/2): ", { url: JOB }, "\n- images"]],
  // the sentence's own punctuation and brackets stay out of the address, the address's own stay in
  [`failed (${JOB}):`, ["failed (", { url: JOB }, "):"]],
  [`See ${JOB}.`, ["See ", { url: JOB }, "."]],
  ["https://x.io/a_(b)?q=1,2#c", [{ url: "https://x.io/a_(b)?q=1,2#c" }]],
  // a key beside an address is still a task; one inside it is part of it
  [
    "gh:o/r#1 https://x.io/gh:o/r#2",
    [{ key: "gh:o/r#1", text: "gh:o/r#1" }, " ", { url: "https://x.io/gh:o/r#2" }],
  ],
  ["https:// and javascript:alert(1)", ["https:// and javascript:alert(1)"]],
])("splitLinks finds the links in %j", (text, expected) => {
  expect(splitLinks(text)).toEqual(expected);
});
