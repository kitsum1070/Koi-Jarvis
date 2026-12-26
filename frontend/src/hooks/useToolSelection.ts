import { useEffect, useState } from 'react';
import { fetchToolSelection, type ToolSelection } from '../lib/tool-choices';

let asked: Promise<ToolSelection | null> | null = null;
let known: ToolSelection | null | undefined;

/** The tools Jarvis started with. Undefined while asking, null when it does not say. */
export function useToolSelection(): ToolSelection | null | undefined {
  const [selection, setSelection] = useState(known);
  useEffect(() => {
    if (known) return;
    let shown = true;
    asked ??= fetchToolSelection().catch(() => null).then((answer) => {
      known = answer;
      // A server that was not ready is asked again by the next one to need this.
      asked = null;
      return answer;
    });
    void asked.then((answer) => { if (shown) setSelection(answer); });
    return () => { shown = false; };
  }, []);
  return selection;
}
