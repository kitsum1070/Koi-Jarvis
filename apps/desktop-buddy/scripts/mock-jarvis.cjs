/**
 * A stand-in for the Jarvis server, for driving the buddy without a model.
 * It answers the routes the buddy uses with canned replies and never plays
 * anything. Usage: node scripts/mock-jarvis.cjs [port]   (default 8765)
 *
 * It also streams lyrics for a made-up song that "plays" from when the buddy
 * connects. `POST /mock/lyrics` with any of { lines, lang, positionMs, status,
 * lyricsStatus, title, artist, album, player, site, cover } changes the song and
 * sends a fresh snapshot. GET /v1/lyrics/cover serves her star face as the cover.
 */
const http = require('node:http');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { WebSocketServer } = require('ws');

const DEMO_LINES = [
  'Quiet lantern on the sill',
  'Paper boats along the rain',
  'Every street lamp hums the same',
  'Hold the line until the morning comes',
].map((text, i) => ({ startMs: 1000 + i * 4000, endMs: 4800 + i * 4000, text }));

function lyricsMock() {
  const state = {
    settings: { show: true, online: false, global_offset_ms: 0, hide_fullscreen: true, pin: '' },
    title: 'Quiet Lantern',
    artist: 'The Test Fixtures',
    album: 'Night Fixtures',
    player: 'Mock player',
    site: '',
    cover: true,
    lines: DEMO_LINES,
    lang: 'en',
    lyricsStatus: 'synced',
    status: 'playing',
    positionMs: 0,
    since: Date.now(),
    seq: 1,
    songOffsetMs: 0,
    hidden: false,
  };
  const sockets = new Set();
  const position = () =>
    state.status === 'playing' ? state.positionMs + (Date.now() - state.since) : state.positionMs;
  const lyrics = () => ({
    status: state.hidden && state.lyricsStatus === 'synced' ? 'hidden' : state.lyricsStatus,
    lines: state.lyricsStatus === 'synced' && !state.hidden ? state.lines : [],
    lang: state.lang,
    offsetMs: state.settings.global_offset_ms + state.songOffsetMs,
    songOffsetMs: state.songOffsetMs,
    provider: 'local',
    hasPlain: true,
    hidden: state.hidden,
  });
  const snapshot = () => ({
    type: 'snapshot',
    v: 1,
    show: state.settings.show,
    fullscreen: false,
    available: true,
    track: {
      key: `mock-${state.title}`,
      title: state.title,
      artist: state.artist,
      durationMs: 180000,
      player: state.player,
      source: 'windows',
      album: state.album,
      cover: state.cover ? 'mockcover01' : '',
      site: state.site,
    },
    playback: { status: state.status, positionMs: Math.round(position()), rate: 1, seq: state.seq },
    lyrics: lyrics(),
  });
  const broadcast = (msg) => {
    for (const ws of sockets) ws.send(JSON.stringify(msg));
  };
  const wss = new WebSocketServer({ noServer: true });
  wss.on('connection', (ws) => {
    sockets.add(ws);
    ws.on('close', () => sockets.delete(ws));
    ws.on('message', (raw) => {
      try {
        const msg = JSON.parse(String(raw));
        if (msg.type === 'hello' || msg.type === 'resync') ws.send(JSON.stringify(snapshot()));
      } catch {
        // ignore
      }
    });
  });
  const routes = (req, body, json, res) => {
    const url = req.url ?? '';
    if (url === '/mock/lyrics' && req.method === 'POST') {
      const patch = JSON.parse(body || '{}');
      state.positionMs = position();
      Object.assign(state, patch);
      state.since = Date.now();
      state.seq += 1;
      broadcast(snapshot());
      return json(200, snapshot());
    }
    if (!url.startsWith('/v1/lyrics/')) return false;
    const data = JSON.parse(body || '{}');
    if (url === '/v1/lyrics/now') return json(200, snapshot());
    if (url === '/v1/lyrics/full') {
      return json(200, {
        track: snapshot().track,
        status: 'synced',
        text: state.lines.map((l) => l.text).join('\n'),
      });
    }
    if (url === '/v1/lyrics/settings') {
      if (req.method === 'PUT') {
        const before = { ...state.settings };
        Object.assign(state.settings, data);
        if (before.show !== state.settings.show)
          broadcast({
            type: 'display',
            show: state.settings.show,
            fullscreen: false,
            available: true,
          });
        if (before.global_offset_ms !== state.settings.global_offset_ms)
          broadcast({ type: 'lyrics', ...lyrics() });
      }
      return json(200, { ...state.settings, enabled: true, folder: '' });
    }
    if (url === '/v1/lyrics/display') {
      state.settings.show = Boolean(data.show);
      broadcast({ type: 'display', show: state.settings.show, fullscreen: false, available: true });
      return json(200, snapshot());
    }
    if (url === '/v1/lyrics/offset') {
      state.songOffsetMs = data.reset ? 0 : state.songOffsetMs + (data.delta_ms ?? 0);
      broadcast({ type: 'lyrics', ...lyrics() });
      return json(200, snapshot());
    }
    if (url === '/v1/lyrics/hide-song') {
      state.hidden = Boolean(data.hidden);
      broadcast({ type: 'lyrics', ...lyrics() });
      return json(200, snapshot());
    }
    if (url === '/v1/lyrics/wrong') {
      state.lyricsStatus = 'none';
      broadcast({ type: 'lyrics', ...lyrics() });
      return json(200, snapshot());
    }
    if (url === '/v1/lyrics/cache') return json(200, { cleared: true });
    if (url === '/v1/lyrics/cover') {
      if (!state.cover) return json(404, { detail: 'No cover art.' });
      res.writeHead(200, { 'content-type': 'image/png' });
      res.end(readFileSync(join(__dirname, '../assets/koi/koi_star.png')));
      return true;
    }
    if (url === '/v1/lyrics/details') {
      return json(200, {
        key: `mock-${state.title}`,
        year: '2024',
        album: state.album,
        videoId: 'mockVideo01',
        albumId: 'MPREmockAlbum',
      });
    }
    return json(404, { detail: 'Not in the mock.' });
  };
  const upgrade = (req, socket, head) => {
    if (!req.url?.startsWith('/v1/lyrics/stream')) {
      socket.destroy();
      return;
    }
    wss.handleUpgrade(req, socket, head, (ws) => wss.emit('connection', ws, req));
  };
  return { routes, upgrade };
}

