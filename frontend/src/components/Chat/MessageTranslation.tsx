import { useEffect, useState, type ReactNode } from 'react';
import { Languages } from 'lucide-react';
import { useAppStore } from '../../lib/store';
import { languageName, translateText, type TextResult } from '../../lib/translate';

type State =
  | { kind: 'loading' }
  | { kind: 'done'; data: TextResult }
  | { kind: 'error'; message: string };

/** Translation of one reply, shown under it while `open`. Follows the language setting. */
export function useMessageTranslation(content: string, open: boolean): State | null {
  const target = useAppStore((s) => s.settings.translateLanguage);
  const [state, setState] = useState<State | null>(null);
  useEffect(() => {
    if (!open || !content) {
      setState(null);
      return;
    }
    let live = true;
    setState({ kind: 'loading' });
    translateText(content, target)
      .then((data) => live && setState({ kind: 'done', data }))
      .catch((e: unknown) => live && setState({ kind: 'error', message: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [content, open, target]);
  return state;
}

export function TranslateMessageButton({
  open,
  onToggle,
  controls,
}: {
  open: boolean;
  onToggle: () => void;
  controls: string;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      className="p-1 rounded opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100 transition-opacity cursor-pointer"
      style={{
        color: open ? 'var(--color-accent)' : 'var(--color-text-tertiary)',
        opacity: open ? 1 : undefined,
      }}
      title={open ? 'Hide translation' : 'Translate message'}
      aria-label={open ? 'Hide translation' : 'Translate message'}
      aria-expanded={open}
      aria-controls={controls}
    >
      <Languages size={14} aria-hidden="true" />
    </button>
  );
}

/** The translated reply, rendered by `render` the same way as the reply itself. */
export function MessageTranslation({
  id,
  state,
  onClose,
  render,
}: {
  id: string;
  state: State;
  onClose: () => void;
  render: (markdown: string) => ReactNode;
}) {
  const target = useAppStore((s) => s.settings.translateLanguage);
  const shown = state.kind === 'done' ? state.data.target : target;
  return (
    <section id={id} className="message-translation" aria-label={`Translation into ${languageName(shown)}`} aria-busy={state.kind === 'loading'}>
      <div className="message-translation-head">
        <span>
          {state.kind === 'done' && state.data.switched
            ? `Already in ${languageName(target)}, so shown in ${languageName(shown)}`
            : languageName(shown)}
        </span>
        <button type="button" onClick={onClose} className="translator-text-button">
          Hide
        </button>
      </div>
      {state.kind === 'loading' && (
        <p className="text-sm" style={{ color: 'var(--color-text-secondary)' }}>
          Translating...
        </p>
      )}
      {state.kind === 'error' && (
        <p role="alert" className="text-sm" style={{ color: 'var(--color-error)' }}>
          {state.message}
        </p>
      )}
      {state.kind === 'done' && (
        <div className="prose max-w-none" lang={shown}>
          {render(state.data.text)}
        </div>
      )}
    </section>
  );
}
