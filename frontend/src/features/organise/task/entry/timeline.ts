import type { TaskStanding } from '@/api/schema';
import { formatDateTime } from '@/lib/time';
import type { ContestValues } from '../../shared/contest-values';

function same(at: string, local: string | undefined): boolean {
  return local !== undefined && local !== '' && Date.parse(at) === Date.parse(local);
}

/** A time equal to the contest's own, in the organiser's zone, reads as opening or closing with it. */
export function timelineSentence(
  { timeline }: TaskStanding,
  contest: { start: string; end: string } | null,
  marks: string | null,
): string {
  const withStart = same(timeline.release_at, contest?.start);
  const withEnd = same(timeline.closes, contest?.end);
  const due = timeline.due === null ? null : `due ${formatDateTime(timeline.due)}`;
  const parts =
    withStart && withEnd
      ? ['open for the whole contest', due]
      : [
          withStart
            ? 'opens with the contest'
            : `opens ${formatDateTime(timeline.release_at)}`,
          due,
          withEnd
            ? 'closes with the contest'
            : `closes ${formatDateTime(timeline.closes)}`,
        ];
  const marked =
    marks === null
      ? null
      : `a contestant may mark up to ${marks} ${marks === '1' ? 'submission' : 'submissions'}`;
  return [...parts, marked].filter((part) => part !== null).join('; ');
}

/**
 * "open for the whole contest", with how many submissions the server says a
 * contestant may mark, when it says any.
 */
export function entrySentence(
  standing: TaskStanding,
  values: ContestValues | null,
): string {
  return timelineSentence(
    standing,
    values,
    standing.marks === null ? null : String(standing.marks),
  );
}

export function markedLeaderboardCovers(values: ContestValues, task: string): boolean {
  return values.marked.includes(task);
}
