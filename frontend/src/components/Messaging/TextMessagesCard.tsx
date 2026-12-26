import { useEffect, useState, type ReactNode } from 'react';
import { toast } from 'sonner';
import {
  bindAgentChannel,
  restartAgentChannel,
  sendblueHealth,
  sendblueRegisterWebhook,
  sendblueTest,
  sendblueVerify,
  type ChannelBinding,
} from '../../lib/api';
import { CHANNEL_PAUSED } from '../../lib/messaging-channels';

interface Keys {
  id: string;
  secret: string;
}

const BUTTON = 'px-3 py-1.5 rounded-md text-xs cursor-pointer disabled:opacity-50 disabled:cursor-default';
const PRIMARY = { background: 'var(--color-accent)', color: 'var(--color-on-accent)', fontWeight: 600 };
const SECONDARY = { border: '1px solid var(--color-border)', color: 'var(--color-text-secondary)' };
const FIELD = 'jarvis-field w-full mt-1 text-sm';

const message = (error: unknown) => (error instanceof Error ? error.message : 'Something went wrong. Try again.');

/** Setup and status of iMessage and SMS, which go through a SendBlue account. */
export function TextMessagesCard({ agentId, binding, paused = false, onChanged, onRemove }: {
  agentId: string;
  binding?: ChannelBinding;
  /** The agent is paused, so nothing is wrong with the connection. */
  paused?: boolean;
  onChanged: () => void;
  onRemove: (bindingId: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [ready, setReady] = useState<boolean | null>(null);
  const [reconnecting, setReconnecting] = useState(false);

  useEffect(() => {
    if (!binding) return;
    let current = true;
    sendblueHealth().then((health) => { if (current) setReady(health.ready); }).catch(() => {});
    return () => { current = false; };
  }, [binding]);

  const reconnect = async () => {
    if (!binding) return;
    setReconnecting(true);
    try {
      await restartAgentChannel(agentId, binding.id);
    } catch (error) {
      toast.error('Could not reconnect iMessage and SMS', { description: message(error) });
    } finally {
      setReconnecting(false);
      onChanged();
    }
  };

  const number = String(binding?.config?.from_number ?? '');
  const down = Boolean(binding) && ready === false && !paused;
  return (
    <TextMessagesView
      number={binding ? number : null}
      down={down}
      paused={paused}
      open={open}
      onToggle={() => setOpen((value) => !value)}
      actions={binding && (
        <>
          {down && (
            <button type="button" className={BUTTON} style={PRIMARY} disabled={reconnecting} onClick={() => void reconnect()}>
              {reconnecting ? 'Reconnecting...' : 'Reconnect'}
            </button>
          )}
          <button type="button" className={BUTTON} style={SECONDARY} onClick={() => onRemove(binding.id)}>Remove</button>
        </>
      )}
    >
      {binding
        ? (
          <TextMessagesDetails
            keys={{ id: String(binding.config?.api_key_id ?? ''), secret: String(binding.config?.api_secret_key ?? '') }}
            number={number}
          />
        )
        : <TextMessagesSetup agentId={agentId} onConnected={onChanged} />}
    </TextMessagesView>
  );
}

/** `number` is null until text messages are set up. */
export function TextMessagesView({ number, down, paused = false, open, onToggle, actions, children }: {
  number: string | null;
  down: boolean;
  paused?: boolean;
  open: boolean;
  onToggle: () => void;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  const active = number !== null;
  const status = !active
    ? 'Text the assistant from any phone'
    : paused ? CHANNEL_PAUSED : down ? `Not connected (${number})` : `Active: text ${number || 'your number'} to chat`;
  return (
    <div
      className="rounded-lg mb-2.5 overflow-hidden"
      style={{
        background: 'var(--color-bg-secondary)',
        border: active
          ? '1px solid color-mix(in srgb, var(--color-success) 22%, transparent)'
          : '1px dashed var(--color-border)',
      }}
    >
      <div className="flex flex-wrap items-center gap-2 px-3.5 py-3">
        <span aria-hidden="true" className="text-lg">{'\uD83D\uDCF1'}</span>
        <div className="flex-1 min-w-40">
          <div className="text-sm font-semibold">iMessage and SMS</div>
          <div
            className="text-xs"
            style={{ color: !active ? 'var(--color-text-secondary)' : down || paused ? 'var(--color-warning)' : 'var(--color-success)' }}
          >
            {status}
          </div>
        </div>
        <button
          type="button"
          className={BUTTON}
          style={active || open ? SECONDARY : PRIMARY}
          aria-expanded={open}
          onClick={onToggle}
        >
          {active ? (open ? 'Close' : 'Details') : (open ? 'Cancel' : 'Set Up')}
        </button>
        {actions}
      </div>
      {open && (
        <div className="p-3.5 text-sm space-y-4" style={{ borderTop: '1px solid var(--color-border)', background: 'var(--color-bg)' }}>
          {children}
        </div>
      )}
    </div>
  );
}

function OutsideLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="underline" style={{ color: 'var(--color-accent)' }}>{children}</a>
  );
}

function Problem({ text }: { text: string }) {
  return text ? <p role="alert" className="text-xs" style={{ color: 'var(--color-error)' }}>{text}</p> : null;
}

function TextMessagesSetup({ agentId, onConnected }: { agentId: string; onConnected: () => void }) {
  const [keys, setKeys] = useState<Keys>({ id: '', secret: '' });
  // The numbers of the account, once SendBlue has accepted the keys.
  const [numbers, setNumbers] = useState<string[] | null>(null);
  const [number, setNumber] = useState('');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState('');

  const attempt = async (work: () => Promise<void>) => {
    setBusy(true);
    setProblem('');
    try {
      await work();
    } catch (error) {
      setProblem(message(error));
    } finally {
      setBusy(false);
    }
  };

  const check = () => attempt(async () => {
    const found = await sendblueVerify(keys.id.trim(), keys.secret.trim());
    if (!found.valid) throw new Error('SendBlue did not accept these keys.');
    setNumbers(found.numbers);
    setNumber(found.numbers[0] ?? '');
  });

  const connect = () => attempt(async () => {
    await bindAgentChannel(agentId, 'sendblue', {
      api_key_id: keys.id.trim(),
      api_secret_key: keys.secret.trim(),
      from_number: number.trim(),
    });
    onConnected();
  });

  if (numbers === null) {
    return (
      <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); void check(); }}>
        <p>
          Sign up at <OutsideLink href="https://dashboard.sendblue.com/company-signup">SendBlue</OutsideLink>, then copy the key and
          secret from <OutsideLink href="https://dashboard.sendblue.co/api-credentials">API Credentials</OutsideLink>.
        </p>
        <label className="block text-xs">API Key ID
          <input className={FIELD} value={keys.id} onChange={(e) => setKeys({ ...keys, id: e.target.value })} />
        </label>
        <label className="block text-xs">API Secret Key
          <input className={FIELD} type="password" autoComplete="off" value={keys.secret} onChange={(e) => setKeys({ ...keys, secret: e.target.value })} />
        </label>
        <Problem text={problem} />
        <button className={BUTTON} style={PRIMARY} disabled={busy || !keys.id.trim() || !keys.secret.trim()}>
          {busy ? 'Checking...' : 'Check keys'}
        </button>
      </form>
    );
  }

  return (
    <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); void connect(); }}>
      {numbers.length > 0
        ? (
          <label className="block text-xs">Number people will text
            <select className={FIELD} value={number} onChange={(e) => setNumber(e.target.value)}>
              {numbers.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
        )
        : (
          <label className="block text-xs">Number people will text
            <input className={FIELD} type="tel" placeholder="+1XXXXXXXXXX" value={number} onChange={(e) => setNumber(e.target.value)} />
            <span className="block mt-1" style={{ color: 'var(--color-text-secondary)' }}>
              Copy it from "Send from" in the SendBlue dashboard. Free accounts share one number.
            </span>
          </label>
        )}
      <Problem text={problem} />
      <div className="flex gap-2">
        <button type="button" className={BUTTON} style={SECONDARY} disabled={busy} onClick={() => { setNumbers(null); setProblem(''); }}>Back</button>
        <button className={BUTTON} style={PRIMARY} disabled={busy || number.trim().length < 10}>{busy ? 'Connecting...' : 'Connect'}</button>
      </div>
    </form>
  );
}

