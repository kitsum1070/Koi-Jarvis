/**
 * Measures how well the lyrics keep time on the real desktop (the island beside
 * her, so they are in her window).
 *
 *   node scripts/lyrics-timing.cjs
 *
 * Starts the built buddy (muted, throwaway profile) against the running Jarvis
 * server, then runs the repo's silent fixture player (scripts/lyrics_fixture.py),
 * which pins Jarvis to itself, plays, pauses, seeks and changes song. The page
 * records every change of the line being sung; afterwards each change is compared with
 * the moment the fixture's own clock says it was due.
 *
 * Reports the line timing error (target: p95 at most 150 ms) and how fast a
 * pause, a seek and a song change showed (target: within 500 ms).
 */
const { _electron: electron } = require('playwright');
const { spawn } = require('node:child_process');
const { mkdtempSync, readFileSync, rmSync, writeFileSync } = require('node:fs');
const { join } = require('node:path');
const { tmpdir } = require('node:os');

const REPO = join(__dirname, '..', '..', '..');
const URL = process.env.OPENJARVIS_URL || 'http://127.0.0.1:8000';
const PYTHON = process.env.JARVIS_PYTHON || join(REPO, '.venv', 'Scripts', 'python.exe');
const LEAD_S = 0.15;
const LINE_GAP_S = 3.0;
const FIRST_LINE_S = 2.0;

function fixtureLines(title) {
  const word = title.split(' ')[0].toLowerCase();
  return Array.from({ length: 28 }, (_, i) => ({
    start: FIRST_LINE_S + i * LINE_GAP_S,
    text: `${word} line ${String(i + 1).padStart(2, '0')}`,
  }));
}

/** The line showing at a player position, as the strip should show it. */
function lineAtPos(title, pos) {
  const p = pos + LEAD_S;
  return fixtureLines(title).find((l) => l.start <= p && p < l.start + LINE_GAP_S)?.text ?? '';
}

function run(cmd, args) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, { cwd: REPO, stdio: ['ignore', 'inherit', 'inherit'] });
    child.on('exit', (code) =>
      code === 0 ? resolve() : reject(new Error(`${cmd} exited ${code}`)),
    );
    child.on('error', reject);
  });
}

const pct = (xs, p) => {
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.ceil((p / 100) * s.length) - 1)];
};

async function main() {
  const profile = mkdtempSync(join(tmpdir(), 'buddy-profile-'));
  writeFileSync(
    join(profile, 'settings.json'),
    JSON.stringify({
      settingsVersion: 3,
      jarvisUrl: URL,
      lyricsLook: { design: 'island', islandPlace: 'her' },
    }),
  );
  const timelinePath = join(profile, 'timeline.json');
  const app = await electron.launch({
    args: ['.', '--mute-audio'],
    cwd: join(__dirname, '..'),
    env: { ...process.env, OPENJARVIS_URL: URL, BUDDY_USER_DATA: profile },
  });
  let records = [];
  let timeline = [];
  try {
    const page = await app.firstWindow();
    await page.waitForSelector('.sprite');
    await page.evaluate(() => {
      const log = [];
      window.__strip = log;
      const record = () => {
        const el = document.querySelector('.ly-her .ly-sung');
        const text = el?.textContent ?? '';
        const paused = Boolean(el && document.querySelector('.ly-her .ly.paused'));
        const last = log[log.length - 1];
        if (!last || last.text !== text || last.paused !== paused)
          log.push({ t: Date.now(), text, paused });
      };
      new MutationObserver(record).observe(document.body, {
        subtree: true,
        childList: true,
        characterData: true,
        attributes: true,
        attributeFilter: ['class'],
      });
      record();
    });
    await run(PYTHON, ['scripts/lyrics_fixture.py', '--url', URL, '--timeline', timelinePath]);
    await page.waitForTimeout(500);
    records = await page.evaluate(() => window.__strip);
    timeline = JSON.parse(readFileSync(timelinePath, 'utf8'));
  } finally {
    await app.close();
    rmSync(profile, { recursive: true, force: true });
  }

  // Each line change the fixture's clock says was due while it played on undisturbed.
  const due = [];
  const reactions = [];
  timeline.forEach((ev, i) => {
    const next = timeline[i + 1];
    const t0 = ev.t * 1000;
    const until = next ? next.t * 1000 : t0;
    if (ev.event === 'play' || ev.event === 'seek') {
      for (const line of fixtureLines(ev.title)) {
        const at = t0 + (line.start - LEAD_S - ev.pos) * 1000;
        if (at > t0 + 50 && at < until - 50) due.push({ at, text: line.text });
      }
      reactions.push({ kind: ev.event, at: t0, text: lineAtPos(ev.title, ev.pos), paused: false });
    } else if (ev.event === 'pause') {
      reactions.push({ kind: 'pause', at: t0, text: lineAtPos(ev.title, ev.pos), paused: true });
    }
  });

  const errors = [];
  const missing = [];
  for (const d of due) {
    const seen = records.find((r) => r.text === d.text && r.t >= d.at - 1500);
    if (!seen || seen.t > d.at + 2000) missing.push(d.text);
    else errors.push(seen.t - d.at);
  }
  console.log('');
  console.log(`Line changes checked: ${errors.length}, missed: ${missing.length}`);
  if (errors.length) {
    const abs = errors.map(Math.abs);
    console.log(
      `Timing error ms: median ${Math.round(pct(errors, 50))}, p95 |error| ${Math.round(pct(abs, 95))}, max |error| ${Math.round(Math.max(...abs))}`,
    );
  }
  for (const r of reactions) {
    const same = (x) => x.text === r.text && x.paused === r.paused;
    // Already showing what is due (the strip was empty before the first line, say): no wait.
    const before = records.filter((x) => x.t <= r.at).at(-1);
    const seen = before && same(before) ? { t: r.at } : records.find((x) => x.t > r.at && same(x));
    console.log(
      `${r.kind.padEnd(5)} shown after ${seen ? `${Math.round(seen.t - r.at)} ms` : 'never'} ("${r.text || '(nothing)'}"${r.paused ? ', dimmed' : ''})`,
    );
  }
  if (missing.length) console.log('Missed:', missing.join(', '));
  const p95 = errors.length ? pct(errors.map(Math.abs), 95) : Infinity;
  process.exit(p95 <= 150 && missing.length === 0 ? 0 : 1);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
