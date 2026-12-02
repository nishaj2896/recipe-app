// What to say when the browser won't let the app listen, and how to fix it on
// this kind of phone. Browsers show their own permission prompt only once: after
// "Don't Allow" they refuse silently, so the app has to say where the switch is.

import { isIos } from "../install/install";

/**
 * Why the browser refused: the site's mic permission, speech itself (Dictation
 * off, or an iPhone home-screen app), or no working microphone.
 */
export type BlockedReason = "denied" | "unavailable" | "no-mic";

export type MicDevice = "ios-safari" | "ios-home" | "android" | "android-home" | "other";

/** The device kind, from the browser's own description of itself. */
export function micDevice(
  userAgent: string,
  touchPoints: number,
  installed: boolean,
): MicDevice {
  if (isIos(userAgent, touchPoints)) return installed ? "ios-home" : "ios-safari";
  if (/Android/.test(userAgent)) return installed ? "android-home" : "android";
  return "other";
}

/** One short paragraph: what happened, how to turn it on, and the way round. */
export function micHelp(reason: BlockedReason, device: MicDevice): string {
  if (reason === "no-mic") {
    return "We couldn't reach the microphone. Another app may be using it. Close that app and try again, or type instead.";
  }
  if (device === "ios-home" && reason === "unavailable") {
    return "Voice input doesn't work in the home-screen app on some iPhones. You can speak in Safari instead, but Safari keeps its own pantry and saves, separate from this app. Or type instead.";
  }
  if (device === "ios-safari" && reason === "unavailable") {
    return "Voice input needs Dictation, which looks off on this iPhone. Turn it on in Settings, General, Keyboard, Enable Dictation, then try again. Or type instead.";
  }
  if (device === "ios-safari" || device === "ios-home") {
    return "The microphone is blocked for this site. To allow it, tap the menu button at the left of Safari's address bar (aA on older iPhones), then Website Settings, and set Microphone to Allow. If it's already allowed, turn on Dictation in Settings, General, Keyboard. Or type instead.";
  }
  if (device === "android") {
    return "The microphone is blocked for this site. To allow it, tap the icon left of the web address, then Permissions, and turn Microphone on. Or type instead.";
  }
  if (device === "android-home") {
    return "The microphone is blocked for this app. To allow it, open Chrome, tap ⋮, then Settings, Site settings, Microphone, and allow this site. Or type instead.";
  }
  return "The microphone is blocked for this site. Allow it in your browser's site settings, usually from the icon left of the web address, then try again. Or type instead.";
}
