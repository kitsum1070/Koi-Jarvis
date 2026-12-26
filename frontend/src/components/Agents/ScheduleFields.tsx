import { defaultScheduleValue } from '../../lib/agent-schedule';

/** How often an agent runs: a preset, and the fields that preset needs. */
export function ScheduleFields({ id, type, value, onChange }: {
  id: string;
  type: string;
  value: string;
  onChange: (type: string, value: string) => void;
}) {
  const setValue = (next: string) => onChange(type, next);
  return (
    <>
      <select
        id={id}
        value={type}
        onChange={(e) => onChange(e.target.value, defaultScheduleValue(e.target.value))}
        className="w-full px-3 py-2 rounded-lg text-sm"
        style={{ background: 'var(--color-bg-secondary)', border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
      >
        <option value="manual">Manual (run on demand)</option>
        <option value="daily">Daily</option>
        <option value="weekly">Weekly</option>
        <option value="hourly">Every few hours</option>
        <option value="interval">Every few minutes</option>
        <option value="cron">Custom (cron expression)</option>
      </select>
      {type === 'daily' && (
        <select
          aria-label="Time of day"
          value={(() => { const m = value.match(/^0\s+(\d+)\s/); return m ? m[1] : '9'; })()}
          onChange={(e) => setValue(`0 ${e.target.value} * * *`)}
          className="w-full px-3 py-1.5 rounded-lg text-xs mt-1.5"
          style={{ background: 'var(--color-bg)', border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
        >
          {Array.from({ length: 24 }, (_, i) => {
            const label = i === 0 ? '12 AM' : i < 12 ? `${i} AM` : i === 12 ? '12 PM' : `${i - 12} PM`;
            return <option key={i} value={String(i)}>{label}</option>;
          })}
        </select>
      )}
      {type === 'weekly' && (
        <div className="mt-1.5 space-y-1.5">
          <div className="flex gap-1">
            {(['Mon','Tue','Wed','Thu','Fri','Sat','Sun'] as const).map((day, idx) => {
              const dayNum = String(idx + 1);
              const cronParts = value.match(/\*\s+\*\s+(.+)$/);
              const selectedDays = cronParts ? cronParts[1].split(',') : [];
              const isSelected = selectedDays.includes(dayNum);
              return (
                <button
                  key={day}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={() => {
                    if (isSelected && selectedDays.length === 1) return; // a weekly run needs a day
                    const newDays = isSelected ? selectedDays.filter(d => d !== dayNum) : [...selectedDays, dayNum].sort();
                    const hourMatch = value.match(/^0\s+(\d+)\s/);
                    const hour = hourMatch ? hourMatch[1] : '9';
                    setValue(`0 ${hour} * * ${newDays.join(',')}`);
                  }}
                  className="px-1.5 py-1 rounded text-xs font-medium"
                  style={{
                    background: isSelected ? 'var(--color-accent)' : 'var(--color-bg)',
                    color: isSelected ? 'var(--color-on-accent)' : 'var(--color-text-tertiary)',
                    border: `1px solid ${isSelected ? 'var(--color-accent)' : 'var(--color-border)'}`,
                  }}
                >
                  {day}
                </button>
              );
            })}
          </div>
          <select
            aria-label="Time of day"
            value={(() => { const m = value.match(/^0\s+(\d+)\s/); return m ? m[1] : '9'; })()}
            onChange={(e) => {
              const cronParts = value.match(/\*\s+\*\s+(.+)$/);
              const days = cronParts ? cronParts[1] : '1';
              setValue(`0 ${e.target.value} * * ${days}`);
            }}
            className="w-full px-3 py-1.5 rounded-lg text-xs"
            style={{ background: 'var(--color-bg)', border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
          >
            {Array.from({ length: 24 }, (_, i) => {
              const label = i === 0 ? '12 AM' : i < 12 ? `${i} AM` : i === 12 ? '12 PM' : `${i - 12} PM`;
              return <option key={i} value={String(i)}>{label}</option>;
            })}
          </select>
        </div>
      )}
      {type === 'hourly' && (
        <div className="flex items-center gap-2 mt-1.5">
          <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>Every</span>
          <input
            type="number" min="1" max="24" aria-label="Hours between runs"
            value={(() => { const secs = parseInt(value || '0', 10); return secs > 0 ? Math.round(secs / 3600) : 1; })()}
            onChange={(e) => {
              const hrs = Math.min(24, Math.max(1, parseInt(e.target.value, 10) || 1));
              setValue(String(hrs * 3600));
            }}
            className="w-14 px-2 py-1 rounded text-xs text-center"
            style={{ background: 'var(--color-bg)', border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
          />
          <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>hours</span>
        </div>
      )}
      {type === 'interval' && (
        <div className="flex items-center gap-2 mt-1.5">
          <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>Every</span>
          <input
            type="number" min="1" aria-label="Minutes between runs"
            value={Math.round(Number(value) / 60)}
            onChange={(e) => {
              const minutes = Math.max(1, parseInt(e.target.value, 10) || 1);
              setValue(String(minutes * 60));
            }}
            className="w-16 px-2 py-1 rounded text-xs text-center"
            style={{ background: 'var(--color-bg)', border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
          />
          <span className="text-xs" style={{ color: 'var(--color-text-tertiary)' }}>minutes</span>
        </div>
      )}
      {type === 'cron' && (
        <input
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="0 9 * * *"
          aria-label="Cron expression"
          className="w-full px-3 py-1.5 rounded-lg text-xs bg-transparent mt-1.5"
          style={{ border: '1px solid var(--color-border)', color: 'var(--color-text)' }}
        />
      )}
    </>
  );
}
