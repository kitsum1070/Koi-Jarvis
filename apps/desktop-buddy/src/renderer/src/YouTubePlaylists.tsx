import type { ReactNode } from 'react';
import type { OwnPlaylist } from '@shared/music';
import type { YouTube } from './useYouTube';

/** The signed-in user's playlists on YouTube, or the way to sign in. */
export function YouTubePlaylists({
  youtube,
  row,
}: {
  youtube: YouTube;
  row: (list: OwnPlaylist) => ReactNode;
}) {
  const { account, lists, problem } = youtube;
  if (!account) return null;
  const { configured, signedIn, waiting } = account;
  return (
    <section className="ms-youtube" aria-label="Your YouTube playlists">
      <h3 className="ms-heading">Your YouTube playlists</h3>
      {problem && (
        <p className="ms-said error" role="alert">
          {problem}
        </p>
      )}
      {!configured ? (
        <p className="ms-said">Connect a Google source on Jarvis’s Data Sources page first.</p>
      ) : !signedIn ? (
        <>
          <p className="ms-said" role="status">
            {waiting
              ? 'Finish signing in on the page that opened in your browser.'
              : 'Play and change your own playlists here, private ones too.'}
          </p>
          <div className="ms-choices">
            <button
              type="button"
              className={waiting ? undefined : 'main'}
              onClick={() => void youtube.signIn()}
            >
              {waiting ? 'Open the page again' : 'Sign in with Google'}
            </button>
          </div>
        </>
      ) : (
        <>
          {!lists && !problem && (
            <p className="ms-said" role="status">
              Loading your playlists…
            </p>
          )}
          {lists?.length === 0 && (
            <p className="ms-said">No playlists yet. Playlists you make on YouTube show here.</p>
          )}
          <ul className="ms-list">{lists?.map(row)}</ul>
          {problem && (
            <div className="ms-choices">
              {problem.includes('YouTube Data API') && (
                <button
                  type="button"
                  className="main"
                  onClick={() => void window.buddy.music.account.switchOn()}
                >
                  Open Google’s page
                </button>
              )}
              <button type="button" onClick={() => void youtube.load()}>
                Try again
              </button>
            </div>
          )}
          <p className="ms-signed">
            <span>{account.name ? `Signed in as ${account.name}` : 'Signed in'}</span>
            <button type="button" className="ls-link" onClick={() => void youtube.signOut()}>
              Sign out
            </button>
          </p>
        </>
      )}
    </section>
  );
}
