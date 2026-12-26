import { Fragment, type ReactNode } from 'react';
import type { Recipe, Reel, Verdict } from '../../lib/igdigest-api';

export const VERDICT_COLOURS: Record<Verdict, string> = {
  Gold: 'var(--color-accent-amber)',
  Silver: 'var(--color-text-secondary)',
  Bronze: 'color-mix(in srgb, var(--color-accent-amber) 55%, var(--color-error))',
};

/** The verdict's colour, mixed with the text colour so it stays readable in both themes. */
export const verdictText = (verdict: Verdict) => `color-mix(in srgb, ${VERDICT_COLOURS[verdict]} 60%, var(--color-text))`;

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  return (
    <span className="text-xs font-semibold" style={{ color: verdictText(verdict) }}>
      {verdict}
    </span>
  );
}

/** Renders `**bold**` and `` `code` `` inside judged text; everything else stays plain. */
export function InlineText({ text }: { text: string }) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean);
  return (
    <>
      {parts.map((p, i) => {
        if (p.startsWith('**') && p.endsWith('**')) return <strong key={i}>{p.slice(2, -2)}</strong>;
        if (p.startsWith('`') && p.endsWith('`'))
          return (
            <code key={i} className="px-1 rounded text-[0.85em]" style={{ background: 'var(--color-code-bg)' }}>
              {p.slice(1, -1)}
            </code>
          );
        return <Fragment key={i}>{p}</Fragment>;
      })}
    </>
  );
}

const TAKEAWAY_LANGS = [
  { key: 'takeaway', lang: 'en-GB' },
  { key: 'takeaway_zh', lang: 'zh-HK' },
] as const;

/** The takeaway in English and, once translated, Hong Kong Chinese, one line each. */
export function BilingualTakeaway({
  reel,
  className = 'text-sm',
  colour = 'var(--color-text-secondary)',
}: {
  reel: Pick<Reel, 'takeaway' | 'takeaway_zh'>;
  className?: string;
  colour?: string;
}) {
  return (
    <div className="space-y-1.5">
      {TAKEAWAY_LANGS.map(({ key, lang }) => {
        const text = reel[key];
        if (!text) return null;
        return (
          <p key={key} lang={lang} className={className} style={{ color: colour }}>
            <InlineText text={text} />
          </p>
        );
      })}
    </div>
  );
}

export function Section({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <div className="mt-3">
      <div className="flex items-center gap-1.5 text-xs font-medium mb-1" style={{ color: 'var(--color-text-secondary)' }}>
        {icon}
        {title}
      </div>
      <div className="text-sm" style={{ color: 'var(--color-text)' }}>
        {children}
      </div>
    </div>
  );
}

export function RecipeBlock({ recipe }: { recipe: Recipe }) {
  return (
    <>
      {(recipe.serves || recipe.time) && (
        <p className="text-xs mb-1.5" style={{ color: 'var(--color-text-secondary)' }}>
          {[recipe.serves && `Serves ${recipe.serves}`, recipe.time].filter(Boolean).join(' · ')}
        </p>
      )}
      <ul className="list-disc pl-5 space-y-0.5">
        {recipe.ingredients.map((x, i) => (
          <li key={i}>{x}</li>
        ))}
      </ul>
      <ol className="list-decimal pl-5 space-y-1 mt-2">
        {recipe.steps.map((x, i) => (
          <li key={i}>{x}</li>
        ))}
      </ol>
    </>
  );
}
