import { describe, expect, it } from 'vitest';
import { describeChannel } from './messaging-channels';

const status = (state: string, last_error = '') => ({ binding_id: 'b1', state, last_error });

describe('describeChannel', () => {
  it('shows a connected channel, or one with no status yet, as active', () => {
    expect(describeChannel(status('connected'), 'Connected to Slack')).toMatchObject({ ok: true, text: 'Connected to Slack' });
    expect(describeChannel(undefined, 'Connected to Slack').badge).toBe('Active');
  });

  it('shows why a channel is not connected', () => {
    expect(describeChannel(status('invalid_credentials', 'Bad token'), 'x')).toEqual({ ok: false, badge: 'Not connected', text: 'Bad token' });
    expect(describeChannel(status('reconnecting'), 'x')).toMatchObject({ ok: false, badge: 'Reconnecting' });
  });

  it('shows a channel that is paused with its agent', () => {
    expect(describeChannel(status('paused'), 'Connected to Slack')).toMatchObject({ ok: false, badge: 'Paused' });
  });
});
