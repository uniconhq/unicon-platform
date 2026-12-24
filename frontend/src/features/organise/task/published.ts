import type { Publication } from '@/api/schema';
import type { FileChange } from '@/api/types';
import { formatDateTime } from '@/lib/time';

/** Who saved the change a publication is, by the task's history, when it says. */
export function savedBy(
  publication: Publication,
  history: readonly FileChange[] | undefined,
): string | null {
  return (
    history?.find((change) => change.version === publication.version)?.author ?? null
  );
}

/** What contestants are graded on, or that nothing is live yet. */
export function publishedLine(
  latest: Publication | null,
  author: string | null = null,
): string {
  if (latest === null)
    return 'Not published yet, so contestants cannot be graded on it.';
  const by = author === null ? '' : ` by ${author}`;
  const saved = `Contestants are graded on publication ${String(latest.number)}, saved ${formatDateTime(latest.at)}${by}.`;
  if (latest.check === 'checking') return `${saved} Its checks are still running.`;
  if (latest.check === 'unchecked')
    return `Publication ${String(latest.number)} was never checked. The next save checks it.`;
  if (latest.check === 'refused')
    return `Publication ${String(latest.number)} was refused. Contestants stay on the last one that passed.`;
  return saved;
}
