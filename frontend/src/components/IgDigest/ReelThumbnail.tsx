import { useEffect, useState } from 'react';
import { Film } from 'lucide-react';
import { fetchThumbnailUrl } from '../../lib/igdigest-api';

interface Props {
  path: string | null;
  className?: string;
}

/** Thumbnail loaded through the authenticated API, with a neutral placeholder. */
export function ReelThumbnail({ path, className = '' }: Props) {
  const [src, setSrc] = useState<string | null>(null);

  useEffect(() => {
    if (!path) return;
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
      .catch(() => {});
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [path]);

  return (
    <div
      className={`shrink-0 overflow-hidden rounded-md flex items-center justify-center ${className}`}
      style={{ background: 'var(--color-bg-tertiary)' }}
    >
      {src ? (
        <img src={src} alt="" className="w-full h-full object-cover" />
      ) : (
        <Film size={16} aria-hidden="true" style={{ color: 'var(--color-text-tertiary)' }} />
      )}
    </div>
  );
}
