export interface SetupStep {
  label: string;
  url?: string;
  urlLabel?: string;
}

export interface ConnectorMeta {
  connector_id: string;
  display_name: string;
  auth_type: 'oauth' | 'local' | 'bridge' | 'filesystem' | 'token';
  category: 'communication' | 'documents' | 'pim' | 'other';
  icon: string;
  color: string;
  description: string;
  unitLabel?: string;  // "emails", "messages", "meeting notes", "pages", "notes", etc.
  steps?: SetupStep[];
  troubleshooting?: string[];
  inputFields?: Array<{
    name: string;
    placeholder: string;
    type?: 'text' | 'password' | 'number' | 'select';
    required?: boolean;
    defaultValue?: string;
    options?: Array<{ value: string; label: string }>;
  }>;
}

export interface OAuthSetupInfo {
  provider: string;
  setup_url: string;
  setup_hint: string;
  has_credentials: boolean;
}

export interface ConnectorInfo {
  connector_id: string;
  display_name: string;
  auth_type: "oauth" | "local" | "bridge" | "filesystem" | "token";
  connected: boolean;
  auth_url?: string;
  mcp_tools?: string[];
  chunks?: number;
  oauth_setup?: OAuthSetupInfo | null;
}

export interface SyncStatus {
  state: "idle" | "syncing" | "stopping" | "paused" | "error";
  items_synced: number;
  items_total: number;
  /** Items processed in the current (or most recent) run only. `null`
   *  when no sync has been triggered through this server session yet. */
  new_items_synced?: number | null;
  /** ISO 8601 timestamp of the oldest indexed item, used to label how far
   *  back the corpus reaches ("past 3 months", "past 5 years"). `null`
   *  before anything is indexed. */
  oldest_item_date?: string | null;
  last_sync: string | null;
  error: string | null;
}

export interface ConnectRequest {
  path?: string;
  token?: string;
  code?: string;
  email?: string;
  password?: string;
  /** Non-secret connector configuration such as a weather location or RSS feeds. */
  config?: Record<string, unknown>;
  host?: string;
  port?: number;
  security?: 'tls' | 'starttls';
}

/** Response from POST /v1/connectors/{id}/connect.
 *  For OAuth connectors, pasting a Client ID / Secret pair only registers the
 *  app credentials; the backend returns `status: "oauth_required"` plus an
 *  `oauth_start` path the UI must open to run the browser consent flow that
 *  actually mints an access token (see issue #512). */
export interface ConnectResponse {
  connector_id: string;
  connected: boolean;
  status: "connected" | "pending" | "oauth_required" | "disconnected";
  oauth_start?: string;
  sync_status?: string | null;
}

export type WizardStep = "pick" | "connect" | "ingest" | "ready";

// Backward-compatible alias
export type SourceCard = ConnectorMeta;

export type ConnectorCategory = ConnectorMeta['category'];

/** Setup for connectors that read macOS app data; they only work on a Mac. */
function macFullDiskSteps(what: string): SetupStep[] {
  return [
    { label: 'On the Mac, open System Settings → Privacy & Security → Full Disk Access.' },
    { label: 'Click "+" and add the terminal that runs Jarvis (Terminal, iTerm2 or Warp).' },
    { label: `Turn each one on, then reopen the terminal and restart Jarvis. ${what} is found automatically; no credentials needed.` },
  ];
}

/** Card descriptions for connectors that have no setup entry below. */
export const CONNECTOR_DESCRIPTIONS: Record<string, string> = {
  apple_calendar: 'macOS only',
  apple_health: 'Health data from an iPhone export',
  apple_music: 'macOS only',
  github_notifications: 'Unread notifications',
  google_tasks: 'Due, overdue and recently done tasks',
  hackernews: 'Top stories',
  news_rss: 'Headlines from your feeds',
  oura: 'Sleep, readiness and activity',
  spotify: 'Recently played tracks',
  strava: 'Recent activities',
  weather: 'Current conditions and forecast',
};

