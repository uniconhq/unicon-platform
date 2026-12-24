import { useEffect, useEffectEvent, useRef } from 'react';
import { BY_DEVICE, useServerClock } from '@/api/use-server-time';
import { BodyText } from '@/ui/BodyText';
import { Group } from '@/ui/layout';
import classes from './Countdown.module.css';

/** A phase changes for everyone in a contest at once, so each page waits up to this long. */
const SPREAD_MS = 3_000;

export type CountdownLine = { key: string; text: string };

/**
 * A countdown by the server's clock, never the browser's. Until the server's
 * time is in (`counting` false) `lines` should say only when each moment
 * falls. A server that did not answer leaves the browser's clock to count by,
 * and it says so. `onBoundary` is called just after `phaseAt` changes, which is
 * when the page changes on the server too.
 */
export function Countdown({
  label,
  phaseAt,
  lines,
  onBoundary,
  row = false,
}: {
  label: string;
  phaseAt: (at: number) => string;
  lines: (at: number, counting: boolean) => CountdownLine[];
  onBoundary?: () => void;
  row?: boolean;
}) {
  const { at, measured, byDevice } = useServerClock();
  const phase = phaseAt(at);

  const crossed = useEffectEvent(() => onBoundary?.());
  const last = useRef<string | null>(null);
  useEffect(() => {
    if (!measured) return undefined;
    const before = last.current;
    last.current = phase;
    if (before === null || before === phase) return undefined;
    const wait = setTimeout(crossed, Math.random() * SPREAD_MS);
    return () => clearTimeout(wait);
  }, [measured, phase]);

  const shown = lines(at, measured);
  if (shown.length === 0) return null;
  const spans = shown.map(({ key, text }) => (
    <span key={key} className={row ? classes.line : classes.large}>
      {text}
    </span>
  ));
  const device = byDevice && <BodyText tone="secondary">{BY_DEVICE}</BodyText>;
  if (row)
    return (
      <Group role="timer" aria-label={label} gap="4px 24px" align="baseline">
        {spans}
        {device}
      </Group>
    );
  return (
    <div role="timer" aria-label={label}>
      {spans}
      {device}
    </div>
  );
}
