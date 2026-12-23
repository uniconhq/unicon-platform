import { queryView } from '@/api/query';
import type { DeclaredInput, WorkflowForm } from '@/api/schema';
import { parseUse, useWorkflowVersion } from '../workflow/queries';
import { readableForm } from './workflow-form';

/** The workflow the task's cards name, as far as it has read. */
export type ChosenWorkflow = {
  /** Its version's request, which its outputs are read from. */
  request: unknown;
  /** Until it reads, no formula is checked, so no output is called unknown. */
  read: 'loading' | 'failed' | 'ready';
  /** The inputs it asks for, null until they are known. */
  declared: DeclaredInput[] | null;
  /** Why they are not, in words. */
  problem: string;
};

/**
 * The workflow `chosen` on the cards. The saved one's inputs are as the
 * backend reads them, in `form`, which says when it cannot be used; another
 * one's are read from its version.
 */
export function useChosenWorkflow(
  chosen: string,
  form: WorkflowForm | null,
): ChosenWorkflow {
  const use = parseUse(chosen);
  const version = queryView(useWorkflowVersion(use));
  const saved = chosen === (form?.workflow ?? '');
  const read = use === null || version.state === 'error' ? 'failed' : version.state;
  const problem = saved
    ? (form?.problem ?? 'The workflow cannot be read.')
    : read === 'loading'
      ? 'Loading the chosen workflow.'
      : 'The workflow chosen cannot be read.';
  const { request, inputs = null } = version.state === 'ready' ? version.data : {};
  return {
    request,
    read,
    declared: saved ? (readableForm(form)?.inputs ?? null) : inputs,
    problem,
  };
}
