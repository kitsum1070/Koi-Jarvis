import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { coverOf, lengthText, type MusicStatus } from '@shared/music';
import { Cover, Icon, IconButton, useSeconds } from './MusicParts';

/** A slider rests this long before Jarvis hears about it. */
const REST_MS = 250;

function Bar({
  label,
  value,
  max,
  text,
  onChange,
}: {
  label: string;
  value: number;
  max: number;
  text: string;
  onChange: (value: number) => void;
}) {
  return (
    <input
      type="range"
      className="ms-bar"
      min={0}
      max={max}
      step={1}
      value={value}
      style={{ '--at': `${max ? (value / max) * 100 : 0}%` } as CSSProperties}
      aria-label={label}
      aria-valuetext={text}
      title={`${label}: ${text}`}
      onChange={(e) => onChange(Number(e.target.value))}
    />
  );
}

export interface PlayerActions {
  toggle: () => void;
  cancel: () => void;
  next: () => void;
  previous: () => void;
  shuffle: () => void;
  seek: (seconds: number) => Promise<void>;
  keep: () => void;
}

export function MusicPlayerBar({
  music,
  at,
  title,
  looking,
  kept,
  actions,
  volume,
  onVolume,
}: {
  music: MusicStatus;
  /** When Jarvis said so, by `performance.now()`. */
  at: number;
  title: string;
  /** The name of what is being looked up, or empty. */
  looking: string;
  /** The track is on the user's list. */
  kept: boolean;
  actions: PlayerActions;
  volume: number;
  onVolume: (volume: number) => void;
}) {
  const playing = music.state === 'playing';
  const since = useSeconds(playing, at);
  /** Where the user is moving the slider to. */
  const [place, setPlace] = useState<number | null>(null);
  const rest = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(rest.current), []);

  const length = music.live ? 0 : Math.floor(music.duration ?? 0);
  const position = Math.min(place ?? music.position + since, length || Infinity);
  const seek = (seconds: number) => {
    setPlace(seconds);
    window.clearTimeout(rest.current);
    rest.current = window.setTimeout(
      () => void actions.seek(seconds).finally(() => setPlace(null)),
      REST_MS,
    );
  };

  const note = looking
    ? looking === title
      ? 'Finding it…'
      : `Finding ${looking}…`
    : !music.title
      ? 'Nothing played yet'
      : music.state === 'stopped'
        ? 'Last played'
        : music.artist || music.playlist?.name || (music.live ? 'Live' : '');

  return (
    <div className="ms-player" role="group" aria-label="Player">
      <div className="ms-now">
        <Cover src={music.title ? music.cover || coverOf(music.page) : ''} />
        <span className="ms-names">
          <b title={title}>{title}</b>
          <small role="status">{note}</small>
        </span>
        {music.playlist ? (
          <>
            <IconButton
              icon="shuffle"
              label="Shuffle"
              pressed={music.shuffle}
              onClick={actions.shuffle}
            />
            <IconButton icon="previous" label="Previous" onClick={actions.previous} />
          </>
        ) : (
          music.title && (
            <IconButton
              icon={kept ? 'check' : 'plus'}
              label={`Keep ${title}`}
              pressed={kept}
              onClick={actions.keep}
            />
          )
        )}
        {looking && !playing ? (
          <IconButton main icon="close" label="Cancel" onClick={actions.cancel} />
        ) : (
          <IconButton
            main
            icon={playing ? 'pause' : 'play'}
            label={playing ? 'Pause' : 'Play'}
            onClick={actions.toggle}
          />
        )}
        {music.title && music.canSkip && (
          <IconButton icon="next" label="Next" onClick={actions.next} />
        )}
      </div>
      <div className="ms-time">
        {length > 0 ? (
          <>
            <span>{lengthText(position)}</span>
            <Bar
              label="Place in the song"
              value={Math.floor(position)}
              max={length}
              text={`${lengthText(position)} of ${lengthText(length)}`}
              onChange={seek}
            />
            <span>{lengthText(length)}</span>
          </>
        ) : (
          <span className="ms-endless">{music.live && playing ? 'Live' : ''}</span>
        )}
        <span className="ms-volume">
          <Icon name="volume" />
          <Bar label="Volume" value={volume} max={100} text={String(volume)} onChange={onVolume} />
        </span>
      </div>
    </div>
  );
}
