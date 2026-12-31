import { useEffect, useRef, useState } from "react";

import { deleteChatFile, uploadChatFile, type SentFile } from "@/api/chat-uploads";
import { reasonOf } from "@/api/refusal";
import type { ChatFile } from "@/lib/chat-files";

// The files attached to the message a composer holds (docs/spec/chat-files.md, What a person attaches): each uploads as
// soon as it is attached, leaves with the message (`take`) and comes back when the message is refused (`putBack`). One
// that cannot be attached is left out, its reason kept for the composer.

const MAX_FILES = 10;
const MAX_BYTES = 20 * 1024 * 1024;
const TOO_MANY = `a message takes at most ${String(MAX_FILES)} files`;

/** One attached file: `stored` once uploaded, until then `share` of it is sent. */
export interface Attachment {
  key: number;
  file: File;
  share: number;
  stored?: ChatFile;
}

/** `project`: where the chat is. The composer's owner holds it, and is a new one for each chat. */
export function useAttachments(project: string) {
  const [files, setFiles] = useState<readonly Attachment[]>([]);
  const [refused, setRefused] = useState<readonly string[]>([]);
  const [sent, setSent] = useState<readonly SentFile[]>([]);
  const uploads = useRef(new Map<number, AbortController>());
  const removed = useRef(new Set<number>()); // while they uploaded
  const keys = useRef(0);
  useEffect(() => {
    const going = uploads.current;
    return () => {
      for (const upload of going.values()) upload.abort();
    };
  }, []);

  const change = (key: number, fields: Partial<Attachment>) => {
    setFiles((now) => now.map((each) => (each.key === key ? { ...each, ...fields } : each)));
  };
  const leave = (key: number) => {
    setFiles((now) => now.filter((each) => each.key !== key));
  };
  const upload = async ({ key, file }: Attachment) => {
    const abort = new AbortController();
    uploads.current.set(key, abort);
    try {
      const onProgress = (share: number) => {
        change(key, { share });
      };
      const stored = await uploadChatFile(project, file, onProgress, abort.signal);
      change(key, { stored });
    } catch (error) {
      leave(key);
      if (removed.current.delete(key)) return;
      const reason = abort.signal.aborted ? "the chat was closed" : reasonOf(error as Error);
      const why = `${file.name} was not attached: ${reason}`;
      setRefused((now) => [...now, why]);
    } finally {
      uploads.current.delete(key);
    }
  };

  const uploading = files.some((each) => !each.stored);
  const over = files.length > MAX_FILES; // a refused message's files came back beside new ones
  return {
    files,
    /** Why each file last attached was left out. */
    refused: over ? [...refused, `Remove some files: ${TOO_MANY}`] : refused,
    uploading,
    /** The files, if any, can go with a message. */
    ready: !uploading && !over,
    /** What the last message took, to draw until the conversation has it. */
    sent,
    add: (chosen: readonly File[]) => {
      const added: Attachment[] = [];
      const left: string[] = [];
      for (const file of chosen) {
        const big = file.size > MAX_BYTES;
        if (big || files.length + added.length >= MAX_FILES)
          left.push(`${file.name} was not attached: ${big ? "it is larger than 20 MB" : TOO_MANY}`);
        else added.push({ key: keys.current++, file, share: 0 });
      }
      setRefused(left);
      setFiles((now) => [...now, ...added]);
      for (const each of added) void upload(each);
    },
    remove: ({ key, stored }: Attachment) => {
      const going = uploads.current.get(key);
      if (going) {
        removed.current.add(key);
        going.abort();
      }
      leave(key);
      setRefused([]);
      // one the API could not delete goes by itself after a day
      if (stored) void deleteChatFile(project, stored.id).catch(() => undefined);
    },
    /** The message is sent: its files leave the composer with it. */
    take: (): readonly SentFile[] => {
      const taken = files.flatMap(({ file, stored }) =>
        stored ? [{ ...stored, local: file }] : [],
      );
      setFiles([]);
      setRefused([]);
      setSent(taken);
      return taken;
    },
    /** The message was refused: its files are back, before any attached since. */
    putBack: (taken: readonly SentFile[]) => {
      const back = taken.map(({ local, ...stored }) => ({
        key: keys.current++,
        file: local,
        share: 1,
        stored,
      }));
      setFiles((now) => [...back, ...now]);
    },
  };
}

export type Attachments = ReturnType<typeof useAttachments>;
