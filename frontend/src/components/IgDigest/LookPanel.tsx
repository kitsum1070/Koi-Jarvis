import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import { ArrowDown, ArrowUp, Pencil, X } from 'lucide-react';
import { usePopover } from '../../hooks/usePopover';
import type { Topic, TopicChange } from '../../lib/igdigest-api';
import { OTHER, STANDARD_LOOK, cleanTopicName, type Look } from '../../lib/igdigest-view';
import { keepFocus } from './Library';

type Options<K extends keyof Look> = Array<[Look[K], string]>;
const SML: Options<'size'> = [
  ['s', 'Small'],
  ['m', 'Medium'],
  ['l', 'Large'],
];

function Choice<K extends keyof Look>({ look, name, label, options, onLook }: { look: Look; name: K; label: string; options: Options<K>; onLook: (look: Look) => void }) {
  return (
    <div className="lr" role="radiogroup" aria-label={label}>
      <span>{label}</span>
      <div className="seg">
        {options.map(([value, text]) => (
          <label key={value} className="opt">
            <input type="radio" name={`igd-look-${name}`} checked={look[name] === value} onChange={() => onLook({ ...look, [name]: value })} />
            {text}
          </label>
        ))}
      </div>
    </div>
  );
}

export interface TopicEditorProps {
  topics: Topic[];
  /** Topics taken off the list. Their reels still belong to them, so each can be put back. */
  removedTopics: Topic[];
  /** Reels shown under each topic key, across every list. */
  counts: Record<string, number>;
  /** Reels that belong to each key, whether or not it is on the list now. */
  held: Record<string, number>;
  onChange: (change: TopicChange) => Promise<boolean>;
}

const reelsText = (n: number) => `${n} ${n === 1 ? 'Reel' : 'Reels'}`;

