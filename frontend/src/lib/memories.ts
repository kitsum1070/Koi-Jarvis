import { apiFetch } from './api';

export type MemoryPlace = 'learned' | 'saved' | 'profile' | 'notes';

export interface Memory {
  id: string;
  text: string;
  /** Seconds since 1970, or null where the date is not kept. */
  created_at: number | null;
  /** Kept out of replies because the text looked unsafe. */
  held_back: boolean;
}
export interface MemoryGroup {
  place: MemoryPlace;
  /** Whether the server puts these into replies. */
  in_use: boolean;
  /** The file is too long for the prompt, so replies see only some of it. */
  read_in_part: boolean;
  /** False when the server could not read this place. */
  readable: boolean;
  memories: Memory[];
}
export interface Memories {
  /** Whether Jarvis picks up memories from chats. */
  learning: boolean;
  places: MemoryGroup[];
  /** Files whose text is in the same search index as saved text. */
  files: { name: string; passages: number }[];
}

/** The memory had already been deleted, here or somewhere else. */
export class MemoryGoneError extends Error {}

async function request(path: string, init: RequestInit): Promise<Response> {
  try {
    return await apiFetch('/v1/memories' + path, init);
  } catch {
    throw new Error('Jarvis is not reachable. Check that it is running.');
  }
}

async function detail(response: Response): Promise<string | undefined> {
  const body = await response.json().catch(() => null) as { detail?: unknown } | null;
  return typeof body?.detail === 'string' ? body.detail : undefined;
}

export async function fetchMemories(): Promise<Memories> {
  const response = await request('', {});
  if (response.ok) {
    const body = await response.json().catch(() => null) as Memories | null;
    // A server without this feature answers with the dashboard's own page.
    if (Array.isArray(body?.places)) return body;
  }
  if (response.ok || response.status === 404) throw new Error('Restart Jarvis to see what it remembers.');
  throw new Error(await detail(response) ?? 'Could not load the memories. Try again.');
}

export async function deleteMemory(place: MemoryPlace, id: string): Promise<void> {
  const response = await request(`/${place}/${encodeURIComponent(id)}`, { method: 'DELETE' });
  if (response.status === 404) throw new MemoryGoneError('This memory was already gone.');
  if (!response.ok) throw new Error(await detail(response) ?? 'Could not delete this memory. Try again.');
}

export function countMemories(memories: Memories): number {
  return memories.places.reduce((sum, group) => sum + group.memories.length, 0);
}

export function withoutMemory(memories: Memories, place: MemoryPlace, id: string): Memories {
  return {
    ...memories,
    places: memories.places.map((group) => group.place !== place ? group : {
      ...group,
      memories: group.memories.filter((memory) => memory.id !== id),
    }),
  };
}

/** The groups with only the memories that contain every word of the query. */
export function searchMemories(groups: MemoryGroup[], query: string): MemoryGroup[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return groups;
  return groups.map((group) => ({
    ...group,
    memories: group.memories.filter((memory) => {
      const text = memory.text.toLowerCase();
      return words.every((word) => text.includes(word));
    }),
  }));
}

/** The start of a memory on one line, for button names and questions. */
export function shortText(text: string, length = 80): string {
  const line = Array.from(text.replace(/\s+/g, ' ').trim());
  return line.length <= length ? line.join('') : line.slice(0, length).join('').trimEnd() + '…';
}

export const plural = (count: number, one: string, many: string) =>
  `${count.toLocaleString()} ${count === 1 ? one : many}`;
