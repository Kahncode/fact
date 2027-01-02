- Wait without polling. Run a test run or any other command in the foreground, with a `timeout`, and a subagent in the
  foreground too: the call returns when the work is done. When something must run in the background, wait for it with a
  tool that returns when it ends, never with `sleep` or a loop that reads its output: each round costs a turn and
  overshoots the end.
- Finish what you start. A command or subagent you started in the background is killed when your session ends, its
  output lost. Read each one's result, or stop it, before you give your final answer.
