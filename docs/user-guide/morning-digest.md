# Morning Digest

A personalized daily briefing that collects data from your connected services, synthesizes a spoken narrative with a local LLM, and delivers it as audio via text-to-speech.

There are two forms:

- The **morning summary** is a few lines on the dashboard and in Koi: today's events, what is due and the weather. It needs no model and no speech service.
- The **spoken digest** is written by the model from more sources, such as email and news, and read aloud. The rest of this page, from the quickstart on, is about it.

Each has its own switch, and both are off at first.

## Morning summary

Switch it on in the dashboard under **Settings > Connections and tools > Morning summary**. It applies at once.

- **Events** come from Google Calendar, once it is connected under Data Sources. Events that are over, cancelled or declined are left out.
- **Due** lists the open entries of your lists that are due today or overdue.
- **Weather** is for the town you give there, from Open-Meteo. It is saved as `[tools.weather] default_location`, so Jarvis also uses it when you ask about the weather without naming a place. That part applies after a restart.

It shows on Chat's first screen and on the Dashboard, where the lists already show what is due. Koi shows it once a day, the first time she is open between 6:00 and 15:00, and stays quiet if there is nothing to say. "Koi shows it too" switches that off.

Every line is copied from its source, and no model is involved. If the calendar, the lists or the weather cannot be read, the summary says so instead of showing an empty day. A source that is not connected is left out. While the summary is off, nothing is looked up for it.

```toml
[digest]
summary = true
summary_in_koi = true

[tools.weather]
default_location = "Bristol, UK"
```

## Quickstart (5 minutes)

### 1. Install and set up OpenJarvis

```bash
git clone https://github.com/open-jarvis/OpenJarvis.git
cd OpenJarvis
uv sync --extra dev
```

### 2. Start a local LLM via Ollama

```bash
# Install Ollama: https://ollama.com
ollama pull qwen3.5:9b    # or any model you prefer
```

### 3. Configure the digest

Edit `~/.openjarvis/config.toml`:

```toml
[engine]
default = "ollama"

[intelligence]
default_model = "qwen3.5:9b"

[digest]
enabled = true
schedule = "0 6 * * *"          # 6 AM daily (cron syntax)
timezone = "America/Los_Angeles"
persona = "jarvis"
honorific = "sir"               # or "ma'am", "boss", etc.
tts_backend = "cartesia"        # or "openai"
voice_id = "c8f7835e-28a3-4f0c-80d7-c1302ac62aae"  # Alistair (British male)
voice_speed = 1.2
sections = ["health", "messages", "calendar", "world"]

[digest.health]
sources = ["oura"]

[digest.messages]
sources = ["gmail", "google_tasks", "slack", "imessage"]

[digest.calendar]
sources = ["gcalendar"]

[digest.world]
sources = ["weather", "hackernews", "news_rss"]
```

### 4. Connect your data sources

```bash
# Google (one flow covers Gmail, Calendar, Tasks, Contacts, Drive)
jarvis connect gdrive
# Paste: <client_id>:<client_secret>, then the browser opens

# Oura Ring (personal access token)
jarvis connect oura
# Paste your token from https://cloud.ouraring.com/personal-access-tokens

# Spotify
jarvis connect spotify

# Strava
jarvis connect strava
```

For Weather, GitHub and News, save credential files directly:

```bash
# Weather (OpenWeatherMap, free at https://openweathermap.org/api)
echo '{"api_key": "YOUR_KEY", "location": "San Francisco,CA,US"}' > ~/.openjarvis/connectors/weather.json

# GitHub notifications (token from https://github.com/settings/tokens)
echo '{"token": "ghp_YOUR_TOKEN"}' > ~/.openjarvis/connectors/github.json

# News RSS (no auth needed; list your feeds)
cat > ~/.openjarvis/connectors/news_rss.json << 'EOF'
{"feeds": [
  {"name": "Arxiv CS.AI", "url": "https://rss.arxiv.org/rss/cs.AI"},
  {"name": "TechCrunch", "url": "https://techcrunch.com/feed/"},
  {"name": "Bloomberg", "url": "https://feeds.bloomberg.com/markets/news.rss"},
  {"name": "WSJ", "url": "https://feeds.a.dj.com/rss/RSSWorldNews.xml"}
]}
EOF
```

Hacker News, iMessage, and Apple Music work automatically on macOS with no setup.

### 5. Set your TTS API key

```bash
# Cartesia (sign up at https://play.cartesia.ai)
export CARTESIA_API_KEY="sk_car_..."

# Or OpenAI (https://platform.openai.com/api-keys)
export OPENAI_API_KEY="sk-proj-..."
```

### 6. Run your first digest

```bash
CARTESIA_API_KEY="sk_car_..." jarvis digest --fresh
```

