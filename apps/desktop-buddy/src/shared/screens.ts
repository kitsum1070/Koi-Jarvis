/**
 * The connected monitors by names people can tell apart, and the one the lyrics
 * go on when the user picked one.
 */
import type { LyricsLook } from './lyricsLook';
import type { Box } from './placement';

export interface ScreenInfo {
  id: number;
  /** The model Windows reports, or where the monitor sits next to the main one. */
  name: string;
  main: boolean;
}

/** What Electron says of a monitor, as far as it matters here. */
export interface DisplayLike {
  id: number;
  label: string;
  bounds: Box;
}

/** Which side of the main monitor another one is on, by the larger gap between their middles. */
function side(of: Box, main: Box): 'left' | 'right' | 'top' | 'bottom' {
  const dx = of.x + of.width / 2 - (main.x + main.width / 2);
  const dy = of.y + of.height / 2 - (main.y + main.height / 2);
  if (Math.abs(dx) >= Math.abs(dy)) return dx < 0 ? 'left' : 'right';
  return dy < 0 ? 'top' : 'bottom';
}

const capital = (s: string) => s[0]!.toUpperCase() + s.slice(1);

/** Every monitor with a name of its own. Laptop screens often report no model at all. */
export function nameScreens(displays: readonly DisplayLike[], mainId: number): ScreenInfo[] {
  const main = displays.find((d) => d.id === mainId);
  const labels = displays.map((d) => d.label.trim());
  const used = new Set<string>();
  return displays.map((d, i) => {
    const label = labels[i]!;
    const isMain = d.id === mainId;
    const where = isMain || !main ? 'main' : side(d.bounds, main.bounds);
    const twin = labels.filter((l) => l === label).length > 1;
    const plain = label ? (twin ? `${label}, ${where}` : label) : `${capital(where)} screen`;
    let name = plain;
    for (let n = 2; used.has(name); n++) name = `${plain} ${n}`;
    used.add(name);
    return { id: d.id, name, main: isMain };
  });
}

/**
 * The connected monitor the lyrics were put on, or null for Koi's: because that is
 * the choice, or because the chosen one is unplugged. Windows can give a monitor a
 * new id when it is plugged in again, so its name counts too.
 */
export function chosenScreen(
  look: Pick<LyricsLook, 'screen' | 'monitor'>,
  screens: readonly ScreenInfo[],
): ScreenInfo | null {
  if (look.screen === 'main') return screens.find((s) => s.main) ?? null;
  const { monitor } = look;
  if (look.screen !== 'monitor' || !monitor) return null;
  return (
    screens.find((s) => s.id === monitor.id) ?? screens.find((s) => s.name === monitor.name) ?? null
  );
}
