import { api } from "@/api/client";
import { done, refusal } from "@/api/refusal";
import type { ChatFile } from "@/lib/chat-files";

// The files a person attaches to a chat's message (docs/spec/chat-files.md, What a person attaches): each is uploaded
// before the message, whose request then names their ids (`fileIds`).

/** An attached file once uploaded, with the person's own copy to draw until the conversation has it. */
export type SentFile = ChatFile & { local: File };

/** The ids a message's request sends. */
export function fileIds(files: readonly SentFile[] = []): string[] {
  return files.map((file) => file.id);
}

/** What an answer's body says, when it is JSON. */
function parsed(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

/**
 * Upload a file; `onProgress` hears its share sent, 0 to 1. `XMLHttpRequest` and not the typed client: `fetch` does not
 * say how much of a body was sent. Aborting `signal` rejects it.
 */
export function uploadChatFile(
  project: string,
  file: File,
  onProgress: (share: number) => void,
  signal: AbortSignal,
): Promise<ChatFile> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    const query = new URLSearchParams({ name: file.name || "file" });
    const path = `/api/v1/projects/${encodeURIComponent(project)}/chat/files?${query.toString()}`;
    request.open("POST", path);
    request.setRequestHeader("Content-Type", file.type || "application/octet-stream");
    request.upload.onprogress = ({ loaded, total }) => {
      if (total > 0) onProgress(loaded / total);
    };
    request.onload = () => {
      const answer = parsed(request.responseText);
      if (request.status === 201) resolve(answer as ChatFile);
      else reject(refusal(answer, request));
    };
    request.onerror = () => {
      reject(new Error("the upload did not go through"));
    };
    request.onabort = () => {
      reject(new Error("the upload was stopped"));
    };
    signal.addEventListener("abort", () => {
      request.abort();
    });
    request.send(file);
  });
}

/** Drop an uploaded file no message sent. */
export function deleteChatFile(project: string, id: string): Promise<void> {
  return done(
    api.DELETE("/api/v1/projects/{project}/chat/files/{file_id}", {
      params: { path: { project, file_id: id } },
    }),
  );
}
