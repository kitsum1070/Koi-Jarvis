import { preloadModel } from './api';
import { useAppStore } from './store';

/** Once loaded a model stays for a while, so asking for every message would be pointless. */
const ASK_AGAIN_MS = 5 * 60_000;
let asked = { model: '', at: -Infinity };

/**
 * Has the server load the model someone is about to write to, so that their
 * message does not wait for it. Silent: a message still works if this fails.
 */
export function readyModel(): void {
  const { selectedModel, modelLoading, models } = useAppStore.getState();
  if (!selectedModel || modelLoading) return;
  if (asked.model === selectedModel && Date.now() - asked.at < ASK_AGAIN_MS) return;
  asked = { model: selectedModel, at: Date.now() };
  const owner = models.find((model) => model.id === selectedModel)?.owned_by;
  preloadModel(selectedModel, owner).catch(() => { asked = { model: '', at: -Infinity }; });
}
