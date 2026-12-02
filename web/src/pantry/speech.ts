import { useEffect, useRef, useState } from "react";

import type { BlockedReason } from "./micHelp";

/** The slice of the Web Speech API the app uses; TypeScript's DOM lib lacks it. */
interface Recognition extends EventTarget {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

interface RecognitionResultEvent extends Event {
  results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }>;
}

interface RecognitionErrorEvent extends Event {
  error: string;
}

type RecognitionClass = new () => Recognition;

function recognitionClass(): RecognitionClass | undefined {
  const scope = window as unknown as {
    SpeechRecognition?: RecognitionClass;
    webkitSpeechRecognition?: RecognitionClass;
  };
  return scope.SpeechRecognition ?? scope.webkitSpeechRecognition;
}

/**
 * Indian English for any English speaker: it hears "paneer", "jeera" and
 * "toor dal" far better than US or UK English does.
 */
export function speechLanguage(language: string): string {
  return !language || language.toLowerCase().startsWith("en") ? "en-IN" : language;
}

/** Whether the site's mic permission is granted, where the browser can say. */
async function micGranted(): Promise<boolean> {
  try {
    const status = await navigator.permissions.query({
      name: "microphone",
    });
    return status.state === "granted";
  } catch {
    // No Permissions API, or it doesn't know "microphone".
    return false;
  }
}

/** How long a stopped mic may take to report "end" before it is aborted. */
const STOP_GRACE_MS = 1000;

export type Listening =
  | { state: "idle" }
  | { state: "listening"; heard: string }
  | { state: "blocked"; reason: BlockedReason }
  | { state: "failed" };

/**
 * One spoken sentence through the browser's speech recognition. Browsers
 * without it get `supported: false`, and the app shows no mic. `onSentence`
 * gets the final text once the speaker stops.
 */
export function useSpeech(onSentence: (sentence: string) => void) {
  const [listening, setListening] = useState<Listening>({ state: "idle" });
  const current = useRef<Recognition | null>(null);
  const latest = useRef(onSentence);
  useEffect(() => {
    latest.current = onSentence;
  });

  // Leaving the screen mid-sentence delivers nothing: abort() still fires
  // "end", and a late sentence would fill the pantry after the user has gone.
  const left = useRef(false);
  useEffect(
    () => () => {
      left.current = true;
      window.clearTimeout(stopTimer.current);
      current.current?.abort();
    },
    [],
  );

  const stopTimer = useRef<number | undefined>(undefined);
  const finishCurrent = useRef<() => void>(() => undefined);

  const Recognition = recognitionClass();

  function start() {
    if (!Recognition || current.current) return;
    const recognition = new Recognition();
    recognition.lang = speechLanguage(navigator.language);
    recognition.interimResults = true;
    recognition.continuous = false;
    let final = "";
    // Everything on screen, finished or not.
    let shown = "";
    let failed = false;

    recognition.addEventListener("result", (event) => {
      const { results } = event as RecognitionResultEvent;
      let heard = "";
      final = "";
      for (const result of Array.from(results)) {
        const text = result[0]?.transcript ?? "";
        heard += text;
        if (result.isFinal) final += text;
      }
      shown = heard;
      setListening({ state: "listening", heard });
      // One sentence per tap: once it is final, the mic goes off.
      if (final) stop();
    });
    recognition.addEventListener("error", (event) => {
      const { error } = event as RecognitionErrorEvent;
      // Silence ends a turn quietly; anything else is worth saying.
      if (error === "no-speech" || error === "aborted") return;
      failed = true;
      // "not-allowed": the site's mic permission is off. "service-not-allowed":
      // speech itself is, as on an iPhone with Dictation off, or in an iPhone
      // home-screen app. Neither shows a prompt, so each gets its own help.
      if (error === "not-allowed") {
        setListening({ state: "blocked", reason: "denied" });
        // iPhones say "not-allowed" also when Dictation is off. If the site
        // does have the mic, the permission isn't the problem.
        void micGranted().then((granted) => {
          if (granted && !left.current)
            setListening((now) =>
              now.state === "blocked" ? { state: "blocked", reason: "unavailable" } : now,
            );
        });
      } else if (error === "service-not-allowed") {
        setListening({ state: "blocked", reason: "unavailable" });
      } else if (error === "audio-capture") {
        setListening({ state: "blocked", reason: "no-mic" });
      } else {
        setListening({ state: "failed" });
      }
    });
    recognition.addEventListener("end", finish);

    // Runs once, on "end" or when a stop gets no "end" from the browser.
    let done = false;
    function finish() {
      if (done) return;
      done = true;
      window.clearTimeout(stopTimer.current);
      if (current.current === recognition) current.current = null;
      if (failed || left.current) return;
      setListening({ state: "idle" });
      // What the person saw is what they get: a sentence the browser never
      // finished (Safari, or a tap on the mic mid-sentence) still counts.
      const sentence = shown.trim();
      if (sentence) latest.current(sentence);
    }
    finishCurrent.current = finish;

    current.current = recognition;
    setListening({ state: "listening", heard: "" });
    recognition.start();
  }

  /**
   * Turns the mic off now. Some browsers (Safari among them) keep listening
   * after stop() or never fire "end", so the mic is aborted and the turn
   * finished if "end" hasn't come within a moment.
   */
  function stop() {
    const recognition = current.current;
    if (!recognition) return;
    // This session's own finish, so a late timer can't end a newer session.
    const finish = finishCurrent.current;
    window.clearTimeout(stopTimer.current);
    // Set before stop(): an "end" fired inside stop() clears it straight away.
    stopTimer.current = window.setTimeout(() => {
      recognition.abort();
      finish();
    }, STOP_GRACE_MS);
    recognition.stop();
  }

  return { supported: Recognition !== undefined, listening, start, stop };
}
