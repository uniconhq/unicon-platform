import type { Submission } from '@/api/schema';
import type { GradingResult, SubmissionState } from '@/api/types';
import { formatExact } from '@/lib/exact';
import { serverNow } from '@/lib/time';
import { UNFINISHED_MS } from '@/lib/unfinished';
import { BEING_CHECKED, MISSING } from '@/ui/number/words';

/** A delayed one is among them: Unicon tries it again by itself, and the page should see it move on. */
const UNFINISHED = new Set<SubmissionState>(['queued', 'grading', 'delayed']);

function unfinished(submission: Submission): boolean {
  return submission.grading !== null && UNFINISHED.has(submission.grading.status);
}

/** A browser's timer overflows past about 24.8 days and fires at once. */
const LONGEST_WAIT_MS = 60_000;

/**
 * How long until these are read again: at the first `reveal_at` still to come,
 * since a reveal changes what is shown without a grading moving, and every so
 * often while one is unfinished. Five seconds when a reveal is already due, so
 * a page open on it reads again without spinning if the reveal stays set.
 */
export function readAgainIn(
  submissions: Submission[] | Submission | undefined,
  now: Date = serverNow(),
): number | false {
  const waits = [submissions ?? []].flat().flatMap((found) => {
    const going = unfinished(found) ? [UNFINISHED_MS] : [];
    const at = found.grading?.reveal_at;
    if (typeof at !== 'string') return going;
    const wait = Date.parse(at) - now.getTime();
    return [...going, wait > 0 ? Math.min(wait, LONGEST_WAIT_MS) : 5_000];
  });
  return waits.length === 0 ? false : Math.min(...waits);
}

export function justFinished(
  before: Submission[] | undefined,
  after: Submission[] | undefined,
): Submission[] {
  if (before === undefined || after === undefined) return [];
  const waiting = new Set(before.filter(unfinished).map((found) => found.number));
  return after.filter((found) => waiting.has(found.number) && !unfinished(found));
}

export function newestFirst(submissions: Submission[]): Submission[] {
  return [...submissions].sort((a, b) => b.number - a.number);
}

/** Empty while no value is shown, which its status already says. */
export function resultLine(grading: GradingResult | null): string {
  if (grading === null) return '';
  if (grading.compiled === 0) return 'Did not compile';
  return grading.run_values
    .map((value) => {
      const shown = value.waiting
        ? BEING_CHECKED
        : value.number !== null
          ? formatExact(value.number)
          : (value.text ?? value.outcome?.word ?? MISSING);
      return `${value.name}: ${shown}`;
    })
    .join(' · ');
}
