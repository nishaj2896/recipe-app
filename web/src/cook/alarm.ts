// The sound a timer makes when it ends. Browsers play sound only after a tap,
// so the audio is unlocked by the tap that starts a timer (ADR-0016 rule 4).

let audio: AudioContext | null = null;

/** Call from the tap that starts a timer, so the alarm may sound later. */
export function unlockAlarm(): void {
  if (typeof AudioContext === "undefined") return;
  try {
    audio ??= new AudioContext();
    if (audio.state === "suspended") void audio.resume();
  } catch {
    audio = null;
  }
}

/** Three short beeps, and a buzz on phones that can (not iOS). */
export function soundAlarm(): void {
  // iOS has no vibrate, though TypeScript's types say every browser does.
  if ("vibrate" in navigator) navigator.vibrate([300, 150, 300, 150, 300]);
  if (!audio) return;
  // iOS suspends the audio while the screen is locked; wake it if it can.
  if (audio.state !== "running") void audio.resume();
  const start = audio.currentTime;
  for (let beep = 0; beep < 3; beep += 1) {
    const at = start + beep * 0.4;
    const tone = audio.createOscillator();
    const volume = audio.createGain();
    tone.frequency.value = 880;
    volume.gain.setValueAtTime(0.0001, at);
    volume.gain.exponentialRampToValueAtTime(0.4, at + 0.02);
    volume.gain.exponentialRampToValueAtTime(0.0001, at + 0.3);
    tone.connect(volume).connect(audio.destination);
    tone.start(at);
    tone.stop(at + 0.32);
  }
}
