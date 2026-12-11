// The i18n layer: one typed dictionary per locale (`en` is the source of truth), a reactive current
// locale and `t(key, params)`. Reading `t()` inside a template or `$derived` makes it follow a
// language switch at once. See `message.ts` for the message format.
import type { StatusKind, StatusMessage } from "../types";
import { de } from "./de";
import { en, type MessageKey, type Messages } from "./en";
import { es } from "./es";
import { fr } from "./fr";
import { formatMessage, type Params } from "./message";

export type { MessageKey, Messages } from "./en";
export type { Params } from "./message";

export const LOCALES = ["en", "de", "fr", "es"] as const;
export type Locale = (typeof LOCALES)[number];
/** What the Settings window stores: a locale, or `system` (follow the OS language, else English). */
export type LanguagePref = "system" | Locale;
export const LANGUAGE_PREFS: LanguagePref[] = ["system", ...LOCALES];

/** Language names in their own language (never translated). */
export const NATIVE_NAMES: Record<Locale, string> = { en: "English", de: "Deutsch", fr: "Français", es: "Español" };

export const DICTIONARIES: Record<Locale, Messages> = { en, de, fr, es };

/** BCP 47 tag for `Intl`: English stays British (day-month-year, 24 h) as before. */
const INTL_TAGS: Record<Locale, string> = { en: "en-GB", de: "de-DE", fr: "fr-FR", es: "es-ES" };

export function isLocale(value: string): value is Locale {
  return (LOCALES as readonly string[]).includes(value);
}

export function isLanguagePref(value: unknown): value is LanguagePref {
  return typeof value === "string" && (value === "system" || isLocale(value));
}

/** `system` = the first language of the OS list if it is one of ours, else English. */
export function resolveLocale(pref: string | null | undefined, systemLanguages?: readonly string[]): Locale {
  if (pref && isLocale(pref)) return pref;
  const first = (systemLanguages ?? (typeof navigator !== "undefined" ? navigator.languages : []))[0] ?? "";
  const primary = first.toLowerCase().split(/[-_]/)[0];
  return isLocale(primary) ? primary : "en";
}

class I18n {
  locale = $state<Locale>("en");
  pref = $state<LanguagePref>("system");
}
export const i18n = new I18n();

/** Applies the stored preference (`system` is resolved against the OS language). Returns the locale. */
export function applyLanguagePref(pref: string | null | undefined): Locale {
  i18n.pref = isLanguagePref(pref) ? pref : "system";
  i18n.locale = resolveLocale(i18n.pref);
  if (typeof document !== "undefined") document.documentElement.lang = i18n.locale;
  return i18n.locale;
}

/** The `Intl` tag of the current locale. */
export function intlTag(): string {
  return INTL_TAGS[i18n.locale];
}

export function t(key: MessageKey, params?: Params): string {
  return formatMessage(DICTIONARIES[i18n.locale][key], params, i18n.locale);
}

/** Like `t` for a key that may not exist (column keys, signal names): `null` when there is no entry. */
export function tOptional(key: string, params?: Params): string | null {
  const message = (DICTIONARIES[i18n.locale] as Record<string, string>)[key];
  return message === undefined ? null : formatMessage(message, params, i18n.locale);
}

/** A status line that is translated when it is shown, so it follows a language switch. */
export function msg(kind: StatusKind, key: MessageKey, params?: Params): StatusMessage {
  return { kind, text: t(key, params), i18n: { key, params } };
}

/** Text of a status: translated again if it came from `msg`, else as given (backend error text). */
export function statusText(status: StatusMessage): string {
  return status.i18n ? t(status.i18n.key, status.i18n.params) : status.text;
}

/** Display text of a column: translated by key, the core label for keys we do not know (user fields). */
export function columnLabel(key: string, fallback: string): string {
  if (key.startsWith("field:")) return fallback; // user-defined field labels are data
  return tOptional(`col.${key}`) ?? fallback;
}
