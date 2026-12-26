import type { ToolSelection } from './tool-choices';

/** Things to ask, the ones that need a tool first. They show what Jarvis can do on this PC. */
const EXAMPLES: { text: string; tool?: string }[] = [
  { text: 'Play some lo-fi music', tool: 'play_background_music' },
  { text: 'Add milk to my shopping list', tool: 'quick_list_add' },
  { text: 'Open the Downloads folder', tool: 'open_on_pc' },
  { text: 'Will it rain in Paris tomorrow?', tool: 'weather' },
  { text: 'Search the web for new sci-fi films', tool: 'web_search' },
  { text: 'Help me plan my day' },
  { text: 'Summarise something I paste here' },
  { text: 'Help me think through an idea' },
];

/** The examples that will work: those that need a tool only while Jarvis is using it. */
export function askExamples(selection: ToolSelection | null): string[] {
  const inUse = new Set(
    selection?.agent_uses_tools ? selection.tools.filter((tool) => tool.running).map((tool) => tool.name) : [],
  );
  return EXAMPLES.filter(({ tool }) => !tool || inUse.has(tool)).map(({ text }) => text);
}
