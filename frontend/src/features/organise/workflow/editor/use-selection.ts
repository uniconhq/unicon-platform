import { useMemo, useState } from 'react';
import type { Catalogue } from '../catalogue';
import type { Placed } from '../draft/pins';
import type { Workflow } from '../model';
import { formatUse } from '../queries';
import { heldIn, hold, keyOf, type Held, type Selected } from '../selection';
import { frameOf, framesFor, type Frame } from '../version/frames';

/**
 * The boxes opened, kept to the draft: the outermost is a step of it, so it
 * takes the step's new name after a rename, and is the inside of the version
 * the step runs now. None are left when that step is gone or runs no workflow.
 */
function framesIn(
  frames: Frame[],
  selected: Selected | null,
  workflow: Workflow,
  catalogue: Catalogue,
): Frame[] {
  const [first, ...inner] = frames;
  if (first === undefined) return frames;
  // Only Details selects a step while a box is open: the step the box is.
  const step =
    selected?.kind === 'step'
      ? workflow.steps[selected.index]
      : workflow.steps.find((found) => found.id === first.title);
  const now = frameOf(step, catalogue);
  if (now === null) return [];
  if (formatUse(now.use) !== formatUse(first.use)) return [now];
  return now.title === first.title
    ? frames
    : [{ ...first, title: now.title }, ...inner];
}

/**
 * What the author has selected in the draft, whose drawer is open, and the
 * boxes opened from it. Both follow the draft as it is edited.
 */
export function useSelection(workflow: Workflow, catalogue: Catalogue) {
  const [held, setHeld] = useState<Held | null>(null);
  const [picks, setPicks] = useState(0);
  const [opened, setOpened] = useState<Frame[]>([]);

  const selected = useMemo(() => held && heldIn(held, workflow), [held, workflow]);
  if (held !== null && selected !== null) {
    // Held from now on by the name and the place it has now.
    const now = hold(selected, workflow);
    if (now.name !== held.name || keyOf(selected) !== keyOf(held.selected))
      setHeld(now);
  }
  const frames = framesIn(opened, selected, workflow, catalogue);
  if (frames !== opened) setOpened(frames);

  /** `within` is the workflow `next` is a place in, when it is not yet the draft's. */
  const select = (next: Selected | null, within = workflow) => {
    setPicks((count) => count + 1);
    setHeld(next && hold(next, within));
  };
  return {
    selected,
    /** How many times something was selected, for the graph to bring it into view again. */
    picks,
    select,
    /** The boxes opened, outermost first; none while the draft itself is shown. */
    frames,
    openBox: (index: number) => {
      const frame = frameOf(workflow.steps[index], catalogue);
      if (frame === null) return;
      select(null);
      setOpened([frame]);
    },
    /** Goes to the boxes `next`; at the draft with `box` selected there. */
    go: (next: Frame[], box: Selected | null) => {
      select(box);
      setOpened(next);
    },
    backTo: (depth: number) => setOpened((current) => current.slice(0, depth)),
    /**
     * Opens what a problem is at: a step by its id in `sent`, the workflow the
     * problem was found in; for one inside a box, that box.
     */
    openProblem: ({ problem, opens }: Placed, sent: Workflow) => {
      const openHere = () => {
        if (opens === null) return;
        select(opens, sent);
        setOpened([]);
      };
      const path = problem.step ?? '';
      if (!path.includes('/')) {
        openHere();
        return;
      }
      void framesFor(path, workflow, catalogue).then((inside) => {
        if (inside.length === 0) {
          openHere();
          return;
        }
        select(null);
        setOpened(inside);
      });
    },
  };
}
