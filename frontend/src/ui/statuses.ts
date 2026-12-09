import type { Colour, GradingStatus, RunState, SubmissionState } from '@/api/types';
import { NOT_GIVEN } from './number/words';

/**
 * Apart from the badge, so the words can be said where no badge is drawn.
 * Finished, waiting and held-up gradings take different pairs, so they never read alike.
 */

export type Status = RunState | GradingStatus | SubmissionState;

type Look = { label: string; colors: Colour };

const LOOK: Record<Status, Look> = {
  // A run skipped as a part it reads was not given (6.1).
  skipped: { label: NOT_GIVEN.toUpperCase(), colors: 'grey' },
  system_error: { label: 'SYSTEM ERROR', colors: 'purple' },
  queued: { label: 'QUEUED', colors: 'grey' },
  dispatched: { label: 'STARTING', colors: 'grey' },
  running: { label: 'RUNNING', colors: 'yellow' },
  done: { label: 'GRADED', colors: 'blue' },
  grading: { label: 'GRADING', colors: 'yellow' },
  graded: { label: 'GRADED', colors: 'blue' },
  submitted: { label: 'SUBMITTED', colors: 'grey' },
  delayed: { label: 'GRADING DELAYED', colors: 'amber' },
  cancelled: { label: 'CANCELLED', colors: 'amber' },
  over_limit: { label: 'OVER THE LIMIT', colors: 'amber' },
};

export function lookOf(status: Status): Look {
  return LOOK[status];
}