The digest will:
1. Collect data from all connected sources
2. Synthesize a spoken briefing with Qwen3.5 9B
3. Generate audio with the Cartesia Alistair voice
4. Print the text and play the audio

## CLI Commands

```bash
jarvis digest --fresh          # Generate a new digest now
jarvis digest                  # Show today's cached digest
jarvis digest --text-only      # Print text without audio
jarvis digest --history        # Show past digests
jarvis digest --schedule "0 6 * * *"   # Set daily schedule
jarvis digest --schedule off   # Disable schedule
jarvis digest --schedule       # Show current schedule
```

## Saying "Good morning"

When chatting with Jarvis (CLI, desktop or browser), saying "Good morning" or "morning digest" starts the digest without the `digest` command.

## Configuration Reference

This is for the spoken digest.

### Sections

The `sections` list controls what the digest covers, in order of priority:

| Section | Sources | What it provides |
|---------|---------|-----------------|
| `health` | `oura`, `apple_health`, `strava` | Sleep, readiness, activity, workouts |
| `messages` | `gmail`, `google_tasks`, `slack`, `notion`, `imessage`, `github_notifications` | Email triage, tasks, texts, Slack, PRs |
| `calendar` | `gcalendar` | Today's events and schedule |
| `world` | `weather`, `hackernews`, `news_rss` | Weather forecast, tech news, RSS feeds |
| `music` | `spotify`, `apple_music` | Recently played tracks (opt-in) |

### TTS Voices

**Cartesia** (recommended, natural and expressive):
| Voice | ID | Description |
|-------|----|-------------|
| Alistair | `c8f7835e-28a3-4f0c-80d7-c1302ac62aae` | Sophisticated British male |
| Benedict | `3c0f09d6-e0d7-499c-a594-70c5b7b93048` | Polished, formal British male |
| Harrison | `df89f42f-f285-4613-adbf-14eedcec4c9e` | Crisp, professional British male |
| Sterling | `b134c304-d095-4d2b-a77a-914f5e8e84e7` | Deep, commanding, dignified |

**OpenAI TTS**:
| Voice | Description |
|-------|-------------|
| `onyx` | Deep male |
| `nova` | Female, warm |
| `alloy` | Neutral |
| `shimmer` | Female, expressive |

### Persona

The `persona` field loads a prompt file from `configs/openjarvis/prompts/personas/{name}.md`. The default `jarvis` persona delivers briefings with dry British wit, prioritizes urgent items, and interprets health data as trends rather than raw numbers.

To create a custom persona, add a new `.md` file in the personas directory.

### News Feeds

Add any RSS or Atom feed to `~/.openjarvis/connectors/news_rss.json`:

```json
{"feeds": [
  {"name": "Arxiv CS.AI", "url": "https://rss.arxiv.org/rss/cs.AI"},
  {"name": "Arxiv CS.LG", "url": "https://rss.arxiv.org/rss/cs.LG"},
  {"name": "NYT Top Stories", "url": "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml"},
  {"name": "TechCrunch", "url": "https://techcrunch.com/feed/"},
  {"name": "Bloomberg Markets", "url": "https://feeds.bloomberg.com/markets/news.rss"},
  {"name": "WSJ World News", "url": "https://feeds.a.dj.com/rss/RSSWorldNews.xml"},
  {"name": "Hacker News", "url": "https://hnrss.org/frontpage"}
]}
```

## API Endpoints

The digest is also available via the FastAPI server:

```bash
jarvis serve  # Start the server

# GET  /api/digest           Get today's digest text
# GET  /api/digest/audio     Stream the digest audio (MP3)
# POST /api/digest/generate  Force re-generation
# GET  /api/digest/history   Past digests
# GET  /api/digest/schedule  Current schedule config
# POST /api/digest/schedule  Update schedule {"enabled": true, "cron": "0 6 * * *"}
```

## Frontend

The desktop and browser apps show an inline audio player when a digest is generated. The **Connect** buttons in the setup wizard open the sign-in in a browser popup.

## Troubleshooting

**"No digest for today"**: run `jarvis digest --fresh` to generate one.

**Empty sections**: check connector status with `jarvis connect --list`. Ensure tokens haven't expired (Google/Spotify tokens expire after 1 hour and are auto-refreshed on next use).

**Weather not working**: OpenWeatherMap API keys can take up to 2 hours to activate after creation. Use the format `City,State,Country` (e.g., `Palo Alto,CA,US`).

**GitHub 403**: your personal access token needs the `notifications` permission under Account permissions (not Repository permissions).

**Audio not playing**: ensure `CARTESIA_API_KEY` or `OPENAI_API_KEY` is set. Check credits at https://play.cartesia.ai or https://platform.openai.com.
