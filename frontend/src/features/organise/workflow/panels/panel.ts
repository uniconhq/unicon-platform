import { createContext } from 'react';
import type { Values } from '../../shared/values';
import type { Catalogue } from '../catalogue';
import type { Pinned } from '../draft/pins';
import { refsOf, type Ref, type Workflow } from '../model';
import type { Selected } from '../selection';

/**
 * What the drawer holds for the box selected. Every change is handed up as
 * an edit of the draft's values.
 */
export type Change = (edit: (values: Values) => Values) => void;

/** What each panel is given, whichever box it is for. */
export type PanelProps = {
  workflow: Workflow;
  catalogue: Catalogue;
  pins: Pinned;
  change: Change;
  /** Opens the drawer on something else, such as what a rename made of this; null closes it. */
  select: (next: Selected | null) => void;
};

/** False for a version, whose fields are locked. */
export const Editing = createContext(true);

/** A rename to a name already taken, which would leave the draft unreadable. */
export const TAKEN = 'Another one already has that name. Choose another.';

/**
 * What the server refuses of a name even in a draft, or null. References are
 * written by name, so one with a dot or a space in it would break them.
 */
export function nameProblem(kind: 'step' | 'value', name: string): string | null {
  if (kind === 'step')
    return /^[a-z0-9][a-z0-9_-]{0,39}$/.test(name)
      ? null
      : 'Use at most 40 lower case letters, digits, hyphens (-) and underscores (_), starting with a letter or a digit.';
  return /^[a-z][a-z0-9_]{0,63}$/.test(name)
    ? null
    : 'Use at most 64 lower case letters, digits and underscores (_), starting with a letter.';
}

/** A line of text for the task's form: empty leaves it out of the file. */
export function formText(text: string): string | null {
  const trimmed = text.trim();
  return trimmed === '' ? null : trimmed;
}

/** The ports that read `source`, an input or a file, each as `step.port`. */
export function readersOf(workflow: Workflow, source: Ref): string[] {
  return workflow.steps.flatMap((step) =>
    Object.entries(step.with)
      .filter(([, value]) =>
        refsOf(value).some(
          (ref) => ref.kind === source.kind && ref.name === source.name,
        ),
      )
      .map(([port]) => `${step.id}.${port}`),
  );
}
