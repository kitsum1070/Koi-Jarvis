import { useId, useRef } from 'react';
import { useNavigate } from 'react-router';
import { X } from 'lucide-react';
import { useModalDialog } from '../hooks/useModalDialog';
import { useAppStore } from '../lib/store';
import { shortcutGroups, type ShortcutGroup } from '../lib/shortcuts';
import { modShortcutLabel } from '../lib/platform';

const KBD_STYLE = {
  background: 'var(--color-bg-tertiary)',
  color: 'var(--color-text)',
  border: '1px solid var(--color-border)',
};

/** One shortcut table, also used on the Get Started page. */
export function ShortcutTable({ groups }: { groups: ShortcutGroup[] }) {
  return (
    <div className="grid gap-x-8 gap-y-5 sm:grid-cols-2">
      {groups.map((group) => (
        <section key={group.title}>
          <h3 className="text-xs font-semibold mb-2" style={{ color: 'var(--color-text)' }}>
            {group.title}
          </h3>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-xs items-baseline">
            {group.rows.map((row) => (
              <div key={`${row.keys.join('+')}-${row.label}`} className="contents">
                <dt className="flex gap-1 justify-end">
                  {row.keys.map((key) => (
                    <kbd key={key} className="font-mono px-1.5 py-0.5 rounded min-w-[1.5rem] text-center" style={KBD_STYLE}>
                      {key}
                    </kbd>
                  ))}
                </dt>
                <dd style={{ color: 'var(--color-text-secondary)' }}>{row.label}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
    </div>
  );
}

/** The "?" dialog listing every keyboard shortcut. */
export function KeyboardShortcutsDialog() {
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const navigate = useNavigate();
  const setOpen = useAppStore((s) => s.setShortcutHelpOpen);
  const singleKeys = useAppStore((s) => s.settings.pageShortcutsEnabled !== false);
  const close = () => setOpen(false);
  useModalDialog(panelRef, close);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ background: 'rgba(0,0,0,0.5)' }}
      onClick={(event) => { if (event.target === event.currentTarget) close(); }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="w-full max-w-2xl max-h-[85dvh] overflow-y-auto rounded-xl p-6"
        style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', boxShadow: 'var(--shadow-lg)' }}
      >
        <div className="flex items-center justify-between mb-5">
          <h2 id={titleId} className="text-base font-semibold" style={{ color: 'var(--color-text)' }}>
            Keyboard shortcuts
          </h2>
          <button
            type="button"
            onClick={close}
            aria-label="Close"
            className="p-1.5 rounded-md cursor-pointer"
            style={{ color: 'var(--color-text-secondary)' }}
          >
            <X size={16} />
          </button>
        </div>
        <ShortcutTable groups={shortcutGroups(singleKeys, modShortcutLabel)} />
        <p className="text-xs mt-6" style={{ color: 'var(--color-text-tertiary)' }}>
          {singleKeys ? 'Single-key shortcuts work when you are not typing. ' : 'Single-key shortcuts are off. '}
          <button
            type="button"
            className="underline cursor-pointer"
            style={{ color: 'var(--color-accent)' }}
            onClick={() => { close(); navigate('/settings'); }}
          >
            {singleKeys ? 'Turn them off in Settings' : 'Turn them on in Settings'}
          </button>
        </p>
      </div>
    </div>
  );
}
