import { useState, useMemo, useEffect } from 'react';
import { useNavigate } from 'react-router';
import {
  Sparkles,
  Terminal,
  Power,
  Smile,
  Smartphone,
  Clapperboard,
  ListChecks,
  ChevronDown,
  ChevronRight,
  Copy,
  Check,
  CheckCircle2,
  MessageSquare,
  ArrowRight,
  TriangleAlert,
} from 'lucide-react';
import { checkServerStatus, type ServerStatus } from '../lib/server-status';
import { shortcutGroups } from '../lib/shortcuts';
import { modShortcutLabel } from '../lib/platform';
import { ShortcutTable } from '../components/KeyboardShortcutsDialog';
import { useAppStore } from '../lib/store';
import { ReadinessCard } from '../components/ReadinessCard';

const REPO_URL = 'https://github.com/kitsum1070/Koi-Jarvis.git';

type DeployContext = 'hosted' | 'selfhosted';

function detectContext(): DeployContext {
  const host = window.location.hostname;
  if (host === 'localhost' || host === '127.0.0.1' || host === '0.0.0.0') {
    return 'selfhosted';
  }
  return 'hosted';
}

/** Polls /health every few seconds until the server answers. */
function useServerHealth(pollMs = 5000): ServerStatus | null {
  const [healthy, setHealthy] = useState<ServerStatus | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const check = async () => {
      const status = await checkServerStatus();
      if (cancelled) return;
      setHealthy(status);
      if (status.engine !== 'healthy') timer = window.setTimeout(check, pollMs);
    };
    check();
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [pollMs]);

  return healthy;
}

// ---------------------------------------------------------------------------
// Building blocks
// ---------------------------------------------------------------------------

function CodeBlock({ code }: { code: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    navigator.clipboard.writeText(code);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div
      className="relative group rounded-lg px-4 py-3 text-sm font-mono overflow-x-auto"
      style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }}
    >
      <pre className="whitespace-pre-wrap break-all pr-8">{code}</pre>
      <button
        onClick={handleCopy}
        className="absolute top-2 right-2 p-1.5 rounded-md opacity-0 group-hover:opacity-100 focus-visible:opacity-100 transition-opacity cursor-pointer"
        style={{ background: 'var(--color-bg-secondary)', color: 'var(--color-text-tertiary)' }}
        title={copied ? 'Copied' : 'Copy'}
        aria-label={copied ? 'Copied' : 'Copy'}
      >
        {copied ? <Check size={14} /> : <Copy size={14} />}
      </button>
    </div>
  );
}

function Code({ children }: { children: React.ReactNode }) {
  return (
    <code
      className="font-mono text-[11px] px-1 py-0.5 rounded"
      style={{ background: 'var(--color-bg-tertiary)', color: 'var(--color-text)' }}
    >
      {children}
    </code>
  );
}

function Text({ children, muted = false }: { children: React.ReactNode; muted?: boolean }) {
  return (
    <p
      className="text-xs leading-relaxed"
      style={{ color: muted ? 'var(--color-text-tertiary)' : 'var(--color-text-secondary)' }}
    >
      {children}
    </p>
  );
}

function Steps({ children }: { children: React.ReactNode }) {
  return (
    <ol
      className="list-decimal pl-5 flex flex-col gap-1.5 text-xs leading-relaxed"
      style={{ color: 'var(--color-text-secondary)' }}
    >
      {children}
    </ol>
  );
}

function Warning({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="flex gap-2.5 rounded-lg px-3 py-2.5 text-xs leading-relaxed"
      style={{
        background: 'color-mix(in srgb, var(--color-warning) 10%, transparent)',
        color: 'var(--color-text)',
      }}
    >
      <TriangleAlert size={14} className="shrink-0 mt-0.5" style={{ color: 'var(--color-warning)' }} />
      <div>{children}</div>
    </div>
  );
}

