import { useState, useSyncExternalStore } from 'react';
import { createEntryFeed, createReminderFeed } from '../lib/reminder-feed';

/** The reminders, kept up to date while the page is open. */
export function useDailyReminders() {
  const [feed] = useState(() => createReminderFeed());
  const result = useSyncExternalStore(feed.subscribe, feed.get, feed.get);
  return { result, refresh: feed.refresh };
}

/** The open list entries, kept up to date while the page is open. */
export function useDailyEntries() {
  const [feed] = useState(() => createEntryFeed());
  const result = useSyncExternalStore(feed.subscribe, feed.get, feed.get);
  return { result, refresh: feed.refresh };
}
