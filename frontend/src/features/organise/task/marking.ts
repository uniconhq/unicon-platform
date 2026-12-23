import type { QueryView } from '@/api/query';

/**
 * The server answers the queue with a 404 for a task with no publication;
 * that means nothing to mark, not a missing page.
 */
export const UNPUBLISHED = 'Nothing to mark until the task is published.';

export function isUnpublished(view: QueryView<unknown>): boolean {
  return view.state === 'error' && view.error.status === 404;
}
