import { type KeyboardEvent } from 'react';
import { useNavigate } from 'react-router';
import { ArrowUp } from 'lucide-react';
import { useDraft } from '../lib/chat-drafts';
import { prepareChatDraft } from '../lib/open-chat-draft';
import { TodaySummary } from '../components/Dashboard/TodaySummary';
import { IgDigestCard } from '../components/Dashboard/IgDigestCard';
import { DailyOverview } from '../components/Dashboard/DailyOverview';
import { readyModel } from '../lib/ready-model';
import { greeting } from '../lib/greeting';
import '../components/Dashboard/dashboard.css';
import './settings-page.css';

export function DashboardPage() {
  const navigate = useNavigate();
  const [draft, setDraft] = useDraft('dashboard-ask');
  const now = new Date();
  const ask = () => {
    if (!draft.trim()) return;
    prepareChatDraft(draft, { send: true });
    setDraft('');
    navigate('/');
  };
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    ask();
  };
  return (
    <div className="dash">
      <div className="dash-inner">
        <header>
          <h1>{greeting()}</h1>
          <p className="dash-date">{now.toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })}</p>
        </header>
        <section aria-label="Ask Jarvis">
          <form className="dash-ask" onSubmit={(event) => { event.preventDefault(); ask(); }}>
            <textarea value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={onKeyDown} onFocus={readyModel}
              rows={1} aria-label="Ask Jarvis" placeholder="Ask Jarvis anything" />
            <button type="submit" disabled={!draft.trim()} aria-label="Ask" title="Ask"><ArrowUp size={18} /></button>
          </form>
        </section>
        <TodaySummary listsAreNear />
        <DailyOverview />
        <IgDigestCard hideWhenEmpty />
      </div>
    </div>
  );
}