export const SOURCE_CATALOG: ConnectorMeta[] = [
  // ── Upload / Paste ─────────────────────────────────────────────────
  {
    connector_id: 'upload',
    display_name: 'Upload / Paste',
    auth_type: 'filesystem',
    category: 'other',
    icon: 'FileUp',
    color: 'text-blue-400',
    description: 'Paste text or upload files',
    unitLabel: 'documents',
    steps: [
      { label: 'Accepts .txt, .md, .pdf, .docx and .csv files.' },
    ],
    inputFields: [],
  },
  // ── Communication ──────────────────────────────────────────────────
  {
    // Unified Gmail card. Defaults to the IMAP (app-password) flow because
    // it needs no Google Cloud setup; the OAuth path is offered as an
    // "Advanced" disclosure rendered in DataSourcesPage.
    connector_id: 'gmail_imap',
    display_name: 'Gmail',
    auth_type: 'oauth',
    category: 'communication',
    icon: 'Mail',
    color: 'text-red-400',
    description: 'Email, using an app password',
    unitLabel: 'emails',
    steps: [
      {
        label: 'Turn on 2-Step Verification, then create a 16-character app password and paste it below (spaces are fine). Your normal Gmail password will not work.',
        url: 'https://myaccount.google.com/apppasswords',
        urlLabel: 'Create an app password',
      },
    ],
    troubleshooting: [
      'No app passwords option? Turn on 2-Step Verification first.',
      'Google Workspace accounts may need an admin to allow app passwords.',
    ],
    inputFields: [
      { name: 'email', placeholder: 'you@gmail.com', type: 'text' },
      { name: 'password', placeholder: 'App password (xxxx xxxx xxxx xxxx)', type: 'password' },
    ],
  },
  {
    connector_id: 'imap',
    display_name: 'Email (IMAP)',
    auth_type: 'oauth',
    category: 'communication',
    icon: 'Mail',
    color: 'text-amber-400',
    description: 'Any IMAP mailbox',
    unitLabel: 'emails',
    steps: [
      {
        label: 'Create an app password with your provider and make sure IMAP is on. Server settings are filled in for known providers; enter them for others.',
      },
    ],
    troubleshooting: [
      'Most providers need an app password, not your normal password.',
      'TLS usually uses port 993, STARTTLS port 143.',
      'Only public server addresses are accepted.',
    ],
    inputFields: [
      { name: 'email', placeholder: 'you@example.com', type: 'text' },
      { name: 'password', placeholder: 'App password', type: 'password' },
      {
        name: 'host',
        placeholder: 'IMAP host (optional; auto-detected)',
        type: 'text',
        required: false,
      },
      {
        name: 'port',
        placeholder: 'Port (optional; 993 or 143)',
        type: 'number',
        required: false,
      },
      {
        name: 'security',
        placeholder: 'Connection security',
        type: 'select',
        defaultValue: 'tls',
        options: [
          { value: 'tls', label: 'TLS (usually port 993)' },
          { value: 'starttls', label: 'STARTTLS (usually port 143)' },
        ],
      },
    ],
  },
  {
    connector_id: 'slack',
    display_name: 'Slack',
    auth_type: 'oauth',
    category: 'communication',
    icon: 'Hash',
    color: 'text-purple-400',
    description: 'Channels and DMs you can read',
    unitLabel: 'messages',
    steps: [
      {
        label: 'At api.slack.com/apps, click "Create New App" → "From scratch". Name it "Koi-Jarvis" and pick your workspace.',
        url: 'https://api.slack.com/apps',
        urlLabel: 'Open Slack Apps',
      },
      {
        label: 'Open "OAuth & Permissions". Under "User Token Scopes" (not "Bot Token Scopes"), add these scopes:',
      },
      {
        label: 'channels:history • channels:read • groups:history • groups:read • im:history • im:read • mpim:history • mpim:read • users:read',
      },
      {
        label: 'Open "Install App" → "Install to Workspace" → "Allow". Copy the "User OAuth Token" (starts with xoxp-, not xoxb-).',
      },
      {
        label: 'Paste the token below. Sync reads every channel and DM you can see, so there is no need to invite the app anywhere.',
      },
      {
        label: 'Optional: under "Basic Information" → "Display Information", upload the OpenJarvis logo as the app icon.',
        url: 'https://github.com/open-jarvis/OpenJarvis/blob/main/assets/openjarvis-slack-icon.jpg',
        urlLabel: 'Download icon',
      },
    ],
    inputFields: [
      { name: 'token', placeholder: 'xoxp-...', type: 'password' },
    ],
  },
  {
    connector_id: 'notion',
    display_name: 'Notion',
    auth_type: 'oauth',
    category: 'documents',
    icon: 'FileText',
    color: 'text-gray-300',
    description: 'Pages and databases',
    unitLabel: 'pages',
    steps: [
      {
        label: 'At notion.so/profile/integrations, click "+ New integration". Name it "Koi-Jarvis", pick your workspace and click Submit.',
        url: 'https://www.notion.so/profile/integrations',
        urlLabel: 'Open Notion Integrations',
      },
      {
        label: 'Copy the "Internal Integration Secret" (starts with ntn_) and paste it below.',
      },
      {
        label: 'Share pages with it: on each top-level page, open "..." → "Connections" → "Add connections" → "Koi-Jarvis". Sub-pages are included.',
      },
    ],
    inputFields: [
      { name: 'token', placeholder: 'ntn_...', type: 'password' },
    ],
  },
  {
    connector_id: 'granola',
    display_name: 'Granola',
    auth_type: 'oauth',
    category: 'documents',
    icon: 'Mic',
    color: 'text-amber-400',
    description: 'Meeting notes',
    unitLabel: 'meeting notes',
    steps: [
      { label: 'In the Granola desktop app, open Settings (gear, bottom left) → "API".' },
      { label: 'Click "Generate API Key" or copy your existing key, then paste it below.' },
    ],
    inputFields: [
      { name: 'token', placeholder: 'grn_...', type: 'password' },
    ],
  },
  {
    connector_id: 'imessage',
    display_name: 'iMessage',
    auth_type: 'local',
    category: 'communication',
    icon: 'MessageSquare',
    color: 'text-green-400',
    description: 'macOS only',
    unitLabel: 'messages',
    steps: macFullDiskSteps('Messages history'),
  },
  // ── Documents ──────────────────────────────────────────────────────
  {
    connector_id: 'obsidian',
    display_name: 'Obsidian',
    auth_type: 'filesystem',
    category: 'documents',
    icon: 'FolderOpen',
    color: 'text-purple-300',
    description: 'Markdown vault',
    unitLabel: 'notes',
    steps: [
      {
        label: 'Find the vault path: in Obsidian, click the vault name (bottom left) → "Manage vaults". The path is under the vault name.',
      },
      {
        label: 'Or right-click the vault folder in File Explorer (it holds a hidden .obsidian folder) → "Copy as path".',
      },
      {
        label: 'Paste the path below. Every .md file in the vault is indexed.',
      },
    ],
    inputFields: [
      { name: 'path', placeholder: 'C:\\Users\\you\\Documents\\MyVault', type: 'text' },
    ],
  },
  {
    connector_id: 'gdrive',
    display_name: 'Google Drive',
    auth_type: 'oauth',
    category: 'documents',
    icon: 'FolderOpen',
    color: 'text-blue-400',
    description: 'Docs, Sheets and files',
    unitLabel: 'files',
    steps: [
      {
        label: 'In Google Cloud Console, create a project (any name, for example "Koi-Jarvis") or pick an existing one.',
        url: 'https://console.cloud.google.com/projectcreate',
        urlLabel: 'Create Project',
      },
      {
        label: 'Enable the Google Drive API for that project.',
        url: 'https://console.cloud.google.com/apis/library/drive.googleapis.com',
        urlLabel: 'Enable Drive API',
      },
      {
        label: 'Credentials → "+ Create Credentials" → "OAuth client ID" → "Web application". Under "Authorized redirect URIs", add this server\'s callback, for example http://localhost:1313/v1/connectors/gdrive/oauth/callback with your server\'s host and port. Click "Create".',
        url: 'https://console.cloud.google.com/apis/credentials',
        urlLabel: 'Open Credentials',
      },
      {
        label: 'Audience → Test users → "+ Add users", add the Google account you will sign in with and click "Save". Without this, Google says the app "has not completed the Google verification process".',
        url: 'https://console.cloud.google.com/auth/audience',
        urlLabel: 'Open Audience',
      },
      {
        label: 'Paste the Client ID and Client Secret below, click Connect and sign in to Google. Missed them? Click the download icon next to the OAuth client.',
      },
    ],
    inputFields: [
      { name: 'email', placeholder: 'Client ID (e.g. 123456-abc.apps.googleusercontent.com)', type: 'text' },
      { name: 'password', placeholder: 'Client Secret', type: 'password' },
    ],
  },
  // ── PIM (Calendar, Contacts) ───────────────────────────────────────
  {
    connector_id: 'gcalendar',
    display_name: 'Google Calendar',
    auth_type: 'oauth',
    category: 'pim',
    icon: 'Calendar',
    color: 'text-blue-400',
    description: 'Events and meetings',
    unitLabel: 'events',
    steps: [
      {
        label: 'In Google Cloud Console, use the Google Drive project or create one.',
        url: 'https://console.cloud.google.com/projectcreate',
        urlLabel: 'Open Console',
      },
      {
        label: 'Enable the Google Calendar API for that project.',
        url: 'https://console.cloud.google.com/apis/library/calendar-json.googleapis.com',
        urlLabel: 'Enable Calendar API',
      },
      {
        label: 'Credentials → "+ Create Credentials" → "OAuth client ID" → "Desktop app" → "Create".',
        url: 'https://console.cloud.google.com/apis/credentials',
        urlLabel: 'Open Credentials',
      },
      {
        label: 'Audience → Test users → "+ Add users", add the Google account you will sign in with and click "Save". Without this, Google says the app "has not completed the Google verification process".',
        url: 'https://console.cloud.google.com/auth/audience',
        urlLabel: 'Open Audience',
      },
      {
        label: 'Paste the Client ID and Client Secret below. The Google Drive client works too if both APIs are on in the same project.',
      },
    ],
    inputFields: [
      { name: 'email', placeholder: 'Client ID', type: 'text' },
      { name: 'password', placeholder: 'Client Secret', type: 'password' },
    ],
  },
  {
    connector_id: 'gcontacts',
    display_name: 'Google Contacts',
    auth_type: 'oauth',
    category: 'pim',
    icon: 'Users',
    color: 'text-blue-400',
    description: 'Names, emails and phone numbers',
    unitLabel: 'contacts',
    steps: [
      {
        label: 'In Google Cloud Console, use the Google Drive project or create one.',
        url: 'https://console.cloud.google.com/projectcreate',
        urlLabel: 'Open Console',
      },
      {
        label: 'Enable the People API for that project.',
        url: 'https://console.cloud.google.com/apis/library/people.googleapis.com',
        urlLabel: 'Enable People API',
      },
      {
        label: 'Credentials → "+ Create Credentials" → "OAuth client ID" → "Desktop app" → "Create".',
        url: 'https://console.cloud.google.com/apis/credentials',
        urlLabel: 'Open Credentials',
      },
      {
        label: 'Audience → Test users → "+ Add users", add the Google account you will sign in with and click "Save". Without this, Google says the app "has not completed the Google verification process".',
        url: 'https://console.cloud.google.com/auth/audience',
        urlLabel: 'Open Audience',
      },
      {
        label: 'Paste the Client ID and Client Secret below.',
      },
    ],
    inputFields: [
      { name: 'email', placeholder: 'Client ID', type: 'text' },
      { name: 'password', placeholder: 'Client Secret', type: 'password' },
    ],
  },
  {
    connector_id: 'apple_notes',
    display_name: 'Apple Notes',
    auth_type: 'local',
    category: 'documents',
    icon: 'FileText',
    color: 'text-yellow-400',
    description: 'macOS only',
    unitLabel: 'notes',
    steps: macFullDiskSteps('Apple Notes'),
  },
  {
    connector_id: 'apple_contacts',
    display_name: 'Apple Contacts',
    auth_type: 'local',
    category: 'pim',
    icon: 'Users',
    color: 'text-orange-400',
    description: 'macOS only',
    unitLabel: 'contacts',
    steps: macFullDiskSteps('Apple Contacts'),
  },
  {
    connector_id: 'outlook',
    display_name: 'Outlook',
    auth_type: 'oauth',
    category: 'communication',
    icon: 'Mail',
    color: 'text-blue-400',
    description: 'Microsoft 365 email',
    unitLabel: 'emails',
    steps: [
      {
        label: 'In the Azure Portal, open App registrations → "+ New registration". Name it "Koi-Jarvis", choose "Accounts in this organizational directory only" and click Register.',
        url: 'https://portal.azure.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade',
        urlLabel: 'Open Azure App Registrations',
      },
      {
        label: '"API permissions" → "Add a permission" → "Microsoft Graph" → "Delegated permissions" → tick "Mail.Read" → "Add permissions".',
      },
      {
        label: '"Certificates & secrets" → "New client secret" → "Add". Copy the "Value" now; it is shown only once.',
      },
      {
        label: 'From "Overview", copy the "Application (client) ID". Paste it and the secret below.',
      },
    ],
    inputFields: [
      { name: 'email', placeholder: 'Application (client) ID', type: 'text' },
      { name: 'password', placeholder: 'Client Secret Value', type: 'password' },
    ],
  },
  {
    connector_id: 'dropbox',
    display_name: 'Dropbox',
    auth_type: 'oauth',
    category: 'documents',
    icon: 'FolderOpen',
    color: 'text-blue-300',
    description: 'Files',
    unitLabel: 'files',
    steps: [
      {
        label: 'In the Dropbox App Console, click "Create app" → "Scoped access" → "Full Dropbox", name it (for example "Koi-Jarvis") and click "Create app".',
        url: 'https://www.dropbox.com/developers/apps/create',
        urlLabel: 'Open Dropbox App Console',
      },
      {
        label: 'On the "Permissions" tab, tick "files.metadata.read" and "files.content.read", then click "Submit".',
      },
      {
        label: 'On the "Settings" tab, under "OAuth 2" → "Generated access token", click "Generate" and paste the token below.',
      },
    ],
    inputFields: [
      { name: 'token', placeholder: 'Access token (sl.u...)', type: 'password' },
    ],
  },
  {
    connector_id: 'whatsapp',
    display_name: 'WhatsApp',
    auth_type: 'oauth',
    category: 'communication',
    icon: 'MessageSquare',
    color: 'text-green-400',
    description: 'Messages to a WhatsApp Business number',
    unitLabel: 'messages',
    steps: [
      {
        label: 'In Meta for Developers, click "Create App", choose "Business", fill in the details and click "Create App".',
        url: 'https://developers.facebook.com/apps/',
        urlLabel: 'Open Meta Developer Portal',
      },
      {
        label: 'On the app dashboard, find "WhatsApp" → "Set up" and add a test number. On "API Setup", copy the temporary access token.',
      },
      {
        label: 'Copy the "Phone Number ID" from the same page. Paste both below, separated by a colon, for example 123456789:EAABx...',
      },
    ],
    inputFields: [
      { name: 'token', placeholder: 'Phone Number ID:Access Token', type: 'password' },
    ],
  },
];
