import { useEffect, useState, type RefObject } from 'react';

export function useMoreSideways(frame: RefObject<HTMLDivElement | null>) {
  const [more, setMore] = useState({ left: false, right: false });
  useEffect(() => {
    const element = frame.current;
    if (element === null) return undefined;
    const measure = () => {
      const left = element.scrollLeft > 1;
      const right = element.scrollLeft + element.clientWidth < element.scrollWidth - 1;
      setMore((before) =>
        before.left === left && before.right === right ? before : { left, right },
      );
    };
    element.addEventListener('scroll', measure, { passive: true });
    // It tells of each size it watches as it starts, and the graph's size
    // moves with the graph, which the frame's first child holds.
    const observer =
      typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    observer?.observe(element);
    if (element.firstElementChild !== null)
      observer?.observe(element.firstElementChild);
    return () => {
      element.removeEventListener('scroll', measure);
      observer?.disconnect();
    };
  }, [frame]);
  return more;
}
