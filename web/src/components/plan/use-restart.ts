import { useState } from "react";

import { usePrepareOnType } from "@/api/prepare-queries";
import type { ChatSource, Rest } from "@/components/plan/chat-source";
import { useAttachments } from "@/components/plan/use-attachments";
import { useComposing } from "@/components/plan/use-composing";
import type { QuestionAnswer } from "@/lib/chat-questions";

/**
 * The message of a chat with no run going: its field, starting with what was handed over or, afresh, its default
 * message, and its Send. `rest`: where the chat stands; none before its first message.
 */
export function useRestart(source: ChatSource, rest?: Rest) {
  const { project, restart } = source;
  const attached = useAttachments(project);
  const afresh = rest === undefined || rest === "afresh";
  const [composing, setComposing] = useComposing(source.handed, afresh ? restart.first : "");
  const [picked, setPicked] = useState<string>(); // the model picker's
  const [message, setMessage] = useState<"sent" | "refused">();
  const type = usePrepareOnType(project, restart.prepares(rest), setComposing);
  const send = (text: string, answers: QuestionAnswer[] = []) => {
    setComposing(text); // kept until the chat's run takes over the page, or the message is refused
    setMessage("sent");
    source.onSent?.();
    const files = attached.take();
    restart.send({ text, answers, files, choice: picked }, () => {
      attached.putBack(files);
      setMessage("refused");
    });
  };
  return { composing, attached, picked, setPicked, type, send, message };
}
