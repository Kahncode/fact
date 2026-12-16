## Testing rules

A test is code we pay for on every run, every refactor and every review. It earns its place by catching a mistake that
a reviewer reading the diff would plausibly miss, and that would otherwise reach users or later code. Write the fewest
tests that pin the behavior; when in doubt, leave it out.

These rules are not optional. The repository's own testing rules add to them and win where they differ: before you
write, change, delete or judge a test, read them where its `AGENTS.md` or `CLAUDE.md` says they are (usually
`docs/guides/testing.md`).

### What earns a test

1. **Spec rules**: behavior the spec or the task states as a rule.
2. **Published contracts**: APIs, message payloads, database schema and migrations, writes to outside systems, exit
   codes and machine-readable output.
3. **The golden path of each feature, once**, through its public entry point.
4. **Edge cases of logic that branches**: empty, boundary, limit reached, malformed input, each error path the code
   handles on purpose.
5. **Regressions**: a bug that shipped gets a test that fails without the fix.
6. **Safety invariants**: secrets kept out of logs and arguments, path traversal refused, isolation, determinism.

An acceptance criterion gets a test only when it falls in this list. Otherwise its evidence is a `file:line` or a
command and its output.

### What a reviewer checks by reading

These cost more to keep than they catch:

- Constants, defaults, literal mappings and config values. Committed config gets one test that every file validates.
- Constructing a model, dataclass or enum; field names; getters; one-line glue.
- What a framework already guarantees.
- Wording of messages, comments and tables. Assert the key values a reader relies on (an id, a URL, a status). Text
  that is itself the product gets one golden test per renderer.
- Private helpers already exercised through the public path.
- Exact call order and mock arguments. Assert outcomes and the invariants the spec states.
- Log lines, unless the log is the behavior.

### Shape

- **Wide over many**: wiring and glue are tested through their entry point, in the golden-path test. A unit with real
  logic (parsing, ordering, state machines, limits, time math) gets its own focused tests.
- **One place per behavior**: behavior shared by many callers is tested once, where it is implemented. Variants are one
  parametrized table, not near-copies.
- **Real over mocked**: real database engines, real git repositories, stateful fakes over HTTP. A mock stands in for
  what is slow or outside, and the assertion checks what our code did with its answer, never the answer echoed back.
- **Assert what matters**: as many assertions as the behavior needs, often one, each one a wrong implementation fails.
- **Adjust before adding**: when behavior changes, update or delete the old tests first. A test that no longer earns
  its place is deleted.

### Independent

**Hard rule.** Every test passes alone, in any order and in parallel with any other.

- A test never reads state another test writes. Shared setup is read-only or reset for each test.
- Order is never a fix: no dependencies between tests, no naming to order them, no "runs last".
- Assert from the setup the test owns, never from counts or lists another test can change.
- A test that passes only after another, or fails only beside one, has broken isolation: fix that.

### Deterministic

The same answer on every run, on every OS, under load.

- Time is controlled by an injected clock, a simulated scheduler or an event the test sets. No real sleeps or polling.
- Interleavings are forced with events or barriers. A race the test cannot force is reviewed, not tested.
- Every wait that could hang has its own short timeout.
- Network is localhost fakes only, on a port the OS picks. Files live in the test's temporary folder.
- Inputs are fixed: no current time, random values or ordering luck in assertions.
- A test never downloads a tool or a server.
- **A test that fails once without a code change is flaky.** Fix its cause. Never delete, skip or loosen it, raise its
  timeout or rerun until green: a test goes only when the behavior it pins is gone.

### Paths

Most Windows-only failures are a path spelled differently by the code and the test.

- Temporary paths in tests hold a space and a non-ASCII character, so bad quoting fails everywhere.
- Build expected quoted, escaped or joined paths with the formatter the code uses, or parse the output back. Never
  quote by hand.
- Compare paths as paths, never as strings.
- Code writing a path for another platform is tested with both a Windows and a POSIX path type.

### Processes, files and ports

On Windows a process ends asynchronously and releases what it held later, so an early assertion passes by luck
elsewhere.

- After a kill or stop, wait for the end with a short timeout before asserting it or touching what it held. When the
  code under test ends something, the code does that waiting; a test needing its own retry has found a product bug.
- A test that starts a process ends it, waits for it and closes its pipes.
- Close files before anything may delete or move them.
- Never check a port by connecting to it: assert on its owner having ended.

### Fast

- A unit test runs well under 100 ms. One over a second is a golden path, regression or safety test and earns it.
- Build expensive setup once per module and copy or reset it per test.
- A test of a timeout uses the shortest duration that still proves it.
