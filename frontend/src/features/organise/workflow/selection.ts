import { refsOf, type Workflow } from './model';

export type Selected =
  | { kind: 'step'; index: number }
  | { kind: 'link'; index: number }
  | { kind: 'input'; id: string }
  | { kind: 'file'; path: string }
  | { kind: 'outputs' }
  // Every file of the workflow, opened from the bar: no box stands for it.
  | { kind: 'files' };

/** An input or a file a step reads may not be drawn, so its key is read, not its box. */
export function selectionOf(key: string | null | undefined): Selected | null {
  if (key === null || key === undefined) return null;
  if (key === 'outputs') return { kind: 'outputs' };
  if (key === 'files') return { kind: 'files' };
  const at = key.indexOf(':');
  const kind = key.slice(0, at);
  const rest = key.slice(at + 1);
  if (at < 0 || rest === '') return null;
  if ((kind === 'step' || kind === 'link') && /^\d+$/.test(rest))
    return { kind, index: Number(rest) };
  if (kind === 'input') return { kind: 'input', id: rest };
  if (kind === 'file') return { kind: 'file', path: rest };
  return null;
}

/** `selectionOf` the other way round: the key of what is selected in the graph. */
export function keyOf(selected: Selected | null): string | null {
  switch (selected?.kind) {
    case undefined:
    case 'files':
      return null;
    case 'outputs':
      return 'outputs';
    case 'step':
    case 'link':
      return `${selected.kind}:${String(selected.index)}`;
    case 'input':
      return `input:${selected.id}`;
    case 'file':
      return `file:${selected.path}`;
  }
}

/**
 * What stays selected as the workflow changes: a step by its id and a link by
 * the steps it joins, so an edit, an undo or a merge that moves it in its
 * list leaves it selected; by its place where that name is gone, so a rename
 * leaves it selected too.
 */
export type Held = { selected: Selected; name: string | null };

function nameOf(selected: Selected, { steps, links }: Workflow): string | null {
  if (selected.kind === 'step') return steps[selected.index]?.id ?? null;
  if (selected.kind !== 'link') return null;
  const link = links[selected.index];
  return link ? [link.from, link.to].sort().join(' ') : null;
}

export function hold(selected: Selected, workflow: Workflow): Held {
  return { selected, name: nameOf(selected, workflow) };
}

/** `held` in the workflow as it is now, or null when it is not in it any more. */
export function heldIn({ selected, name }: Held, workflow: Workflow): Selected | null {
  switch (selected.kind) {
    case 'step':
    case 'link': {
      const { kind } = selected;
      const list = kind === 'step' ? workflow.steps : workflow.links;
      const places = [...list.keys()];
      const index =
        places.find(
          (at) => name !== null && nameOf({ kind, index: at }, workflow) === name,
        ) ?? selected.index;
      return index < list.length ? { kind, index } : null;
    }
    case 'input':
      return workflow.inputs.some((input) => input.id === selected.id)
        ? selected
        : null;
    case 'file':
      // A file no step reads has no box.
      return workflow.steps
        .flatMap((step) => Object.values(step.with).flatMap(refsOf))
        .some((ref) => ref.kind === 'workflow' && ref.name === selected.path)
        ? selected
        : null;
    case 'outputs':
    case 'files':
      return selected;
  }
}

export function drawerTitle(
  selected: Selected | null,
  workflow: Workflow,
): string | null {
  switch (selected?.kind) {
    case undefined:
      return null;
    case 'step':
      return `Step ${workflow.steps[selected.index]?.id || '(no name)'}`;
    case 'link':
      return 'Link';
    case 'input':
      return 'Inputs';
    case 'file':
      return 'Workflow file';
    case 'files':
      return 'Files';
    case 'outputs':
      return 'Outputs';
  }
}
