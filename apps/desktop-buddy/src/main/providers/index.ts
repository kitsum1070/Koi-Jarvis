import type { ProviderId, SecretName, Settings } from '@shared/types';
import type { JarvisClient } from '../jarvis/client';
import { ClaudeProvider } from './claude';
import { GeminiProvider } from './gemini';
import { JarvisProvider } from './jarvis';
import { OllamaProvider } from './ollama';
import type { Provider } from './types';

export function createProvider(
  id: ProviderId,
  settings: Settings,
  secret: (name: SecretName) => string | null,
  jarvis: JarvisClient,
): Provider {
  switch (id) {
    case 'jarvis':
      return new JarvisProvider(jarvis, settings.models.jarvis.trim());
    case 'ollama':
      return new OllamaProvider(settings.ollamaUrl.replace(/\/$/, ''), settings.models.ollama);
    case 'gemini': {
      const key = secret('gemini');
      if (!key) throw new Error('No Gemini API key saved. Add one in settings.');
      return new GeminiProvider(key, settings.models.gemini);
    }
    case 'claude': {
      const key = secret('claude');
      if (!key) throw new Error('No Claude API key saved. Add one in settings.');
      return new ClaudeProvider(key, settings.models.claude);
    }
  }
}
