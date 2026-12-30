// The files a paste or a drop holds.

/** The files dropped; undefined when something else was. */
export function droppedFiles(data: DataTransfer): File[] | undefined {
  return data.types.includes("Files") ? Array.from(data.files) : undefined;
}

/**
 * The files pasted, none when the paste is a text: a spreadsheet's cells come with a picture of them. A file copied in a
 * file manager comes with its name as the text, and is a file.
 */
export function pastedFiles(data: DataTransfer): File[] {
  const files = Array.from(data.files);
  const names = new Set(files.map((file) => file.name));
  const lines = data.getData("text/plain").split(/\r?\n/).filter(Boolean);
  return lines.every((line) => names.has(line)) ? files : [];
}
