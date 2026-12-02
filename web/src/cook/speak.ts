// Speaking aloud with the phone's own voice (ADR-0018 rules 3 and 6).
// `speechSynthesis` runs on the device and sends nothing anywhere.

/** Whether this browser can speak. */
export function canSpeak(): boolean {
  return typeof window !== "undefined" && "speechSynthesis" in window;
}

/** Says `text`, cutting off whatever was being said. */
export function speak(text: string): void {
  if (!canSpeak()) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  // The same accent the voice input listens for (pantry/speech.ts).
  utterance.lang = "en-IN";
  window.speechSynthesis.speak(utterance);
}

/**
 * Lets speech play later from a timer. iOS Safari stays silent unless the
 * page has spoken once inside a tap, so a tap that starts a timer calls this:
 * a silent, empty utterance that doesn't cut off anything being read aloud.
 */
export function primeSpeech(): void {
  if (!canSpeak()) return;
  const utterance = new SpeechSynthesisUtterance("");
  utterance.volume = 0;
  window.speechSynthesis.speak(utterance);
}

/** Stops speaking, as when Cook Mode closes. */
export function stopSpeaking(): void {
  if (canSpeak()) window.speechSynthesis.cancel();
}
