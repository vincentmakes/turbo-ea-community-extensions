// Translation bundles for the extension. English is the source language; the
// other bundles follow Turbo EA's own language list: the built-in locales
// (de, fr, es, it, pt, zh, ru, da, ar) plus the community languages Dutch
// (nl) and Swedish (sv). The extension always follows Turbo EA's language
// setting; there is no separate language picker on the page.
import ar from "./ar.js";
import da from "./da.js";
import de from "./de.js";
import en from "./en.js";
import es from "./es.js";
import fr from "./fr.js";
import it from "./it.js";
import nl from "./nl.js";
import pt from "./pt.js";
import ru from "./ru.js";
import sv from "./sv.js";
import zh from "./zh.js";

export const BUNDLES = { en, nl, sv, de, fr, es, it, pt, zh, ru, da, ar };
export const LANGS = ["en", "nl", "sv", "de", "fr", "es", "it", "pt", "zh", "ru", "da", "ar"];

/** The app language currently in use, from Turbo EA's own locale storage. */
export function appLocale() {
  try {
    return window.localStorage.getItem("turboea-locale") || "en";
  } catch {
    return "en";
  }
}

/** Pick the bundle for a language tag: "nl", "nl-NL" → nl; otherwise en. */
export function bundleLang(locale) {
  const lang = String(locale || "en").toLowerCase().split("-")[0];
  return BUNDLES[lang] ? lang : "en";
}

/**
 * Translate a key with the given bundle.
 * Falls back to English when the key is missing from the bundle.
 */
export function translate(bundle, key) {
  const value = bundle && bundle[key];
  if (value !== undefined) return value;
  return en[key] !== undefined ? en[key] : key;
}