/** Rename, add, reorder and remove topics. Nothing here changes a reel, and a removed topic can be put back with its reels. */
export function TopicEditor({ topics, removedTopics, counts, held, onChange }: TopicEditorProps) {
  const [undo, setUndo] = useState<{ message: string; back: TopicChange } | null>(null);
  const [fresh, setFresh] = useState('');
  const [problem, setProblem] = useState('');
  const taken = (name: string, except = '') => topics.some((t) => t.key !== except && t.name.toLowerCase() === name.toLowerCase());
  const keys = topics.map((t) => t.key);

  const step = async (change: TopicChange, done: { message: string; back: TopicChange } | null = null) => {
    setProblem('');
    const ok = await onChange(change);
    if (ok) setUndo(done);
    return ok;
  };
  const swap = (i: number, k: number) => {
    const next = [...keys];
    [next[i], next[k]] = [next[k], next[i]];
    void step({ do: 'order', keys: next });
  };
  const rename = async (topic: Topic, input: HTMLInputElement) => {
    const name = cleanTopicName(input.value);
    const refused = name && name !== topic.name && taken(name, topic.key);
    if (refused) setProblem(`There is already a topic called ${name}.`);
    if (!name || name === topic.name || refused || !(await step({ do: 'rename', key: topic.key, name }))) input.value = topic.name;
  };
  const add = async () => {
    const name = cleanTopicName(fresh);
    if (!name) return;
    if (taken(name)) return setProblem(`There is already a topic called ${name}.`);
    if (await step({ do: 'add', name })) setFresh('');
  };
  const remove = (topic: Topic) => {
    const n = counts[topic.key] ?? 0;
    const moved = n ? ` Its ${reelsText(n)} ${n > 1 ? 'are' : 'is'} under Other until you put it back.` : '';
    void step({ do: 'remove', key: topic.key }, { message: `Removed ${topic.name}.${moved}`, back: { do: 'restore', key: topic.key } });
  };
  const sortAz = () => {
    const sorted = [...topics].sort((a, b) => Number(a.key === OTHER) - Number(b.key === OTHER) || a.name.localeCompare(b.name));
    void step({ do: 'order', keys: sorted.map((t) => t.key) }, { message: 'Sorted A to Z.', back: { do: 'order', keys } });
  };
  // A removed topic with no reels has nothing to bring back, so it is not listed.
  const back = removedTopics.filter((t) => (held[t.key] ?? 0) > 0);

  return (
    <>
      {topics.map((t, i) => (
        <div key={t.key} className="tr">
          <button type="button" className="icon" aria-label={`Move ${t.name} up`} disabled={i === 0} onClick={() => swap(i, i - 1)}>
            <ArrowUp size={16} aria-hidden="true" />
          </button>
          <button type="button" className="icon" aria-label={`Move ${t.name} down`} disabled={i === topics.length - 1} onClick={() => swap(i, i + 1)}>
            <ArrowDown size={16} aria-hidden="true" />
          </button>
          <input
            key={t.name}
            defaultValue={t.name}
            maxLength={24}
            aria-label={`Name of topic ${i + 1}`}
            disabled={t.key === OTHER}
            onBlur={(e) => void rename(t, e.currentTarget)}
            onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
          />
          <span className="n">
            {counts[t.key] ?? 0}
            <span className="vh"> Reels</span>
          </span>
          <button type="button" className="icon" aria-label={`Remove ${t.name}`} disabled={t.key === OTHER} onClick={() => remove(t)}>
            <X size={16} aria-hidden="true" />
          </button>
        </div>
      ))}
      <div className="tr add">
        <input
          value={fresh}
          placeholder="New topic"
          maxLength={24}
          aria-label="New topic"
          onChange={(e) => setFresh(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && void add()}
        />
        <button type="button" className="btn" onClick={() => void add()}>
          Add
        </button>
      </div>
      <p className="done" role="status" hidden={!undo && !problem}>
        {problem || (
          <>
            <span>{undo?.message}</span>
            <button
              type="button"
              className="link"
              onClick={() => {
                if (undo) void step(undo.back);
              }}
            >
              Undo
            </button>
          </>
        )}
      </p>
      <button type="button" className="btn wide" onClick={sortAz}>
        Sort A to Z
      </button>
      {back.length > 0 && (
        <>
          <h3>Removed topics</h3>
          <ul className="gone">
            {back.map((t) => (
              <li key={t.key}>
                <span className="nm">{t.name}</span>
                <span className="n">{reelsText(held[t.key])}</span>
                <button type="button" className="link" aria-label={`Put back ${t.name}`} onClick={() => void step({ do: 'restore', key: t.key })}>
                  Put back
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="hint">Removing a topic deletes nothing: its Reels wait under Other, and come back with the topic. To move one Reel, open it and change its topic.</p>
    </>
  );
}

export interface LookPanelProps extends TopicEditorProps {
  view: 'look' | 'topics';
  look: Look;
  onView: (view: 'look' | 'topics') => void;
  onLook: (look: Look) => void;
  onClose: () => void;
  /** The button that opened the panel; Escape hands the keyboard back to it. */
  opener: RefObject<HTMLElement | null>;
}

/** The page's settings, in a panel at the side so every change shows at once. */
export function LookPanel({ view, look, onView, onLook, onClose, opener, ...editor }: LookPanelProps) {
  const box = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  usePopover(box, opener, true, useCallback(() => onClose(), [onClose]));
  useEffect(() => heading.current?.focus(), [view]);
  return (
    <aside ref={box} className="pop drawer" role="dialog" aria-label={view === 'look' ? 'Customise' : 'Edit topics'} onMouseDown={keepFocus}>
      <header>
        <h2 ref={heading} tabIndex={-1}>
          {view === 'look' ? 'Customise' : 'Edit topics'}
        </h2>
        <button type="button" className="icon" aria-label="Close" onClick={onClose}>
          <X size={16} aria-hidden="true" />
        </button>
      </header>
      {view === 'look' ? (
        <>
          <h3>Reels</h3>
          <Choice look={look} onLook={onLook} name="size" label="Size" options={SML} />
          <Choice look={look} onLook={onLook} name="gap" label="Spacing" options={[['s', 'Tight'], ['m', 'Normal'], ['l', 'Roomy']]} />
          <Choice look={look} onLook={onLook} name="text" label="Text" options={[['full', 'Summary'], ['title', 'Title only']]} />
          <Choice look={look} onLook={onLook} name="lang" label="Summary in" options={[['en', 'English'], ['zh', '中文']]} />
          <Choice look={look} onLook={onLook} name="corners" label="Corners" options={[['round', 'Round'], ['sharp', 'Square']]} />
          <h3>Topics</h3>
          <Choice look={look} onLook={onLook} name="ts" label="Size" options={SML} />
          <Choice look={look} onLook={onLook} name="pos" label="Position" options={[['left', 'Left'], ['top', 'Top'], ['right', 'Right']]} />
          <button type="button" className="btn wide" onClick={() => onView('topics')}>
            <Pencil size={16} aria-hidden="true" />
            Edit topics
          </button>
          <h3>Page</h3>
          <Choice look={look} onLook={onLook} name="bg" label="Background" options={[['glow', 'Gradient'], ['plain', 'Plain']]} />
          <p className="end">
            <button type="button" className="link" onClick={() => onLook(STANDARD_LOOK)}>
              Back to the standard look
            </button>
          </p>
        </>
      ) : (
        <>
          <TopicEditor {...editor} />
          <p className="end">
            <button type="button" className="link" onClick={() => onView('look')}>
              Back to Customise
            </button>
          </p>
        </>
      )}
    </aside>
  );
}
