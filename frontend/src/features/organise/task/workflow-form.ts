import { useQuery } from '@tanstack/react-query';
import { $api } from '@/api/query';
import type { DeclaredInput, WorkflowForm } from '@/api/schema';
import { EDITED } from '@/live';
import { taskParams, type TaskPlace } from '../shared/place';

const TASK = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}';

/**
 * An input as the organiser's form names it: its title, or its id, and a
 * number's unit after it. A unit on another type, left by a version made
 * before a unit was for a number alone, is not shown.
 */
export function inputTitle(
  input: Pick<DeclaredInput, 'id' | 'title' | 'unit' | 'type'>,
): string {
  const title = input.title ?? input.id;
  return input.unit === null || input.type !== 'number'
    ? title
    : `${title} (${input.unit})`;
}

/**
 * The inputs the task's saved workflow declares, as the backend reads them,
 * with whether a newer version is out. Read afresh each time the page opens
 * and after each save, never while the organiser types. `built` reads it for the
 * build cards (`builtFrom`).
 */
export function useWorkflowForm(place: TaskPlace, built = false) {
  const options = $api.queryOptions(
    'get',
    `${TASK}/workflow-form`,
    { params: { path: taskParams(place) } },
    {
      retry: false,
      staleTime: 0,
    },
  );
  return useQuery(built ? builtFrom(options) : options);
}

/**
 * A read as the task's build cards make it: under a key of its own, which
 * the re-read when the live stream opens again passes over (`EDITED`), so
 * coming back to the tab never builds the cards again over what the
 * organiser has changed. The rest of the page reads the same route under its
 * plain key, kept up to date; a save reads both again, its key being the
 * start of this one.
 */
function builtFrom<T extends { queryKey: readonly unknown[] }>(options: T) {
  return { ...options, queryKey: [...options.queryKey, 'build'], meta: EDITED };
}

/**
 * What the workflow form says, or null when the backend could not say it. A
 * read that fails leaves what an earlier one said of the same workflow.
 */
export function formOf(
  form: { data?: WorkflowForm; isError: boolean },
  workflow: string,
): WorkflowForm | null {
  if (form.data === undefined) return null;
  return form.isError && (form.data.workflow ?? '') !== workflow ? null : form.data;
}

/** What the form says, when the task's saved workflow can be used. */
export function readableForm(form: WorkflowForm | null) {
  return form !== null && form.problem === null && form.workflow !== null ? form : null;
}
