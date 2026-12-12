/** Languages the bubble can translate into, and what Jarvis's /v1/translate routes send back. */

export const TRANSLATE_LANGUAGES: readonly { code: string; name: string }[] = [
  { code: 'zh-HK', name: 'Chinese (Hong Kong)' },
  { code: 'yue', name: 'Cantonese (spoken)' },
  { code: 'zh-TW', name: 'Chinese (Taiwan)' },
  { code: 'zh-CN', name: 'Chinese (Simplified)' },
  { code: 'en', name: 'English' },
  { code: 'ja', name: 'Japanese' },
  { code: 'ko', name: 'Korean' },
  { code: 'fr', name: 'French' },
  { code: 'de', name: 'German' },
  { code: 'es', name: 'Spanish' },
  { code: 'it', name: 'Italian' },
  { code: 'pt', name: 'Portuguese' },
  { code: 'ru', name: 'Russian' },
  { code: 'ar', name: 'Arabic' },
  { code: 'hi', name: 'Hindi' },
  { code: 'th', name: 'Thai' },
  { code: 'vi', name: 'Vietnamese' },
  { code: 'id', name: 'Indonesian' },
  { code: 'ms', name: 'Malay' },
  { code: 'tl', name: 'Filipino' },
];

export const DEFAULT_TRANSLATE_TO = 'zh-HK';

/** Longest text sent for a word lookup; Jarvis refuses longer ones. */
export const MAX_LOOKUP_CHARS = 600;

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
