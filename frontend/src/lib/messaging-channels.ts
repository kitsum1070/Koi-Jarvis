/** Messaging channels with a plain setup form. iMessage and SMS have their own wizard. */

import type { ChannelStatus } from './api';

interface ChannelField {
  key: string;
  label: string;
  placeholder: string;
  type?: 'text' | 'password';
  required?: boolean;
}

export interface MessagingChannelConfig {
  type: string;
  name: string;
  icon: string;
  description: string;
  setupSteps: string[];
  fields: ChannelField[];
  activeLabel: (cfg: Record<string, unknown>) => string;
  howToUse: (cfg: Record<string, unknown>) => string;
}

export const MESSAGING_CHANNELS: MessagingChannelConfig[] = [
  {
    type: 'slack',
    name: 'Slack',
    icon: '#',
    description: 'DM the assistant in Slack',
    setupSteps: [
      '1. At api.slack.com/apps, click "Create New App" → "From an app manifest".',
      '2. Pick your workspace, choose JSON and paste this manifest:',
      'COPYABLE:{"display_information":{"name":"Koi-Jarvis"},"features":{"app_home":{"home_tab_enabled":true,"messages_tab_enabled":true,"messages_tab_read_only_enabled":false},"bot_user":{"display_name":"Koi-Jarvis","always_online":true}},"oauth_config":{"scopes":{"bot":["chat:write","im:write","im:read","im:history","mpim:read","mpim:history","users:read","channels:read","channels:history","channels:join","groups:read","groups:history","app_mentions:read"]}},"settings":{"event_subscriptions":{"bot_events":["message.im"]},"socket_mode_enabled":true}}',
      '3. Click "Next" → "Create". Then "Install App" → "Install to Workspace" → "Allow".',
      '4. In "OAuth & Permissions", copy the "Bot User OAuth Token" (starts with xoxb-).',
      '5. In "Basic Information" → "App-Level Tokens", click "Generate Token and Scopes", name it "socket", add the "connections:write" scope, click "Generate" and copy the token (starts with xapp-).',
      '6. Optional: under "Display Information", upload the OpenJarvis icon.',
      '7. Paste both tokens below.',
    ],
    fields: [
      { key: 'bot_token', label: 'Bot Token', placeholder: 'xoxb-...', type: 'password', required: true },
      { key: 'app_token', label: 'App Token', placeholder: 'xapp-...', type: 'password', required: true },
    ],
    activeLabel: () => 'Connected to Slack',
    howToUse: () => 'DM @Koi-Jarvis in Slack.',
  },
  {
    type: 'telegram',
    name: 'Telegram',
    icon: '✈',
    description: 'Chat and keep quick lists in Telegram',
    setupSteps: [
      '1. In Telegram, send /newbot to @BotFather and copy the token it gives you (123456789:AA...).',
      '2. Message the new bot, then open https://api.telegram.org/bot<your token>/getUpdates and copy the number after "chat":{"id": (your user ID in a private chat).',
      '3. Paste the token and chat ID below. Only these chat IDs can use the bot; separate several with commas.',
      '4. Send /help to the bot for the quick-list commands.',
    ],
    fields: [
      { key: 'bot_token', label: 'Bot Token', placeholder: '123456789:AA...', type: 'password', required: true },
      { key: 'allowed_chat_ids', label: 'Allowed Chat IDs', placeholder: '123456789', required: true },
    ],
    activeLabel: () => 'Connected to Telegram',
    howToUse: () => 'Send /help to the bot, or write something like "add oat milk to shopping".',
  },
];

export function channelName(type: string): string {
  if (type === 'sendblue') return 'iMessage and SMS';
  return MESSAGING_CHANNELS.find((channel) => channel.type === type)?.name ?? type;
}

export const CHANNEL_PAUSED = 'Paused with its agent. Resume the agent to answer messages again.';

/** What a saved channel is doing now. `ok` is false when it needs attention. */
export function describeChannel(
  status: ChannelStatus | undefined,
  activeLabel: string,
): { ok: boolean; badge: string; text: string } {
  switch (status?.state) {
    case undefined:
    case 'connected':
      return { ok: true, badge: 'Active', text: activeLabel };
    case 'shared':
      return { ok: true, badge: 'Shared', text: 'Another assistant already uses this account' };
    case 'paused':
      return { ok: false, badge: 'Paused', text: CHANNEL_PAUSED };
    case 'pending':
    case 'connecting':
      return { ok: false, badge: 'Connecting', text: 'Connecting' };
    case 'reconnecting':
      return { ok: false, badge: 'Reconnecting', text: status?.last_error || 'Trying to reconnect' };
    default:
      return { ok: false, badge: 'Not connected', text: status?.last_error || 'Remove it and set it up again' };
  }
}