function GuidePath({ file }: { file: string }) {
  return (
    <Text muted>
      Full guide: <Code>{`docs/user-guide/${file}`}</Code> in the repository folder.
    </Text>
  );
}

function PageLink({ to, children }: { to: string; children: React.ReactNode }) {
  const navigate = useNavigate();
  return (
    <button
      onClick={() => navigate(to)}
      className="self-start inline-flex items-center gap-1.5 text-xs font-medium cursor-pointer"
      style={{ color: 'var(--color-accent)' }}
    >
      {children}
      <ArrowRight size={13} />
    </button>
  );
}

function Section({
  icon: Icon,
  title,
  children,
  defaultOpen = false,
}: {
  icon: typeof Terminal;
  title: string;
  children: React.ReactNode;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const Chevron = open ? ChevronDown : ChevronRight;

  return (
    <div
      className="rounded-xl overflow-hidden"
      style={{ border: '1px solid var(--color-border)' }}
    >
      <h2>
      <button
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex items-center gap-3 w-full px-5 py-4 text-left cursor-pointer transition-colors"
        style={{ background: open ? 'var(--color-bg-secondary)' : 'var(--color-surface)' }}
        onMouseEnter={(e) => {
          if (!open) e.currentTarget.style.background = 'var(--color-bg-secondary)';
        }}
        onMouseLeave={(e) => {
          if (!open) e.currentTarget.style.background = 'var(--color-surface)';
        }}
      >
        <div
          className="w-8 h-8 rounded-lg flex items-center justify-center shrink-0"
          style={{ background: 'var(--color-accent-subtle)', color: 'var(--color-accent)' }}
        >
          <Icon size={16} />
        </div>
        <span className="text-sm font-medium flex-1" style={{ color: 'var(--color-text)' }}>
          {title}
        </span>
        <Chevron size={16} style={{ color: 'var(--color-text-tertiary)' }} />
      </button>
      </h2>
      {open && (
        <div className="px-5 pb-5 pt-3 flex flex-col gap-3" style={{ background: 'var(--color-surface)' }}>
          {children}
        </div>
      )}
    </div>
  );
}

function Hero({ title }: { title: string }) {
  return (
    <div className="text-center mb-10">
      <div
        className="w-16 h-16 rounded-2xl flex items-center justify-center mx-auto mb-5"
        style={{ background: 'var(--color-accent-subtle)', color: 'var(--color-accent)' }}
      >
        <Sparkles size={32} />
      </div>
      <h1 className="text-3xl font-bold mb-2" style={{ color: 'var(--color-text)' }}>
        {title}
      </h1>
    </div>
  );
}

function StartChattingButton() {
  const navigate = useNavigate();
  return (
    <button
      onClick={() => navigate('/')}
      className="inline-flex items-center gap-2.5 px-6 py-3 rounded-xl text-sm font-medium transition-opacity cursor-pointer"
      style={{ background: 'var(--color-accent)', color: 'var(--color-on-accent)' }}
      onMouseEnter={(e) => (e.currentTarget.style.opacity = '0.9')}
      onMouseLeave={(e) => (e.currentTarget.style.opacity = '1')}
    >
      <MessageSquare size={18} />
      Start chatting
      <ArrowRight size={16} />
    </button>
  );
}

function StatusCard({ healthy, showStartCommand }: { healthy: ServerStatus | null; showStartCommand: boolean }) {
  return (
    <div
      className="rounded-xl p-6 mb-8 text-center"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
      aria-live="polite"
    >
      {healthy === null && (
        <p className="text-sm" style={{ color: 'var(--color-text-tertiary)' }}>
          Checking the server…
        </p>
      )}

      {healthy?.engine === 'healthy' && (
        <div className="flex flex-col items-center gap-4">
          <div className="flex items-center gap-2 text-sm font-medium" style={{ color: 'var(--color-accent)' }}>
            <CheckCircle2 size={18} />
            <span>Jarvis is running</span>
          </div>
          <StartChattingButton />
        </div>
      )}

      {healthy && healthy.engine !== 'healthy' && (
        <div className="flex flex-col gap-3 text-left">
          <div className="flex items-center justify-center gap-2 text-sm font-medium" style={{ color: 'var(--color-error)' }}>
            <span>{healthy.reachability === 'unreachable' ? 'Cannot reach Jarvis' : healthy.engine === 'unhealthy' ? 'The Jarvis engine is not ready' : 'Jarvis engine status is unknown'}</span>
          </div>
          {showStartCommand ? (
            <>
              <Text>
                Start it in PowerShell from the repository folder:
              </Text>
              <CodeBlock code={'.\\.venv\\Scripts\\Activate.ps1\njarvis start'} />
            </>
          ) : (
            <p className="text-sm text-center" style={{ color: 'var(--color-text-secondary)' }}>
              The server may still be starting.
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function Shortcuts() {
  const pageShortcutsEnabled = useAppStore((s) => s.settings.pageShortcutsEnabled);
  return <ShortcutTable groups={shortcutGroups(pageShortcutsEnabled, modShortcutLabel)} />;
}

// ---------------------------------------------------------------------------
// Guides
// ---------------------------------------------------------------------------

function EverydayUse() {
  return (
    <Section icon={Power} title="Everyday use" defaultOpen>
      <Text>
        In PowerShell from the repository folder, after <Code>.\.venv\Scripts\Activate.ps1</Code>:
      </Text>
      <div
        className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-xs items-baseline"
        style={{ color: 'var(--color-text-secondary)' }}
      >
        <Code>jarvis gui</Code>
        <span>Start the server and open this dashboard in your browser</span>
        <Code>jarvis chat</Code>
        <span>Chat in the terminal</span>
        <Code>jarvis start</Code>
        <span>Run the server in the background</span>
        <Code>jarvis stop</Code>
        <span>Stop the background server</span>
        <Code>jarvis status</Code>
        <span>Check whether the server is running</span>
        <Code>jarvis doctor</Code>
        <span>Find missing packages, models or settings</span>
      </div>

      <Shortcuts />

      <p className="text-xs font-medium mt-2" style={{ color: 'var(--color-text)' }}>
        Faster replies
      </p>
      <Text>
        Ollama unloads an idle model after five minutes and reloading takes 15 s or more. Keep it
        loaded, and use <Code>127.0.0.1</Code> to skip the slow IPv6 try for{' '}
        <Code>localhost</Code>, in <Code>%USERPROFILE%\.openjarvis\config.toml</Code>:
      </Text>
      <CodeBlock code={'[engine.ollama]\nhost = "http://127.0.0.1:11434"\nkeep_alive = "8h"'} />
      <Text muted>Restart Jarvis afterwards.</Text>
    </Section>
  );
}

function InstallOnWindows() {
  return (
    <Section icon={Terminal} title="Install on Windows">
      <Text>
        Windows 10 or 11, with 8 GB of RAM or more. Install Git, uv, Node.js 22.22 or later, Rust
        with the Visual Studio C++ build tools, and Ollama first; the setup script names the install
        command for anything missing. uv fetches a suitable Python (3.11 to 3.13) if you
        don&rsquo;t have one.
      </Text>
      <CodeBlock
        code={`git clone ${REPO_URL}\ncd Koi-Jarvis\npowershell -ExecutionPolicy Bypass -File .\\scripts\\setup.ps1`}
      />
      <Text>
        It installs the Python and Node packages, builds the Rust extension and the buddy, downloads
        the model and writes <Code>config.toml</Code>. Run it again after pulling changes; your
        settings are kept.
      </Text>
      <Text>To add a Jarvis shortcut to the Start menu that starts everything:</Text>
      <CodeBlock code={'powershell -ExecutionPolicy Bypass -File .\\scripts\\windows\\install-shortcuts.ps1'} />
      <Text muted>
        Add <Code>-Desktop</Code> or <Code>-StartAtSignIn</Code> for more shortcuts.
      </Text>
    </Section>
  );
}

function DesktopBuddyGuide() {
  return (
    <Section icon={Smile} title="Desktop buddy">
      <Text>
        Sits above the taskbar. Hover her to type; Jarvis answers in her bubble and can play music,
        start Voice Clip or add links to your start page.
      </Text>
      <CodeBlock code={'jarvis buddy'} />
      <Text>
        The Jarvis shortcut starts her too. The setup script installs her and switches on her
        tools. Press <Code>Win+Alt+J</Code> to bring her back on screen.
      </Text>
      <Text muted>
        Music needs yt-dlp (<Code>pip install yt-dlp</Code>) and FFmpeg&rsquo;s{' '}
        <Code>ffplay.exe</Code> on your <Code>PATH</Code>.
      </Text>
      <GuidePath file="desktop-buddy.md" />
    </Section>
  );
}

function VoiceClipGuide() {
  return (
    <Section icon={Smartphone} title="Voice Clip (phone dictation)">
      <Text>
        Speak into your Android phone and the text is pasted where you are typing on the PC.
        Recognition runs on the PC and understands Cantonese, English, Mandarin and Japanese. In
        Ask Jarvis mode the phone shows Jarvis&rsquo;s reply instead.
      </Text>
      <Text>
        Put a SenseVoice model (about 230 MB) in <Code>%USERPROFILE%\.openjarvis\models</Code>; the
        guide says where to get one. Then start Voice Clip at home:
      </Text>
      <CodeBlock code={'jarvis voiceclip --public'} />
      <Text muted>
        <Code>--public</Code> listens on every network adapter, which is only safe on your home
        network. Elsewhere, use <Code>--bind</Code> with the PC&rsquo;s address on the phone&rsquo;s
        hotspot.
      </Text>
      <p className="text-xs font-medium mt-1" style={{ color: 'var(--color-text)' }}>
        On the phone, once
      </p>
      <Steps>
        <li>Connect the phone to the same Wi-Fi as the PC, or the PC to the phone&rsquo;s hotspot.</li>
        <li>
          In Chrome, open the printed <Code>/ca.crt</Code> address, then install the file under
          Settings &gt; Security and privacy &gt; Other security settings &gt; Install from device
          storage &gt; CA certificate.
        </li>
        <li>
          Open the address ending in <Code>?k=</Code>, allow the microphone and add the page to the
          home screen.
        </li>
      </Steps>
      <Text muted>
        <Code>jarvis voiceclip --print-url</Code> shows the addresses and QR codes again.
      </Text>
      <GuidePath file="voice-clip.md" />
    </Section>
  );
}

function IgDigestGuide() {
  return (
    <Section icon={Clapperboard} title="IG Digest">
      <Text>
        Every three days a separate Instagram account gathers new reels, transcribes them and
        rates them Gold, Silver, Bronze or Trash. Trash is dropped; you can change any other verdict
        or category, and a thumbs down removes the reel.
      </Text>
      <Warning>
        Instagram doesn&rsquo;t allow automated access and can lock accounts that behave like bots.
        Use a collecting account you can afford to lose, never your main one.
      </Warning>
      <Text>
        It needs Google Chrome, and yt-dlp and FFmpeg on your <Code>PATH</Code>. Sign in once; the
        password goes to Windows Credential Manager and Chrome opens so you can pass any security
        check:
      </Text>
      <CodeBlock code={'uv pip install playwright keyring\njarvis igdigest login --setup --show'} />
      <Text muted>
        A plain <Code>uv sync</Code> removes both packages; the setup script keeps them.
      </Text>
      <Text>Name both accounts in <Code>config.toml</Code>, then do a first run by hand:</Text>
      <CodeBlock code={'[igdigest]\nusername = "your_collecting_account"\nmain_account = "your_main_account"'} />
      <CodeBlock code={'jarvis igdigest daily'} />
      <Text>
        Describe what is worth keeping in <Code>%USERPROFILE%\.openjarvis\igdigest\profile.md</Code>.
        The judge reads it before every run.
      </Text>
      <Text muted>
        The default judge sends transcripts and frames to a cloud model through a command-line
        tool. To judge on this PC instead, run <Code>ollama pull gemma3:4b</Code> and set{' '}
        <Code>judge = "local"</Code>, <Code>local_engine = "ollama"</Code> and{' '}
        <Code>local_model = "gemma3:4b"</Code> under <Code>[igdigest]</Code>. The guide also covers
        scheduling a daily run.
      </Text>
      <PageLink to="/ig-digest">Open IG Digest</PageLink>
      <GuidePath file="ig-digest.md" />
    </Section>
  );
}

function QuickListsGuide() {
  return (
    <Section icon={ListChecks} title="Quick lists on Telegram">
      <Text>
        Add tasks and list items from your phone in one short message, such as{' '}
        <Code>/add shopping: oat milk</Code>, and tick them off later.
      </Text>
      <Steps>
        <li>
          In Telegram, message <strong>@BotFather</strong>, send <Code>/newbot</Code> and keep the
          token it gives you as private as a password.
        </li>
        <li>
          Send your new bot any message, then open{' '}
          <Code>{'https://api.telegram.org/bot<token>/getUpdates'}</Code> with your token and note
          the number after <Code>{'"chat":{"id":'}</Code>.
        </li>
        <li>
          On the Data Sources page, open Messaging Channels and choose the assistant that should
          answer. Next to Telegram click Set Up, paste the token and your chat ID, and click Connect.
        </li>
        <li>
          To write in your own words as well as with commands, open that assistant on the Agents page,
          choose Edit next to Configuration and switch on the list tools under Reminders and lists.
        </li>
      </Steps>
      <Warning>
        Only the chat IDs you enter can use the bot. Everyone in a listed group chat can read and
        change your lists.
      </Warning>
      <Text muted>
        Send <Code>/help</Code> to the bot to check it works.
      </Text>
      <PageLink to="/data-sources?tab=messaging">Open Messaging Channels</PageLink>
      <GuidePath file="quick-lists-telegram.md" />
    </Section>
  );
}

function FeatureGuides() {
  return (
    <>
      <DesktopBuddyGuide />
      <VoiceClipGuide />
      <IgDigestGuide />
      <QuickListsGuide />
    </>
  );
}

// ---------------------------------------------------------------------------
// Hosted view: visitor on a deployed website
// ---------------------------------------------------------------------------
function HostedView() {
  const healthy = useServerHealth();

  return (
    <>
      <Hero title="Koi-Jarvis" />
      <StatusCard healthy={healthy} showStartCommand={false} />
    </>
  );
}

// ---------------------------------------------------------------------------
// Self-hosted view: running on localhost from a source checkout
// ---------------------------------------------------------------------------
function SelfHostedView() {
  const healthy = useServerHealth();

  return (
    <>
      <Hero title="Koi-Jarvis" />
      <StatusCard healthy={healthy} showStartCommand />
      <div className="flex flex-col gap-3">
        <EverydayUse />
        <InstallOnWindows />
        <FeatureGuides />
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------
// Main page: picks the view for where the app is running
// ---------------------------------------------------------------------------

export function GetStartedPage() {
  const context = useMemo(detectContext, []);

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="max-w-2xl mx-auto px-6 py-16">
          <ReadinessCard />
          <p className="mb-6 text-xs text-[var(--color-text-secondary)]">The launcher opens a separate Firefox profile when available. Closing that window and Koi stops a server started by the launcher. With the default-browser fallback, use Quit Jarvis in Koi to stop it.</p>
        {context === 'hosted' && <HostedView />}
        {context === 'selfhosted' && <SelfHostedView />}
      </div>
    </div>
  );
}
