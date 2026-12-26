import { useEffect, useRef, useState, type ReactNode } from 'react';
import {
  countText,
  coverOf,
  kindOf,
  lengthText,
  sameMusic,
  savedNow,
  totalText,
  type MusicMatch,
  type MusicSettings,
  type MusicStatus,
  type OwnSong,
  type Playlist,
  type PlaylistChange,
  type PlaylistMatch,
  type SavedMusic,
  type Song,
} from '@shared/music';
import { Cover, Icon, IconButton, PreviewNote, Row, RowMenu } from './MusicParts';
import { MusicPlayerBar } from './MusicPlayerBar';
import { useYouTube } from './useYouTube';
import { YouTubePlaylists } from './YouTubePlaylists';
import './music-settings.css';

/** Music also changes from chat, her menu and by ending, so the page keeps looking. */
const LOOK_MS = 2000;
/** A search starts once typing rests for this long, or with Enter. */
const TYPING_MS = 500;

const KINDS = {
  songs: 'Songs',
  playlists: 'Playlists',
  videos: 'Videos',
  own: 'In your playlists',
};
type Kind = keyof typeof KINDS;

type Found =
  | { kind: 'songs' | 'own'; words: string; list: (Song & { playlist?: string })[] }
  | { kind: 'playlists'; words: string; list: PlaylistMatch[] }
  | { kind: 'videos'; words: string; list: MusicMatch[] };

/** A playlist the user opened: its name at once, its songs a moment later. */
interface Opened {
  item: SavedMusic;
  list: Playlist | null;
  problem: string;
}

function problemText(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e);
  return text.replace(/^Error invoking remote method '[^']+': (?:\w*Error: )?/, '');
}

/** The name on the list for a search or link, or the words themselves. */
function nameOf(query: string, m: MusicStatus): string {
  return m.saved.find((s) => s.query === query)?.name ?? query;
}

function dots(...parts: (string | number | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(' · ');
}

async function look(words: string, kind: Kind): Promise<Found> {
  const { songs, playlists, search, account } = window.buddy.music;
  if (kind === 'own') return { kind, words, list: await account.songs(words) };
  if (kind === 'songs') return { kind, words, list: await songs(words) };
  if (kind === 'playlists') return { kind, words, list: await playlists(words) };
  return { kind, words, list: await search(words) };
}

function SearchBox({
  value,
  label,
  onChange,
  onEnter,
}: {
  value: string;
  label: string;
  onChange: (value: string) => void;
  onEnter?: () => void;
}) {
  const box = useRef<HTMLInputElement>(null);
  return (
    <form
      className="ms-search"
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        onEnter?.();
      }}
    >
      <Icon name="find" />
      <input
        ref={box}
        value={value}
        maxLength={300}
        placeholder={label}
        aria-label={label}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== 'Escape' || !value) return;
          // Escape empties the box first; the panel closes with the next one.
          e.stopPropagation();
          onChange('');
        }}
      />
      {value && (
        <IconButton
          icon="close"
          label="Clear the search"
          onClick={() => {
            onChange('');
            box.current?.focus();
          }}
        />
      )}
    </form>
  );
}

