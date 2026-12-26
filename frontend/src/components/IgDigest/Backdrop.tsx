import { useEffect, useRef, useState } from 'react';
import { fetchThumbnailUrl } from '../../lib/igdigest-api';
import { backdropSaturation, firstColourful, pictureColours, type PictureColours } from '../../lib/igdigest-view';

interface Picture {
  url: string;
  colours: PictureColours;
}

/** Measured on a tiny copy of the band across the middle, which is the part the page shows. */
async function measure(url: string): Promise<PictureColours> {
  const img = new Image();
  img.src = url;
  await img.decode();
  const canvas = document.createElement('canvas');
  canvas.width = 16;
  canvas.height = 12;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  if (!ctx) return pictureColours([]);
  ctx.imageSmoothingQuality = 'high';
  const band = Math.min(img.naturalHeight, img.naturalWidth * 0.75);
  ctx.drawImage(img, 0, (img.naturalHeight - band) / 2, img.naturalWidth, band, 0, 0, 16, 12);
  return pictureColours(ctx.getImageData(0, 0, 16, 12).data);
}

/**
 * The blurred colours behind the page, from the first of these pictures with several colours.
 * The last background stays until the next one is ready, so the page never flashes black.
 */
export function Backdrop({ paths }: { paths: string[] }) {
  const [shown, setShown] = useState<Picture | null>(null);
  const held = useRef<string | null>(null);
  const key = paths.join('\n');

  useEffect(() => {
    if (!key) return;
    let cancelled = false;
    const load = async (path: string): Promise<Picture | null> => {
      try {
        const url = await fetchThumbnailUrl(path);
        return { url, colours: await measure(url).catch(() => pictureColours([])) };
      } catch {
        return null;
      }
    };
    void Promise.all(key.split('\n').map(load)).then((loaded) => {
      const pictures = loaded.filter((p) => p !== null);
      const best = cancelled ? undefined : pictures[firstColourful(pictures.map((p) => p.colours))];
      for (const p of pictures) if (p !== best) URL.revokeObjectURL(p.url);
      if (!best) return;
      if (held.current) URL.revokeObjectURL(held.current);
      held.current = best.url;
      setShown(best);
    });
    return () => {
      cancelled = true;
    };
  }, [key]);

  useEffect(
    () => () => {
      if (held.current) URL.revokeObjectURL(held.current);
    },
    [],
  );

  if (!shown) return null;
  return (
    <div className="glow" aria-hidden="true">
      <img src={shown.url} alt="" style={{ ['--sat' as string]: backdropSaturation(shown.colours) }} />
    </div>
  );
}