function reply(text) {
  const frames = [
    { choices: [{ delta: { role: 'assistant' } }] },
    ...text.split(' ').map((w, i) => ({ choices: [{ delta: { content: i ? ` ${w}` : w } }] })),
    { choices: [{ delta: {}, finish_reason: 'stop' }] },
  ];
  return frames.map((f) => `data: ${JSON.stringify(f)}\n\n`).join('') + 'data: [DONE]\n\n';
}

function answerFor(message) {
  const text = message.toLowerCase();
  if (text.includes('music')) return 'Now playing some lofi beats for you. Enjoy!';
  if (text.includes('voice')) return 'Voice Clip is starting in its own window.';
  if (text.includes('weather')) {
    return (
      "I don't have access to real-time weather data directly, but based on my previous " +
      'search, today in London is cloudy with a high of around 48°F (approx. 9°C) and light ' +
      'winds. Would you like me to look up a more detailed forecast, such as the chance of ' +
      'rain this afternoon, the overnight low or the outlook for the rest of the week?'
    );
  }
  return 'Hello! Jarvis is listening. What shall we do today?';
}

function createMock() {
  const lyrics = lyricsMock();
  const server = http.createServer((req, res) => {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      const json = (status, data) => {
        res.writeHead(status, { 'content-type': 'application/json' });
        res.end(JSON.stringify(data));
      };
      if (lyrics.routes(req, body, json, res) !== false) return;
      if (req.url === '/health') return json(200, { status: 'ok' });
      if (req.url === '/v1/models') return json(200, { data: [{ id: 'mock-model' }] });
      if (req.url === '/v1/chat/completions' && req.method === 'POST') {
        const { messages = [] } = JSON.parse(body || '{}');
        const last = messages.filter((m) => m.role === 'user').at(-1)?.content ?? '';
        res.writeHead(200, { 'content-type': 'text/event-stream' });
        setTimeout(() => res.end(reply(answerFor(last))), 400);
        return;
      }
      if (req.url === '/v1/buddy/music') {
        return json(200, { playing: false, title: null, volume: 0, defaultQuery: 'lofi' });
      }
      if (req.url === '/v1/buddy/music/stop') return json(200, { stopped: false });
      if (req.url === '/v1/buddy/music/settings')
        return json(200, { volume: 0, defaultQuery: 'lofi' });
      if (req.url === '/v1/buddy/warm') return json(200, { model: 'mock-model', ready: true });
      if (req.url === '/v1/buddy/startpage/status') {
        return json(200, { configured: false, signedIn: false, email: null });
      }
      if (req.url?.startsWith('/v1/buddy/tools/')) {
        return json(200, { success: true, content: 'Done (mock).' });
      }
      return json(404, { detail: 'Not in the mock.' });
    });
  });
  server.on('upgrade', lyrics.upgrade);
  return server;
}

if (require.main === module) {
  const port = Number(process.argv[2] ?? 8765);
  createMock().listen(port, '127.0.0.1', () =>
    console.log(`Mock Jarvis on http://127.0.0.1:${port}`),
  );
}

module.exports = { createMock };
