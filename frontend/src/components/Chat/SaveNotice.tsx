import { useAppStore } from '../../lib/store';

const PROBLEMS = {
  waiting: ['Not saved yet', 'Jarvis did not accept the latest messages. They are kept in this browser and sent again until it does.'],
  'page-only': ['Not saved yet', 'Jarvis did not accept the latest messages, and this browser has no room to keep them. Leave this page open until this notice goes away.'],
  deleted: ['This chat was deleted', 'It was deleted in another tab or browser. What you still see here is not saved.'],
} as const;

/** Says when the open chat is not safely with Jarvis. Goes away by itself once it is. */
export function SaveNotice() {
  const problem = useAppStore((s) => s.saveProblem);
  if (!problem) return null;
  const [title, text] = PROBLEMS[problem];
  return (
    <div role="status" className="mb-2 rounded-lg border border-[var(--color-error)] p-3 text-sm">
      <p className="font-medium">{title}</p>
      <p>{text}</p>
    </div>
  );
}
