import type { UploadFileIdentity, UploadTarget } from "./taskUploadTypes";

export async function uploadKey(
  file: UploadFileIdentity,
  target: UploadTarget,
  uploadToken?: string,
): Promise<string> {
  const identity = JSON.stringify([
    target,
    file.name,
    file.size,
    file.lastModified,
    file.type,
    ...(uploadToken ? [uploadToken] : []),
  ]);
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(identity),
  );
  const fingerprint = Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  return `annotio:upload:v1:${fingerprint}`;
}

export const partHashesKey = (clientUploadId: string) =>
  `annotio:upload:parts:v1:${clientUploadId}`;

export function readPartHashes(clientUploadId: string): Record<string, string> {
  const stored = localStorage.getItem(partHashesKey(clientUploadId));
  return stored ? (JSON.parse(stored) as Record<string, string>) : {};
}

export async function hashPart(blob: Blob): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

export function getFileContentType(file: File): string {
  if (file.type) return file.type;
  const extension = file.name.split(".").pop()?.toLowerCase();
  const contentTypes: Record<string, string> = {
    aac: "audio/aac",
    flac: "audio/flac",
    gif: "image/gif",
    jpeg: "image/jpeg",
    jpg: "image/jpeg",
    m4a: "audio/mp4",
    mp3: "audio/mpeg",
    mp4: "video/mp4",
    pdf: "application/pdf",
    png: "image/png",
    wav: "audio/wav",
    webm: "video/webm",
    webp: "image/webp",
  };
  return contentTypes[extension || ""] || "application/octet-stream";
}

export class UploadPartError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export function uploadPart(url: string, blob: Blob, onProgress: (loaded: number) => void) {
  return new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded);
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(new UploadPartError(`Part upload failed with status ${xhr.status}`, xhr.status));
    };
    xhr.onerror = () => reject(new UploadPartError("Part upload failed due to a network error", 0));
    xhr.onabort = () => reject(new Error("Part upload was canceled"));
    xhr.send(blob);
  });
}
