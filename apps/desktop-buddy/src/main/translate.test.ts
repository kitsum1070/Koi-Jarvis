import { describe, expect, it, vi } from 'vitest';
import { DEFAULT_TRANSLATE_TO, languageName, MAX_LOOKUP_CHARS } from '@shared/translate';
import { JarvisClient } from './jarvis/client';
import { migrateSettings } from './migrate';

describe('translation settings', () => {
  it('defaults to Hong Kong Chinese for old saved settings', () => {
    const saved = { settingsVersion: 3, theme: 'dark', translateTo: 'zh-TW' } as never;
    const settings = migrateSettings(saved, {});
    expect(settings.translateLanguage).toBe(DEFAULT_TRANSLATE_TO);
    expect(languageName(settings.translateLanguage)).toBe('Chinese (Hong Kong)');
    expect('translateTo' in settings).toBe(false);
  });
});

describe('JarvisClient translation', () => {
  it('posts the word and language to the lookup route', async () => {
    const fetchMock = vi.fn(
      async () => new Response(JSON.stringify({ translation: '模糊的' }), { status: 200 }),
    );
    const client = new JarvisClient({
      baseUrl: () => 'http://127.0.0.1:8123/',
      apiKey: () => 'oj_sk_test',
      fetch: fetchMock as unknown as typeof fetch,
    });
    const result = await client.translateLookup('x'.repeat(MAX_LOOKUP_CHARS + 50), 'zh-TW');
    expect(result.translation).toBe('模糊的');
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('http://127.0.0.1:8123/v1/translate/lookup');
    expect(init.method).toBe('POST');
    expect((init.headers as Record<string, string>)['authorization']).toBe('Bearer oj_sk_test');
    expect(JSON.parse(String(init.body))).toEqual({
      text: 'x'.repeat(MAX_LOOKUP_CHARS),
      target: 'zh-TW',
    });
  });

  it('passes the server message on when Google cannot be reached', async () => {
    const client = new JarvisClient({
      baseUrl: () => 'http://127.0.0.1:8123',
      apiKey: () => '',
      fetch: (async () =>
        new Response(JSON.stringify({ detail: 'Google Translate did not answer.' }), {
          status: 502,
        })) as unknown as typeof fetch,
    });
    await expect(client.translateText('Hello', 'zh-TW')).rejects.toThrow(
      'Google Translate did not answer.',
    );
  });
});