export function MusicSection({
  up,
  volume,
  onVolume,
  onSave,
}: {
  /** Jarvis is running; null while that is not known yet. */
  up: boolean | null;
  volume: number;
  onVolume: (volume: number) => void;
  onSave: (patch: Partial<MusicSettings>) => Promise<boolean>;
}) {
  const [heard, setHeard] = useState<{ music: MusicStatus; at: number } | null>(null);
  /** What the user just asked for, by name, until it plays. */
  const [finding, setFinding] = useState('');
  const [problem, setProblem] = useState('');
  const [words, setWords] = useState('');
  const [kind, setKind] = useState<Kind>('songs');
  const [searching, setSearching] = useState(false);
  const [searchProblem, setSearchProblem] = useState('');
  const [found, setFound] = useState<Found | null>(null);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [filter, setFilter] = useState('');
  const [sampling, setSampling] = useState('');
  /** What was just done, and how to take it back. */
  const [done, setDone] = useState<{ text: string; undo: () => void } | null>(null);
  /** A playlist on YouTube is being changed. */
  const [changing, setChanging] = useState(false);
  /** The entry that just moved, to give the keyboard back to. */
  const moved = useRef('');
  const youtube = useYouTube(!!up, problemText);
  /** Counts actions, so that an answer from before one cannot undo what it did. */
  const actions = useRef(0);
  const searches = useRef(0);
  const typing = useRef<number | undefined>(undefined);
  const undo = useRef<HTMLButtonElement>(null);
  const restore = useRef<(item: SavedMusic, at: number) => void>(() => {});
  const setMusic = (music: MusicStatus) => setHeard({ music, at: performance.now() });

  useEffect(() => {
    if (!up) return;
    let active = true;
    let timer: number | undefined;
    const ask = async () => {
      const before = actions.current;
      try {
        const now = await window.buddy.music.status();
        if (active && before === actions.current) {
          if (Array.isArray(now.saved) && 'previewLeft' in now) setMusic(now);
          else setProblem('Restart Jarvis to use this page.');
        }
      } catch (e) {
        if (active && before === actions.current) setProblem(problemText(e));
      }
      if (active) timer = window.setTimeout(() => void ask(), LOOK_MS);
    };
    void ask();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [up]);

  useEffect(() => {
    if (done) undo.current?.focus();
  }, [done]);

  useEffect(() => {
    if (!moved.current) return;
    const row = document.querySelector(`[data-item="${CSS.escape(moved.current)}"]`);
    row?.querySelector<HTMLElement>('[popovertarget]')?.focus();
    moved.current = '';
  }, [opened]);

  useEffect(() => () => window.clearTimeout(typing.current), []);

  if (!heard) {
    return (
      <p className={problem ? 'note error' : 'hint'} role={problem ? 'alert' : 'status'}>
        {problem ||
          (up === false
            ? 'Your music is kept in Jarvis. It shows here once Jarvis is running.'
            : 'Loading your music…')}
      </p>
    );
  }
  const { music, at } = heard;

  const act = async (run: () => Promise<MusicStatus | void>, name = '') => {
    const mine = ++actions.current;
    setProblem('');
    setFinding(name);
    try {
      const now = await run();
      if (mine === actions.current && now) setMusic(now);
    } catch (e) {
      if (mine === actions.current) setProblem(problemText(e));
    } finally {
      if (mine === actions.current) {
        actions.current++;
        setFinding('');
      }
    }
  };

  const save = async (patch: Partial<MusicSettings>) => {
    actions.current++;
    setHeard({ at, music: { ...music, ...patch } });
    if (!(await onSave(patch))) setHeard({ at, music });
    actions.current++;
  };
  const isKept = (query: string) => music.saved.some((s) => sameMusic(s.query, query));
  const remove = (item: SavedMusic) => {
    const at = music.saved.findIndex((s) => s.query === item.query);
    setDone({ text: `Removed ${item.name}.`, undo: () => restore.current(item, at) });
    void save({ saved: music.saved.filter((s) => s.query !== item.query) });
  };
  // Undo is pressed later, when the list may be another one.
  restore.current = (item, at) => {
    if (isKept(item.query)) return;
    const saved = [...music.saved];
    saved.splice(at, 0, item);
    void save({ saved });
  };
  const toggleKept = (item: SavedMusic) => {
    setDone(null);
    if (!isKept(item.query)) void save({ saved: [...music.saved, item] });
    else if (!sameMusic(item.query, music.defaultQuery))
      void save({ saved: music.saved.filter((s) => !sameMusic(s.query, item.query)) });
    else setProblem(`${item.name} plays for “bg music”. Choose another one for that first.`);
  };

  /** Changes a playlist on YouTube, and shows it as it is then. */
  const change = async (what: PlaylistChange, text = '', undoing?: (list: Playlist) => void) => {
    if (changing) return;
    setChanging(true);
    setProblem('');
    setDone(null);
    try {
      const list = await window.buddy.music.change(what);
      const { tracks: _tracks, ...entry } = list;
      youtube.update(entry);
      if (what.kind === 'move') moved.current = what.item;
      setOpened((now) => (now?.list?.link === list.link ? { ...now, list } : now));
      if (text) setDone({ text, undo: () => undoing?.(list) });
    } catch (e) {
      setProblem(problemText(e));
    } finally {
      setChanging(false);
    }
  };
  const addTo = (list: { name: string; link: string }, song: { name: string; page: string }) =>
    void change(
      { kind: 'add', link: list.link, page: song.page },
      `Added to ${list.name}.`,
      (now) => {
        const added = now.tracks.findLast((t) => sameMusic(t.page, song.page)) as
          OwnSong | undefined;
        if (added) void change({ kind: 'remove', link: list.link, item: added.item });
      },
    );

  const open = async (item: SavedMusic) => {
    setDone(null);
    setFilter('');
    setOpened({ item, list: null, problem: '' });
    const answer = (patch: Partial<Opened>) =>
      setOpened((now) => (now?.item === item ? { ...now, ...patch } : now));
    try {
      answer({ list: await window.buddy.music.playlist(item.query) });
    } catch (e) {
      answer({ problem: problemText(e) });
    }
  };

  const search = async (text: string, wanted: Kind) => {
    window.clearTimeout(typing.current);
    const mine = ++searches.current;
    setSearchProblem('');
    if (!text) {
      setSearching(false);
      setFound(null);
      return;
    }
    const link = kindOf(text);
    if (link === 'playlist') {
      setWords('');
      setSearching(false);
      setFound(null);
      void open({ name: 'Playlist', query: text });
      return;
    }
    if (link !== 'search' && wanted !== 'videos') {
      wanted = 'videos';
      setKind(wanted);
    }
    setSearching(true);
    try {
      const answer = await look(text, wanted);
      if (mine === searches.current) setFound(answer);
    } catch (e) {
      if (mine === searches.current) setSearchProblem(problemText(e));
    } finally {
      if (mine === searches.current) setSearching(false);
    }
  };
  const type = (value: string) => {
    setWords(value);
    window.clearTimeout(typing.current);
    const text = value.trim();
    if (!text) void search('', kind);
    else typing.current = window.setTimeout(() => void search(text, kind), TYPING_MS);
  };

  const playing = music.state === 'playing';
  const now = savedNow(music);
  const looking = finding || (music.finding && nameOf(music.finding, music));
  const title = music.title ?? nameOf(music.defaultQuery, music);
  const pause = () => void act(() => window.buddy.music.pause());
  const resume = () =>
    void act(() => window.buddy.music.resume(), music.state === 'paused' ? '' : title);
  const playList = (item: SavedMusic, shuffle: boolean) =>
    void act(() => window.buddy.music.playPlaylist({ link: item.query, shuffle }), item.name);

  /** Pressing what plays pauses it, and what is paused carries on. */
  const press = (current: boolean, start: () => void) =>
    current ? (playing ? pause : resume) : start;
  const pressLabel = (current: boolean, name: string) =>
    `${current && playing ? 'Pause' : 'Play'} ${name}`;

  const previewing = sampling || music.preview;
  const preview = async (page: string) => {
    const stopping = previewing === page;
    setSampling(stopping ? '' : page);
    await act(() => window.buddy.music.preview(stopping ? '' : page));
    setSampling((s) => (s === page ? '' : s));
  };
  const editable = (youtube.account?.signedIn && youtube.lists?.filter((l) => l.editable)) || [];
  const songActions = (page: string, name: string, cover: string) => (
    <>
      <IconButton
        icon={previewing === page ? 'stop' : 'headphones'}
        label={previewing === page ? 'Stop the preview' : `Preview ${name}`}
        onClick={() => void preview(page)}
      />
      {editable.length ? (
        <RowMenu label={`Add ${name}`} icon={isKept(page) ? 'check' : 'plus'}>
          <button type="button" onClick={() => toggleKept({ name, query: page, cover })}>
            {isKept(page) ? 'Remove from Your music' : 'Your music'}
          </button>
          {editable.map((list) => (
            <button key={list.link} type="button" onClick={() => addTo(list, { name, page })}>
              {list.name}
            </button>
          ))}
        </RowMenu>
      ) : (
        <IconButton
          icon={isKept(page) ? 'check' : 'plus'}
          label={`Keep ${name}`}
          pressed={isKept(page)}
          onClick={() => toggleKept({ name, query: page, cover })}
        />
      )}
    </>
  );
  /** What can be done with a song in one of the user's own playlists. */
  const ownActions = (list: Playlist, song: OwnSong, whole: boolean) => {
    const at = list.tracks.indexOf(song);
    const place = (n: number) => (list.tracks[n] as OwnSong | undefined)?.position;
    const { link } = list;
    const move = (n: number, text: string) => {
      const to = place(n);
      return (
        whole &&
        to !== undefined &&
        n !== at && (
          <button
            type="button"
            onClick={() => void change({ kind: 'move', link, item: song.item, to })}
          >
            {text}
          </button>
        )
      );
    };
    return (
      <>
        <IconButton
          icon={previewing === song.page ? 'stop' : 'headphones'}
          label={previewing === song.page ? 'Stop the preview' : `Preview ${song.title}`}
          onClick={() => void preview(song.page)}
        />
        <RowMenu label={`More for ${song.title}`}>
          {move(at - 1, 'Move up')}
          {move(at + 1, 'Move down')}
          {at > 1 && move(0, 'Move to the top')}
          <button
            type="button"
            onClick={() =>
              void change(
                { kind: 'remove', link, item: song.item },
                `Removed ${song.title}.`,
                () => void change({ kind: 'add', link, page: song.page, position: song.position }),
              )
            }
          >
            Remove from playlist
          </button>
        </RowMenu>
      </>
    );
  };
  const songNote = (page: string, note: string): ReactNode =>
    previewing !== page ? (
      note
    ) : (
      <PreviewNote left={music.preview === page ? music.previewLeft : null} at={at} />
    );
  const songRow = (
    s: Song & { playlist?: string },
    current: boolean,
    start: () => void,
    actions = songActions(s.page, s.title, s.cover),
  ) => (
    <Row
      key={'item' in s ? (s as OwnSong).item : s.page}
      item={'item' in s ? (s as OwnSong).item : undefined}
      title={s.title}
      note={songNote(
        s.page,
        dots(s.artist, s.playlist ?? (s.duration !== null && lengthText(s.duration))),
      )}
      cover={s.cover || coverOf(s.page)}
      current={current}
      playing={current && playing}
      held={previewing === s.page}
      label={pressLabel(current, s.title)}
      onOpen={press(current, start)}
    >
      {actions}
    </Row>
  );
  const isNow = (page: string) => music.state !== 'stopped' && sameMusic(music.page, page);

  // ---------- the user's own music ----------

  const playlistActions = (s: SavedMusic, current: boolean) => (
    <>
      <IconButton icon="shuffle" label={`Shuffle ${s.name}`} onClick={() => playList(s, true)} />
      <IconButton
        main
        icon={current && playing ? 'pause' : 'play'}
        label={pressLabel(current, s.name)}
        onClick={press(current, () => playList(s, false))}
      />
    </>
  );

  const savedRow = (s: SavedMusic) => {
    const what = kindOf(s.query);
    const current = s === now;
    const usual = s.query === music.defaultQuery;
    const start = () => void act(() => window.buddy.music.play({ query: s.query }), s.name);
    const kindName = { playlist: 'Playlist', song: 'Song', video: 'Video', search: 'Search' }[what];
    return (
      <Row
        key={s.query}
        title={s.name}
        note={dots(kindName, usual && 'plays for “bg music”')}
        cover={s.cover || coverOf(s.query) || (current ? music.cover || coverOf(music.page) : '')}
        current={current}
        playing={current && playing}
        label={what === 'playlist' ? `Open ${s.name}` : pressLabel(current, s.name)}
        onOpen={what === 'playlist' ? () => void open(s) : press(current, start)}
      >
        {what === 'playlist' && playlistActions(s, current)}
        {!usual && (
          <RowMenu label={`More for ${s.name}`}>
            <button type="button" onClick={() => void save({ defaultQuery: s.query })}>
              Play for “bg music”
            </button>
            <button type="button" onClick={() => remove(s)}>
              Remove
            </button>
          </RowMenu>
        )}
      </Row>
    );
  };

  const home = (
    <>
      <h3 className="ms-heading">Your music</h3>
      <ul className="ms-list">{music.saved.map(savedRow)}</ul>
      <YouTubePlaylists
        youtube={youtube}
        row={(list) => {
          const item: SavedMusic = { name: list.name, query: list.link, cover: list.cover };
          const current = music.playlist?.link === list.link && music.state !== 'stopped';
          return (
            <Row
              key={list.link}
              title={list.name}
              note={list.count === null ? 'Songs and videos' : countText(list.count)}
              cover={list.cover}
              current={current}
              playing={current && playing}
              label={`Open ${list.name}`}
              onOpen={() => void open(item)}
            >
              {playlistActions(item, current)}
            </Row>
          );
        }}
      />
    </>
  );

  // ---------- search ----------

  const searchText = words.trim();
  const shown = found?.kind === kind ? found : null;
  const results = (
    <>
      <fieldset className="ms-kinds">
        <legend className="visually-hidden">Search in</legend>
        {(Object.keys(KINDS) as Kind[])
          .filter((k) => k !== 'own' || youtube.account?.signedIn)
          .map((k) => (
            <label key={k}>
              <input
                type="radio"
                name="music-kind"
                checked={kind === k}
                onChange={() => {
                  setKind(k);
                  void search(searchText, k);
                }}
              />
              <span>{KINDS[k]}</span>
            </label>
          ))}
      </fieldset>
      <p className="ms-said" role="status">
        {searchProblem
          ? ''
          : searching && !shown
            ? 'Searching…'
            : shown && !shown.list.length
              ? kind === 'own'
                ? `No song in your playlists matches “${shown.words}”.`
                : `No ${KINDS[kind].toLowerCase()} found for “${shown.words}”.`
              : ''}
      </p>
      {searchProblem && (
        <p className="ms-said error" role="alert">
          {searchProblem}
        </p>
      )}
      <ul className="ms-list" aria-busy={searching}>
        {(shown?.kind === 'songs' || shown?.kind === 'own') &&
          shown.list.map((s) =>
            songRow(
              s,
              isNow(s.page),
              () => void act(() => window.buddy.music.play({ query: s.page }), s.title),
            ),
          )}
        {shown?.kind === 'playlists' &&
          shown.list.map((p) => {
            const item: SavedMusic = { name: p.name, query: p.link, cover: p.cover };
            return (
              <Row
                key={p.link}
                title={p.name}
                note={p.by || 'Playlist'}
                cover={p.cover}
                label={`Open ${p.name}`}
                onOpen={() => void open(item)}
              >
                <IconButton
                  icon={isKept(p.link) ? 'check' : 'plus'}
                  label={`Keep ${p.name}`}
                  pressed={isKept(p.link)}
                  onClick={() => toggleKept(item)}
                />
              </Row>
            );
          })}
        {shown?.kind === 'videos' &&
          shown.list.map((m, i) => (
            <Row
              key={m.url}
              title={m.title}
              note={songNote(
                m.url,
                dots(m.channel, m.live ? 'Live' : m.duration && lengthText(m.duration)),
              )}
              cover={coverOf(m.url)}
              current={isNow(m.url)}
              playing={isNow(m.url) && playing}
              held={previewing === m.url}
              label={pressLabel(isNow(m.url), m.title)}
              onOpen={press(
                isNow(m.url),
                () =>
                  void act(
                    () =>
                      window.buddy.music.play({ query: shown.words, page: m.url, index: i + 1 }),
                    m.title,
                  ),
              )}
            >
              {songActions(m.url, m.title, '')}
            </Row>
          ))}
      </ul>
      {shown?.kind === 'videos' && shown.list.length > 0 && kindOf(shown.words) === 'search' && (
        <p className="ms-whole">
          <button
            type="button"
            aria-pressed={isKept(shown.words)}
            onClick={() => toggleKept({ name: shown.words, query: shown.words })}
          >
            {isKept(shown.words) ? 'Search kept' : 'Keep this search'}
          </button>
          <span>Next goes through its results.</span>
        </p>
      )}
    </>
  );

  // ---------- an opened playlist ----------

  const playlistPage = ({ item, list, problem: failed }: Opened) => {
    const about: SavedMusic = list
      ? { name: list.name, query: list.link, cover: list.cover }
      : { ...item };
    // A link the user pasted and the one Jarvis gives back can differ.
    const saved = music.saved.find((s) => s.query === item.query || s.query === about.query);
    const name = saved?.name ?? about.name;
    const current = music.playlist?.link === about.query && music.state !== 'stopped';
    const text = filter.trim().toLowerCase();
    const songs = (list?.tracks ?? [])
      .map((song, number) => ({ song, number }))
      .filter(({ song }) => !text || `${song.title} ${song.artist}`.toLowerCase().includes(text));
    return (
      <>
        <div className="ms-about">
          <Cover src={about.cover || list?.tracks[0]?.cover || ''} />
          <div>
            <h3 title={name}>{name}</h3>
            <p role="status">
              {list
                ? list.tracks.length
                  ? `${countText(list.tracks.length)}, ${totalText(list.tracks)}`
                  : 'No songs that can be played'
                : failed
                  ? ''
                  : 'Loading the songs…'}
            </p>
            {list && list.tracks.length > 0 && (
              <div className="ms-about-actions">
                <button
                  type="button"
                  className="main"
                  onClick={press(current, () => playList(about, false))}
                >
                  <Icon name={current && playing ? 'pause' : 'play'} />
                  {current && playing ? 'Pause' : 'Play'}
                </button>
                <button type="button" onClick={() => playList(about, true)}>
                  <Icon name="shuffle" />
                  Shuffle
                </button>
                <IconButton
                  icon={saved ? 'check' : 'plus'}
                  label={`Keep ${name}`}
                  pressed={!!saved}
                  onClick={() => toggleKept(saved ?? about)}
                />
              </div>
            )}
          </div>
        </div>
        {failed && (
          <p className="ms-said error" role="alert">
            {failed}{' '}
            <button type="button" className="ls-link" onClick={() => void open(item)}>
              Try again
            </button>
          </p>
        )}
        {list && text && !songs.length && (
          <p className="ms-said" role="status">
            No song here matches “{filter.trim()}”.
          </p>
        )}
        <ul className="ms-list" aria-busy={changing}>
          {songs.map(({ song, number }) =>
            songRow(
              song,
              current && isNow(song.page),
              () =>
                void act(
                  () => window.buddy.music.playPlaylist({ link: about.query, start: number }),
                  song.title,
                ),
              list?.editable && 'item' in song ? ownActions(list, song, !text) : undefined,
            ),
          )}
        </ul>
      </>
    );
  };

  const trackItem: SavedMusic = {
    name: title,
    query: music.page || music.query,
    cover: music.cover || undefined,
  };

  return (
    <div className="ms-page">
      <div className="ms-top">
        {opened ? (
          <>
            <IconButton icon="back" label="Back" onClick={() => setOpened(null)} />
            <SearchBox
              key="playlist"
              value={filter}
              label="Search this playlist"
              onChange={setFilter}
            />
          </>
        ) : (
          <SearchBox
            key="all"
            value={words}
            label="Search songs and playlists"
            onChange={type}
            onEnter={() => void search(searchText, kind)}
          />
        )}
      </div>
      <div className="ms-scroll" key={opened ? opened.item.query : searchText ? 'found' : 'home'}>
        {opened ? playlistPage(opened) : searchText ? results : home}
      </div>
      {done && (
        <p className="ms-strip" role="status">
          <span>{done.text}</span>
          <button
            ref={undo}
            type="button"
            className="ls-link"
            onClick={() => {
              setDone(null);
              done.undo();
            }}
          >
            Undo
          </button>
        </p>
      )}
      {problem && (
        <p className="ms-strip error" role="alert">
          {problem}
        </p>
      )}
      <MusicPlayerBar
        music={music}
        at={at}
        title={title}
        looking={looking}
        kept={isKept(trackItem.query)}
        volume={volume}
        onVolume={onVolume}
        actions={{
          toggle: playing ? pause : resume,
          cancel: () =>
            void act(async () => {
              await window.buddy.music.stop();
              return window.buddy.music.status();
            }),
          next: () => void act(() => window.buddy.music.next(), 'the next one'),
          previous: () => void act(() => window.buddy.music.previous()),
          shuffle: () => void act(() => window.buddy.music.shuffle(!music.shuffle)),
          seek: (seconds) => act(() => window.buddy.music.seek(seconds)),
          keep: () => toggleKept(trackItem),
        }}
      />
    </div>
  );
}
