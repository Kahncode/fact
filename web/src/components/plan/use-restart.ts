import { useState } from "react";

import { usePrepareOnType } from "@/api/prepare-queries";
import type { ChatSource, Rest } from "@/components/plan/chat-source";
import { useAttachments } from "@/components/plan/use-attachments";
import type { QuestionAnswer } from "@/lib/chat-questions";
import { useUnsent } from "@/lib/unsent";

/**
 * The message of a chat with no run going: its field, starting afresh with its default
 * message, and its Send. `rest`: where the chat stands; none before its first message.
 */
export function useRestart(source: ChatSource, rest?: Rest) {
  const { project, restart } = source;
  const attached = useAttachments(project);
  const afresh = rest === undefined || rest === "afresh";
  const first = afresh ? restart.first : "";
  const [unsent, setUnsent] = useUnsent(first);
  // on its way: shown until the chat's run takes over the page, or the message is refused, and unsent no more
  const [sending, setSending] = useState<string>();
  const [picked, setPicked] = useState<string>(); // the model picker's
  const [message, setMessage] = useState<"sent" | "refused">();
  const type = usePrepareOnType(project, restart.prepares(rest), (typed) => {
    setSending(undefined);
    setUnsent(typed);
  });
  const send = (text: string, answers: QuestionAnswer[] = []) => {
    setSending(text);
    setUnsent(first);
    setMessage("sent");
    const files = attached.take();
    restart.send({ text, answers, files, choice: picked }, () => {
      attached.putBack(files);
      setSending(undefined);
      setUnsent(text);
      setMessage("refused");
    });
  };
  return { composing: sending ?? unsent, attached, picked, setPicked, type, send, message };
}
