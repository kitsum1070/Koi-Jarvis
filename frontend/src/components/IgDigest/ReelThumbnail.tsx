import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Film } from 'lucide-react';
import { fetchThumbnailUrl } from '../../lib/igdigest-api';

interface Props {
  path: string | null;
  className?: string;
  /** Shown in place of the film icon when the reel has no picture, or it cannot be loaded. */
  fallback?: ReactNode;
}

/** Thumbnail loaded through the authenticated API once it is near the screen, with a neutral placeholder. */
export function ReelThumbnail({ path, className = '', fallback }: Props) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);

  // A library can hold hundreds of pictures; ask only for the ones in reach.
  useEffect(() => {
    const el = box.current;
    if (!el || near) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) setNear(true);
      },
      { rootMargin: '400px' },
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [near]);

  useEffect(() => {
    if (!path || !near) return;
    let url: string | null = null;
    let cancelled = false;
    fetchThumbnailUrl(path)
      .then((u) => {
        if (cancelled) URL.revokeObjectURL(u);
        else {
          url = u;
          setSrc(u);
        }
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
      setSrc(null);
      setFailed(false);
    };
  }, [path, near]);

  return (
    <div
      ref={box}
      className={`shrink-0 overflow-hidden rounded-md flex items-center justify-center ${className}`}
      style={{ background: 'var(--color-bg-tertiary)' }}
    >
      {src ? (
        <img src={src} alt="" className="w-full h-full object-cover" />
      ) : fallback && (!path || failed) ? (
        fallback
      ) : (
        <Film size={16} aria-hidden="true" style={{ color: 'var(--color-text-tertiary)' }} />
      )}
    </div>
  );
}
