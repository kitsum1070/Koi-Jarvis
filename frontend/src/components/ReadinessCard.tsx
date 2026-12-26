import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { useAppStore } from '../lib/store';
import { checkServerStatus, type ServerStatus } from '../lib/server-status';
import { prepareChatDraft } from '../lib/open-chat-draft';

export function ReadinessCard() {
  const dismissed = useAppStore((s) => s.settings.readinessDismissed);
  const update = useAppStore((s) => s.updateSettings);
  const model = useAppStore((s) => s.selectedModel);
  const models = useAppStore((s) => s.models);
  const [status, setStatus] = useState<ServerStatus | null>(null);
  const navigate = useNavigate();
  useEffect(() => { let active = true; void checkServerStatus().then((s) => { if (active) setStatus(s); }); return () => { active = false; }; }, []);
  if (dismissed) return <button onClick={() => update({ readinessDismissed: false })} className="mb-5 text-sm underline cursor-pointer">Show readiness check</button>;
  const listed = !!model && models.some((item) => item.id === model);
  return <section className="mb-6 rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)] p-4 space-y-2">
    <div className="flex justify-between items-center gap-2"><h2 className="font-semibold">Ready to use Jarvis?</h2>
      <button onClick={() => update({ readinessDismissed: true })} className="text-xs underline cursor-pointer">Dismiss</button></div>
    <p className="text-sm">Server {status ? status.reachability : 'checking'}{status ? ' · Engine ' + status.engine : ''}</p>
    <p className="text-sm">{model ? `Selected model ${model} · ${listed ? 'listed' : 'not in the latest list'}` : 'No model selected'} . Model readiness is confirmed by a successful reply.</p>
    {status?.reachability === 'unreachable' || status?.engine === 'unhealthy' ? <p className="text-sm">Start Jarvis from the launcher, then <button onClick={() => { setStatus(null); void checkServerStatus().then(setStatus); }} className="underline cursor-pointer">check again</button>.</p> : null}
    {!listed && <Link to="/settings?section=assistant" className="text-sm underline text-[var(--color-accent)]">Choose a model</Link>}
    {listed && status?.engine === 'healthy' && <button onClick={() => { prepareChatDraft('What can you help me with?'); navigate('/'); }} className="text-sm underline text-[var(--color-accent)] cursor-pointer">Try a question in Chat</button>}
    <details className="text-sm"><summary className="cursor-pointer">Optional features</summary>
      <div className="mt-2 flex gap-3 flex-wrap"><Link to="/data-sources" className="underline">Data Sources</Link><Link to="/data-sources?tab=messaging" className="underline">Messaging</Link><Link to="/ig-digest" className="underline">IG Digest</Link></div>
    </details>
  </section>;
}
