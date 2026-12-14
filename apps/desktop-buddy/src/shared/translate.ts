/** Languages the bubble can translate into, and what Jarvis's /v1/translate routes send back. */

import contract from './client-contract.json';

export const TRANSLATE_LANGUAGES: readonly { code: string; name: string }[] =
  contract.translate.languages;

export const DEFAULT_TRANSLATE_TO: string = contract.translate.defaultTarget;

/** Longest text sent for a word lookup; Jarvis refuses longer ones. */
export const MAX_LOOKUP_CHARS: number = contract.translate.maxLookupChars;

export function languageName(code: string): string {
  return TRANSLATE_LANGUAGES.find((l) => l.code === code)?.name ?? code;
}

export interface LookupResult {
  text: string;
  translation: string;
  source: string;
  target: string;
  switched: boolean;
  translit: string;
  src_translit: string;
  meanings: { pos: string; terms: { word: string; back: string[] }[] }[];
  definitions: { pos: string; entries: { gloss: string; example: string }[] }[];
  examples: string[];
}

export interface TextResult {
  text: string;
  source: string;
  target: string;
  switched: boolean;
}

/** The word or phrase a double-click picked, if it is worth looking up. */
export function wordToLookUp(selection: string): string | null {
  const text = selection.replace(/\s+/g, ' ').trim();
  if (!text || text.length > 80 || !/\p{L}/u.test(text)) return null;
  return text;
}
