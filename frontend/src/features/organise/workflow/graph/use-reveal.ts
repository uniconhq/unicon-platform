import { useEffect, useMemo, useRef, type RefObject } from 'react';
import { BOX } from '../../flow/box';
import { PAD, type Box, type Layout } from './layout';

/** How many frames React Flow is waited for, to draw a box it has just been given. */
const FRAMES = 30;

/** Slides the frame until `box` is clear of its edges and of the drawer over its right. */
function slideTo(frame: HTMLElement, box: Box, cover: number) {
  const width = document.documentElement.clientWidth || window.innerWidth;
  const hidden = Math.max(0, frame.getBoundingClientRect().right - (width - cover));
  const seen = frame.clientWidth - hidden;
  const left = PAD + box.x;
  const right = left + box.width;
  const from = frame.scrollLeft;
  let to = from;
  if (right > from + seen) to = right + 16 - seen;
  if (left < to) to = left - 16;
  if (to !== from) frame.scrollTo({ left: Math.max(0, to) });
}

/** Scrolls the page to `node`, unless its head is in view: opening a box may run it past the window's foot. */
function scrollTo(node: HTMLElement) {
  const bar = document.querySelector('[data-workflow-bar]');
  const top = bar === null ? 0 : Math.max(0, bar.getBoundingClientRect().bottom);
  const at = node.getBoundingClientRect();
  if (at.top >= top && at.top + BOX.head <= window.innerHeight) return;
  // Clear of the bar, which stays over the page's top as it scrolls.
  node.style.scrollMarginTop = `${String(top + 8)}px`;
  node.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

/**
 * Brings the box selected into view, only as far as it is not in view
 * already, once each time one is picked, which `picks` counts: an edit made
 * while a box is selected never moves the graph back to it.
 */
export function useReveal(
  frame: RefObject<HTMLDivElement | null>,
  layout: Layout,
  selected: string | null,
  picks: number,
  cover: number,
) {
  const pick = useMemo(() => ({ key: selected, picks }), [selected, picks]);
  const done = useRef<typeof pick | null>(null);
  useEffect(() => {
    const scroller = frame.current;
    if (scroller === null || done.current === pick) return;
    const box = layout.boxes.find((found) => found.key === pick.key);
    // A box not laid out yet is revealed once it is.
    if (box === undefined) return;
    done.current = pick;
    slideTo(scroller, box, cover);
    // React Flow draws a new box a frame or two later, and the frame grows to
    // hold it then, so up or down the page waits for that.
    const selector = `.react-flow__node[data-id="${CSS.escape(box.key)}"]`;
    let waiting: number | null = null;
    const down = (frames: number) => {
      waiting = null;
      const node = scroller.querySelector<HTMLElement>(selector);
      const drawn =
        node !== null &&
        scroller.getBoundingClientRect().bottom >= node.getBoundingClientRect().bottom;
      if (!drawn && frames > 0) waiting = requestAnimationFrame(() => down(frames - 1));
      else if (node !== null) scrollTo(node);
    };
    down(FRAMES);
    return () => {
      if (waiting === null) return;
      cancelAnimationFrame(waiting);
      // Stopped before the page was scrolled, the next run does it.
      done.current = null;
    };
  }, [frame, layout, pick, cover]);
}
