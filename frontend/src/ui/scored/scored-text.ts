import type { RunShown } from '@/api/schema';
import type { GradingResult } from '@/api/types';
import { lastPart } from '@/lib/last-part';
import { counted } from '@/lib/counted';

/** The runs under each entry's `of`, in the order they first come. */
export function groupsOf<Run extends { group: string }>(
  runs: Run[],
): { name: string; runs: Run[] }[] {
  const groups = new Map<string, Run[]>();
  for (const run of runs)
    groups.set(run.group, [...(groups.get(run.group) ?? []), run]);
  return [...groups].map(([name, of]) => ({ name, runs: of }));
}

export function runTitle(run: { place: number }): string {
  return `Run ${String(run.place)}`;
}

/**
 * What sets a run apart from the others: the inputs shown, joined with
 * " · ", a number as "seed 2" and a file or folder by its name.
 */
export function keyLine(key: RunShown['key']): string {
  return Object.entries(key)
    .map(([name, value]) => keyText(name, value))
    .filter((shown) => shown !== '')
    .join(' · ');
}

export function reportLabel(title: string, unit: string | null): string {
  return unit !== null && unit !== '' ? `${title} (${unit})` : title;
}

/**
 * An input shown as a file or a folder, `{file: <path>}` or `{folder: <path>}`,
 * by its path; null for one shown as a number or text.
 */
export function shownPath(value: unknown): { path: string; folder: boolean } | null {
  if (value === null || typeof value !== 'object') return null;
  if ('file' in value && typeof value.file === 'string')
    return { path: value.file, folder: false };
  if ('folder' in value && typeof value.folder === 'string')
    return { path: value.folder, folder: true };
  return null;
}

/** The last part of a path, a folder's with its slash. */
export function pathName(found: { path: string; folder: boolean }): string {
  const name = lastPart(found.path.replace(/\/+$/, ''));
  return found.folder ? `${name}/` : name;
}

function keyText(name: string, value: unknown): string {
  const path = shownPath(value);
  if (path !== null) return pathName(path);
  if (typeof value === 'string') {
    const slash = Math.max(value.lastIndexOf('/'), value.lastIndexOf('\\'));
    return slash === -1 ? value : value.slice(slash + 1);
  }
  if (typeof value === 'number' || typeof value === 'boolean') {
    return `${name} ${String(value)}`;
  }
  if (value !== null && typeof value === 'object' && 'part' in value) {
    const part = value.part;
    return typeof part === 'number' ? `Part ${String(part)}` : name;
  }
  return name;
}

/**
 * Why a submission past the task's limit was not graded, said to the
 * contestant ("you") or of them ("the contestant"): it was graded again after a
 * delay, when they already had as many submissions with a result as the
 * task takes.
 */
export function overLimitSentence(who: string, limit: number | null): string {
  const most = limit === null ? 'submissions' : counted(limit, 'submission');
  return `Not graded: ${who} had reached the limit of ${most} for this task.`;
}

/**
 * What a contestant reads under a delayed grading's badge: the grading
 * failed on Unicon's side, which says nothing of their submission, so no
 * more than the wait already says of a hidden step.
 */
export const DELAYED_SENTENCE =
  "A problem on Unicon's side. Nothing is lost, and it does not use up a submission.";

/**
 * Why the organisers cancelled the grading, in their words: the sentence a
 * cancelled grading carries, or null on any other status or with none given.
 */
export function cancelReason(grading: GradingResult): string | null {
  if (grading.status !== 'cancelled') return null;
  return grading.reason === null || grading.reason === '' ? null : grading.reason;
}
