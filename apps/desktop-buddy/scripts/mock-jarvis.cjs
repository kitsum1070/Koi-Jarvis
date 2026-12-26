/**
 * A stand-in for the Jarvis server, for driving the buddy without a model.
 * It answers the routes the buddy uses with canned replies and never plays
 * anything. Usage: node scripts/mock-jarvis.cjs [port]   (default 8765)
 *
 * It also streams lyrics for a made-up song that "plays" from when the buddy
 * connects. `POST /mock/lyrics` with any of { lines, lang, positionMs, status,
 * lyricsStatus, title, artist, album, player, site, cover } changes the song and
 * sends a fresh snapshot. GET /v1/lyrics/cover serves her star face as the cover.
 *
 * `POST /mock/reminder` with { id, origin, text, note } makes a reminder come due, and
 * `POST /mock/summary` with { text, note } sends the morning summary, and
 * `POST /mock/snoozed` with { origin } says it was set again elsewhere. Snoozing number 500
 * takes a second, and 404 is refused. GET /mock/log lists the reminders set again and the replies stopped. A message with
 * "fail" in it gets the server's error text as its reply, "slow" waits two seconds,
 * "forever" never answers, and "cut" runs a tool and then drops the connection halfway through the reply.
 *
 * With `preview` in the request, "story" is written a few words at a time, "ramble" goes on writing
 * until it is stopped, and "claim" is written, taken back and answered with something else.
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

/** A square of one colour, in place of a cover. */
const coverMock = (hue) =>
  `data:image/svg+xml,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><path fill="hsl(${hue} 45% 45%)" d="M0 0h9v9H0z"/></svg>`,
  )}`;

/**
 * Background music that only pretends to play. A search with "offline" in it fails, "nothing"
 * finds none. `POST /mock/music` changes the state and what searches and playlists give.
 */
function musicMock() {
  const songs = Array.from({ length: 12 }, (_, n) => ({
    title: `Song ${n + 1}`,
    artist: 'Mock artist',
    duration: 200 + n * 7,
    page: `https://music.youtube.com/watch?v=song${String(n).padStart(4, '0')}`,
    cover: coverMock(n * 40),
  }));
  const gives = {
    songs,
    playlists: [1, 2, 3].map((n) => ({
      name: `Playlist ${n}`,
      by: 'Mock user',
      link: `https://music.youtube.com/playlist?list=PLmock${n}`,
      cover: coverMock(n * 70),
    })),
    playlist: { name: 'Playlist 1', cover: coverMock(70), tracks: songs },
    account: { configured: true, signedIn: false, name: '', waiting: false, problem: '' },
    own: ['Liked on YouTube', 'Night drive', 'Study'].map((name, n) => ({
      name,
      link: `https://music.youtube.com/playlist?list=PLown${n}`,
      cover: n ? coverMock(n * 110) : '',
      count: n ? 6 - n : null,
      editable: n > 0,
      tracks: songs
        .slice(n, 6)
        .map((s, position) => ({ ...s, item: `${n}-${position}`, position })),
    })),
    /** What YouTube refuses with, when it should. */
    refuses: '',
  };
  const entry = ({ tracks: _tracks, ...list }) => list;
  const ownList = (link) => gives.own.find((l) => l.link === link);
  const changeOwn = (kind, { link, page, position, item, to }) => {
    const list = ownList(link);
    const { tracks } = list;
    const at = tracks.findIndex((t) => t.item === item);
    if (kind === 'add') {
      const song = { ...songs.find((s) => s.page === page), item: `new-${Date.now()}` };
      tracks.splice(position ?? tracks.length, 0, song);
    } else {
      const [song] = tracks.splice(at, 1);
      if (kind === 'move') tracks.splice(to, 0, song);
    }
    list.tracks = tracks.map((t, n) => ({ ...t, position: n }));
    list.count = tracks.length;
    return list;
  };
  const state = {
    state: 'stopped',
    title: null,
    query: '',
    page: '',
    canSkip: false,
    finding: '',
    volume: 0,
    defaultQuery: 'lofi',
    saved: [{ name: 'lofi', query: 'lofi' }],
    artist: '',
    cover: '',
    duration: null,
    position: 0,
    live: false,
    shuffle: false,
    playlist: null,
    preview: '',
    previewLeft: null,
  };
  /** Jarvis reports a song by its link on the main YouTube site. */
  const watched = (page) => page.replace('music.youtube', 'www.youtube');
  const playSong = (number) => {
    const { title, artist, duration, page, cover } = gives.playlist.tracks[number];
    Object.assign(state, { title, artist, duration, cover, state: 'playing', position: 0 });
    Object.assign(state, { query: state.playlist.link, page: watched(page), canSkip: true });
    Object.assign(state, { preview: '', previewLeft: null });
    state.playlist.number = number + 1;
  };
  const play = (query, page = '', index = 1) => {
    const isLink = /^https?:/.test(query);
    Object.assign(state, {
      state: 'playing',
      query,
      page: page || (isLink ? query : `https://www.youtube.com/watch?v=mock${index}`),
      title: state.saved.find((s) => s.query === (page || query))?.name ?? `${query} ${index}`,
      canSkip: !isLink,
      artist: '',
      cover: '',
      duration: 240,
      position: 0,
      playlist: null,
      preview: '',
      previewLeft: null,
    });
    const song = gives.songs.find((s) => s.page === query);
    if (song) Object.assign(state, song, { page: watched(query) });
    state.index = index;
  };
  return (url, body, json) => {
    const data = JSON.parse(body || '{}');
    if (url === '/mock/music') {
      Object.assign(gives, data.gives);
      Object.assign(state, data.state);
      return json(200, state);
    }
    const youtube = /music\/(?:account\/(playlists|find)|playlist\/(add|remove|move))$/.exec(url);
    if (youtube) {
      const [, look, change] = youtube;
      if (gives.refuses) return json(400, { detail: gives.refuses });
      if (change) return json(200, changeOwn(change, data));
      if (look === 'playlists') return json(200, { results: gives.own.map(entry) });
      const words = data.query.toLowerCase();
      const results = gives.own.flatMap((l) =>
        l.tracks
          .filter((t) => t.title.toLowerCase().includes(words))
          .map((t) => ({ ...t, playlist: l.name })),
      );
      return json(200, { results });
    }
    switch (url.slice('/v1/buddy/music'.length)) {
      case '/stop': {
        const stopped = state.state === 'playing';
        state.state = 'stopped';
        return json(200, { stopped });
      }
      case '/play':
        play(data.query || state.defaultQuery, data.page, data.index);
        break;
      case '/pause':
        state.state = 'paused';
        break;
      case '/resume':
        if (state.title) state.state = 'playing';
        else play(state.defaultQuery);
        break;
      case '/next':
        if (state.playlist) playSong(state.playlist.number % gives.playlist.tracks.length);
        else play(state.query, '', state.index + 1);
        break;
      case '/previous':
        playSong(Math.max(0, state.playlist.number - 2));
        break;
      case '/shuffle':
        state.shuffle = data.shuffle;
        break;
      case '/seek':
        state.position = data.seconds;
        break;
      case '/preview':
        if (data.page && state.state === 'playing') state.state = 'paused';
        else if (!data.page && state.state === 'paused') state.state = 'playing';
        Object.assign(state, { preview: data.page, previewLeft: data.page ? 18 : null });
        break;
      case '/account':
        return json(200, gives.account);
      case '/account/sign-in':
        gives.account.waiting = true;
        return json(200, { url: 'https://accounts.google.com/mock' });
      case '/account/sign-out':
        Object.assign(gives.account, { signedIn: false, name: '' });
        return json(200, gives.account);
      case '/playlist':
        if (ownList(data.link)) return json(200, ownList(data.link));
        if (data.link.includes('private'))
          return json(400, { detail: 'YouTube Music could not open that playlist.' });
        return json(200, { ...gives.playlist, link: data.link });
      case '/playlist/play': {
        const { name, tracks } = gives.playlist;
        if (data.shuffle !== undefined) state.shuffle = data.shuffle;
        state.playlist = { name, link: data.link, number: 1, count: tracks.length };
        playSong(data.start ?? 0);
        break;
      }
      case '/find':
        if (data.query.includes('offline')) {
          const detail = 'Could not reach YouTube. Check the internet connection.';
          return json(400, { detail });
        }
        return json(200, { results: data.query.includes('nothing') ? [] : gives[data.kind] });
      case '/search': {
        if (data.query.includes('offline')) {
          const detail = 'Could not reach YouTube. Check the internet connection.';
          return json(400, { detail });
        }
        const results = [1, 2, 3].map((n) => ({
          title: `${data.query} ${n}`,
          channel: 'Mock channel',
          duration: n === 3 ? null : n * 2000,
          url: `https://www.youtube.com/watch?v=mock${n}`,
          live: n === 3,
        }));
        return json(200, { results: data.query.includes('nothing') ? [] : results });
      }
      case '/settings':
        if (data.moving) state.heard = [...(state.heard ?? []), data.volume];
        else if (data.volume !== undefined) state.volume = data.volume;
        if (data.default_query) state.defaultQuery = data.default_query;
        if (data.saved) state.saved = data.saved;
        break;
    }
    return json(200, state);
  };
}

