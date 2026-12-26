/**
 * The buddy's tools, as offered to the fallback models (Ollama, Gemini,
 * Claude). The tools themselves live in Jarvis: every call is sent to the
 * Jarvis server, so music, Voice Clip and the start page behave the same
 * whichever model asked, and only one music player ever runs.
 *
 * When Jarvis itself is the brain, none of this is used: Jarvis picks and
 * runs its tools on its own.
 */
import type { JarvisClient } from '../jarvis/client';
import { JarvisOfflineError } from '../jarvis/client';
import type { ToolDef } from '../providers/types';

const noArgs = (): ToolDef['parameters'] => ({
  type: 'object',
  properties: {},
  additionalProperties: false,
});

export const TOOLS: ToolDef[] = [
  {
    name: 'add_url_to_startpage',
    description:
      "Add a web link to the user's personal start page. Use when the user asks to add, save, bookmark or put a URL on the start page. Pass group_hint when the user names a group; without one the tool lists the groups so you can pick the best fit and call it again.",
    parameters: {
      type: 'object',
      properties: {
        url: { type: 'string', description: 'The link to add, exactly as the user gave it.' },
        group_hint: {
          type: 'string',
          description: 'Optional. The group or category name for the link.',
        },
      },
      required: ['url'],
      additionalProperties: false,
    },
  },
  {
    name: 'start_voice_clip',
    description:
      'Start the voice clip dictation server so the user can speak into their phone and have the text land on this PC. Use for "voice clip", "start dictation", "voice typing".',
    parameters: noArgs(),
  },
  {
    name: 'stop_voice_clip',
    description: 'Stop the voice clip dictation server.',
    parameters: noArgs(),
  },
  {
    name: 'play_background_music',
    description:
      'Find music on YouTube and play it in the background. Use for "bg music", "play some music", "put on lofi". Leave query empty for the user\'s usual background music.',
    parameters: {
      type: 'object',
      properties: {
        query: {
          type: 'string',
          description:
            'Optional search text or YouTube link, e.g. "rainy jazz cafe". Empty means the default.',
        },
      },
      additionalProperties: false,
    },
  },
  {
    name: 'stop_music',
    description: 'Stop the background music that is playing.',
    parameters: noArgs(),
  },
  {
    name: 'set_music_volume',
    description: 'Set the background music volume from 0 to 100.',
    parameters: {
      type: 'object',
      properties: { volume: { type: 'integer', description: 'Volume from 0 to 100.' } },
      required: ['volume'],
      additionalProperties: false,
    },
  },
];

export interface ToolContext {
  jarvis: JarvisClient;
}

/** Runs one tool in Jarvis and returns its sentence for the model to relay. Throws on failure. */
export async function executeTool(
  name: string,
  args: Record<string, unknown>,
  ctx: ToolContext,
  signal?: AbortSignal,
): Promise<string> {
  if (!TOOLS.some((t) => t.name === name)) throw new Error(`Unknown tool ${name}`);
  try {
    return await ctx.jarvis.runTool(name, args, signal);
  } catch (e) {
    if (e instanceof JarvisOfflineError) {
      throw new Error('Jarvis is not running, so that cannot be done right now.');
    }
    throw e;
  }
}
