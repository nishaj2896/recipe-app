import { backupFileName, makeBackup } from "./backup";
import type { BackupData } from "./backup";

/**
 * Hands the backup to the phone's share sheet where it takes files, so it can
 * go to Files, Drive or a chat; elsewhere it downloads (ADR-0016 rule 6). The
 * file never goes to our server. Resolves false if the cook cancelled.
 */
export async function saveBackup(device: BackupData, now = new Date()): Promise<boolean> {
  const name = backupFileName(now);
  const text = `${JSON.stringify(makeBackup(device, now), null, 2)}\n`;
  const file = new File([text], name, { type: "application/json" });
  if (typeof navigator.canShare === "function" && navigator.canShare({ files: [file] })) {
    try {
      await navigator.share({ files: [file], title: name });
      return true;
    } catch (error) {
      // Closing the share sheet is a choice, not a failure.
      if (error instanceof DOMException && error.name === "AbortError") return false;
      // Anything else (a share target that failed): download instead.
    }
  }
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  // Give the browser a moment to start the download before letting go.
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 10_000);
  return true;
}