/** The live agent events: tools starting and ending, and reminders coming due. */
function eventsMock() {
  const sockets = new Set();
  const wss = new WebSocketServer({ noServer: true });
  wss.on('connection', (ws) => {
    sockets.add(ws);
    ws.on('close', () => sockets.delete(ws));
  });
  return {
    listeners: () => sockets.size,
    publish: (type, data = {}) => {
      for (const ws of sockets) ws.send(JSON.stringify({ type, data }));
    },
    upgrade: (req, socket, head) => {
      if (!req.url?.startsWith('/v1/agents/events')) return false;
      wss.handleUpgrade(req, socket, head, (ws) => wss.emit('connection', ws, req));
      return true;
    },
  };
}

function reply(text) {
  const frames = [
    { choices: [{ delta: { role: 'assistant' } }] },
    ...text.split(' ').map((w, i) => ({ choices: [{ delta: { content: i ? ` ${w}` : w } }] })),
    { choices: [{ delta: {}, finish_reason: 'stop' }] },
  ];
  return frames.map((f) => `data: ${JSON.stringify(f)}\n\n`).join('') + 'data: [DONE]\n\n';
}

const STORY = Array.from(
  { length: 14 },
  (_, i) =>
    `Part ${i + 1}. The small red boat left the harbour before the sun was up, and nobody on the quay saw it go.`,
).join('\n\n');

