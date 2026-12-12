/** Part of the day, used to pick the buddy's resting face. */
export type Daypart = 'morning' | 'day' | 'evening' | 'night';

/** Morning 06:00 to 11:00, day to 18:00, evening to 23:00, night until 06:00. */
export function daypart(date: Date): Daypart {
  const hour = date.getHours();
  if (hour >= 6 && hour < 11) return 'morning';
  if (hour >= 11 && hour < 18) return 'day';
  if (hour >= 18 && hour < 23) return 'evening';
  return 'night';
}