function TextMessagesDetails({ keys, number }: { keys: Keys; number: string }) {
  const [address, setAddress] = useState(window.location.protocol === 'https:' ? window.location.origin : '');
  const [webhook, setWebhook] = useState<'idle' | 'busy' | 'done'>('idle');
  const [webhookProblem, setWebhookProblem] = useState('');
  const [phone, setPhone] = useState('');
  const [test, setTest] = useState<'idle' | 'busy' | 'done'>('idle');
  const [testProblem, setTestProblem] = useState('');

  const register = async () => {
    setWebhook('busy');
    setWebhookProblem('');
    try {
      await sendblueRegisterWebhook(keys.id, keys.secret, `${address.trim().replace(/\/+$/, '')}/webhooks/sendblue`);
      setWebhook('done');
    } catch (error) {
      setWebhook('idle');
      setWebhookProblem(message(error));
    }
  };

  const sendTest = async () => {
    setTest('busy');
    setTestProblem('');
    try {
      await sendblueTest(keys.id, keys.secret, number, phone.trim());
      setTest('done');
    } catch (error) {
      setTest('idle');
      setTestProblem(message(error));
    }
  };

  return (
    <>
      <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); void register(); }}>
        <h3 className="text-sm font-semibold">Receive texts</h3>
        <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>
          SendBlue needs a public address to reach this PC. Run <code>ngrok http {window.location.port || '8000'}</code> (<OutsideLink href="https://ngrok.com/download">get ngrok</OutsideLink>)
          and paste the https address it shows. Register again whenever that address changes.
        </p>
        <div className="flex flex-wrap gap-2">
          <input
            className="jarvis-field flex-1 min-w-48 text-sm"
            aria-label="Public address"
            placeholder="https://abc123.ngrok-free.app"
            value={address}
            onChange={(e) => { setAddress(e.target.value); setWebhook('idle'); }}
          />
          <button className={BUTTON} style={PRIMARY} disabled={!address.trim() || webhook !== 'idle'}>
            {webhook === 'busy' ? 'Registering...' : webhook === 'done' ? 'Registered' : 'Register'}
          </button>
        </div>
        <Problem text={webhookProblem} />
      </form>
      <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); void sendTest(); }}>
        <h3 className="text-sm font-semibold">Send a test message</h3>
        <div className="flex flex-wrap gap-2">
          <input
            className="jarvis-field flex-1 min-w-48 text-sm"
            type="tel"
            aria-label="Your phone number"
            placeholder="Your phone number (+1...)"
            value={phone}
            onChange={(e) => { setPhone(e.target.value); setTest('idle'); }}
          />
          <button className={BUTTON} style={PRIMARY} disabled={!phone.trim() || test !== 'idle'}>
            {test === 'busy' ? 'Sending...' : test === 'done' ? 'Sent' : 'Send test'}
          </button>
        </div>
        <Problem text={testProblem} />
      </form>
    </>
  );
}
