import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  languageName,
  lookupWord,
  speechLang,
  translateText,
  TRANSLATE_LANGUAGES,
  wordBounds,
} from './translate';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('wordBounds', () => {
  it('finds the English word around an offset', () => {
    const text = 'The answer is ambiguous, sadly.';
    const at = text.indexOf('bigu');
    expect(text.slice(...Object.values(wordBounds(text, at)!))).toBe('ambiguous');
  });

  it('ignores spaces and punctuation', () => {
    expect(wordBounds('one, two', 3)).toBeNull();
    expect(wordBounds('one, two', 4)).toBeNull();
  });
});

describe('languages', () => {
  it('names the offered languages and falls back to Intl for others', () => {
    expect(languageName('zh-HK')).toBe('Chinese (Hong Kong)');
    expect(languageName('nl')).toBe('Dutch');
    expect(new Set(TRANSLATE_LANGUAGES.map((l) => l.code)).size).toBe(TRANSLATE_LANGUAGES.length);
  });

  it('reads English in a British voice and Cantonese in a Hong Kong one', () => {
    expect(speechLang('en')).toBe('en-GB');
    expect(speechLang('yue')).toBe('zh-HK');
    expect(speechLang('ja')).toBe('ja');
  });
});

describe('server calls', () => {
  it('posts JSON to the lookup route and caches the answer', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ translation: '模糊的' }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    vi.stubGlobal('localStorage', { getItem: () => null });
    const first = await lookupWord(' unusualword ', 'zh-TW');
    await lookupWord('unusualword', 'zh-TW');
    expect(first.translation).toBe('模糊的');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('/v1/translate/lookup');
    expect(init.method).toBe('POST');
    expect(JSON.parse(String(init.body))).toEqual({ text: 'unusualword', target: 'zh-TW' });
  });

  it('shows the server message and forgets failures', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Google Translate did not answer.' }), { status: 502 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ text: '你好' }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    vi.stubGlobal('localStorage', { getItem: () => null });
    await expect(translateText('Hello there', 'zh-TW')).rejects.toThrow('Google Translate did not answer.');
    await expect(translateText('Hello there', 'zh-TW')).resolves.toMatchObject({ text: '你好' });
  });

  it('asks for a restart when the server has no translation routes yet', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{"detail":"Not Found"}', { status: 404 })));
    vi.stubGlobal('localStorage', { getItem: () => null });
    await expect(lookupWord('anotherword', 'zh-TW')).rejects.toThrow('Restart Jarvis');
  });
});
