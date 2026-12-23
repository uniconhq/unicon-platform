import type { Outcome } from '@/api/schema';
import { formatExact } from '@/lib/exact';
import { StatusBadge } from '@/ui/StatusBadge';
import { BEING_CHECKED, MISSING } from './words';
import classes from './number.module.css';

/**
 * A value or leaderboard cell as every page shows it: a number rounded with
 * its exact digits on hover, an outcome as its badge, "–" when missing or hidden.
 */
export function ShownValue({
  number,
  text = null,
  outcome = null,
  waiting = false,
  hidden = false,
  decimals,
}: {
  number: string | null;
  text?: string | null;
  outcome?: Outcome | null;
  waiting?: boolean;
  hidden?: boolean;
  /** Decimals to round a number to. A leaderboard passes its column's. */
  decimals?: number;
}) {
  if (hidden) return <span>{MISSING}</span>;
  if (waiting) return <span>{BEING_CHECKED}</span>;
  if (number !== null) {
    const shown = formatExact(number, decimals);
    return <span title={shown === number ? undefined : number}>{shown}</span>;
  }
  if (outcome !== null) return <StatusBadge outcome={outcome} />;
  if (text !== null) {
    return (
      <span className={classes.line} title={text}>
        {text}
      </span>
    );
  }
  return <span>{MISSING}</span>;
}