/** Writes `text` as Jarvis does for a client that asked for a preview, a few words at a time. */
async function writeAloud(res, text) {
  for (const words of text.match(/(?:\S+\s*){1,6}/g)) {
    if (res.destroyed) return;
    res.write(`event: reply_text\ndata: ${JSON.stringify({ text: words })}\n\n`);
    await new Promise((r) => setTimeout(r, 60));
  }
}

async function preview(res, message) {
  if (message.includes('ramble')) {
    while (!res.destroyed) await writeAloud(res, 'And another thing, while I am at it. ');
  } else if (message.includes('claim')) {
    await writeAloud(res, 'I have added milk to your list.');
    res.write('event: reply_withdrawn\ndata: {}\n\n');
    await new Promise((r) => setTimeout(r, 400));
    res.end(reply('I could not add milk to your list.'));
  } else {
    await writeAloud(res, STORY);
    res.end(reply(STORY));
  }
}

function answerFor(message) {
  const text = message.toLowerCase();
  if (text.includes('fail')) return 'Sorry, an error occurred: the model is not loaded.';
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
  const events = eventsMock();
  const music = musicMock();
  const log = [];
  const server = http.createServer((req, res) => {
    let body = '';
    req.on('data', (c) => (body += c));
    req.on('end', () => {
      const json = (status, data) => {
        res.writeHead(status, { 'content-type': 'application/json' });
        res.end(JSON.stringify(data));
      };
      if (lyrics.routes(req, body, json, res) !== false) return;
      if (req.url === '/mock/reminder' && req.method === 'POST') {
        events.publish('reminder_due', JSON.parse(body || '{}'));
        return json(200, { listeners: events.listeners() });
      }
      if (req.url === '/mock/summary' && req.method === 'POST') {
        events.publish('morning_summary', JSON.parse(body));
        return json(200, {});
      }
      if (req.url === '/mock/snoozed' && req.method === 'POST') {
        events.publish('reminder_snoozed', JSON.parse(body));
        return json(200, {});
      }
      if (req.url === '/mock/log') return json(200, log);
      const later = /^\/v1\/daily\/reminders\/(\d+)\/later$/.exec(req.url ?? '');
      if (later) {
        const id = Number(later[1]);
        if (id === 404) return json(404, { detail: 'Reminder not found.' });
        const { due_at } = JSON.parse(body);
        events.publish('reminder_snoozed', { id, origin: id });
        log.push({ later: id, minutes: Math.round((due_at - Date.now() / 1000) / 60) });
        setTimeout(() => json(200, { id: id + 1000, due_at }), id === 500 ? 1000 : 0);
        return;
      }
      if (req.url === '/health') return json(200, { status: 'ok' });
      if (req.url === '/v1/models') return json(200, { data: [{ id: 'mock-model' }] });
      if (req.url === '/v1/chat/completions' && req.method === 'POST') {
        const { messages = [], preview: wanted = false } = JSON.parse(body || '{}');
        const last = messages.filter((m) => m.role === 'user').at(-1)?.content ?? '';
        res.writeHead(200, { 'content-type': 'text/event-stream' });
        if (last.includes('forever')) {
          events.publish('tool_call_start');
          res.write(reply('Never').split('\n\n')[0] + '\n\n');
          res.on('close', () => log.push({ stopped: last }));
          return;
        }
        if (wanted && /story|ramble|claim/.test(last)) {
          res.on('close', () => res.writableEnded || log.push({ stopped: last }));
          void preview(res, last);
          return;
        }
        if (last.includes('cut')) {
          events.publish('tool_call_start');
          res.write(reply('Half a').split('data: [DONE]')[0]);
          setTimeout(() => res.destroy(), 400);
          return;
        }
        setTimeout(() => res.end(reply(answerFor(last))), last.includes('slow') ? 2000 : 400);
        return;
      }
      if (/^\/(v1\/buddy|mock)\/music/.test(req.url ?? '')) return music(req.url, body, json);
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
  server.on('upgrade', (req, socket, head) => {
    if (!events.upgrade(req, socket, head)) lyrics.upgrade(req, socket, head);
  });
  return server;
}

if (require.main === module) {
  const port = Number(process.argv[2] ?? 8765);
  createMock().listen(port, '127.0.0.1', () =>
    console.log(`Mock Jarvis on http://127.0.0.1:${port}`),
  );
}

module.exports = { createMock };
