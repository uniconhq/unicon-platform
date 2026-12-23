import { outputSources, outputType, stepInputs, type Catalogue } from '../catalogue';
import { readWorkflow, type Ref, type Workflow } from '../model';
import type { Values } from '../../shared/values';
import { entryFields, freeName, setEntry, sharedNames, unwire, wire } from './edit';
import { dragRefusal, portFor } from './rules';

/** What a wire can be dropped on, and what that does to the draft. */

/** An output's `entry` is null for one not made yet. */
export type PortTarget =
  | { kind: 'port'; step: number; port: string }
  | { kind: 'outputs'; entry: string | null };

/** A `step` is a drop on a box, which picks one of its ports. */
export type Target = PortTarget | { kind: 'step'; step: number };

export type Landing =
  { to: PortTarget } | { refused: string; /** The port picked. */ port: string | null };

/**
 * Where a wire from `source` dropped on `target` goes, or why it can't. A
 * refusal of a drop on a box names the port picked, which a closed box does
 * not show. The check says the rest after the drop.
 */
export function landing(
  workflow: Workflow,
  catalogue: Catalogue,
  source: Ref,
  target: Target,
): Landing {
  // An output is named after the step output it reads.
  if (target.kind === 'outputs')
    return source.kind === 'steps'
      ? { to: target }
      : { refused: 'Only a step’s output goes in the outputs.', port: null };
  const { step } = target;
  const picked =
    target.kind === 'port' ? target : portFor(workflow, catalogue, step, source);
  if ('reason' in picked) return { refused: picked.reason, port: null };
  const { port } = picked;
  const refused = dragRefusal(workflow, catalogue, step, port, source);
  if (refused === null) return { to: { kind: 'port', step, port } };
  return { refused: target.kind === 'step' ? `${port}: ${refused}` : refused, port };
}

/** Everything a wire can come from; `files` are the workflow's own. */
export function wireSources(
  workflow: Workflow,
  catalogue: Catalogue,
  files: readonly Ref[],
): Ref[] {
  return [
    ...workflow.inputs.map((input): Ref => ({ kind: 'inputs', name: input.id })),
    ...outputSources(workflow, catalogue),
    ...files,
  ];
}

export function connected(
  values: Values,
  catalogue: Catalogue,
  source: Ref,
  to: PortTarget,
): Values {
  const workflow = readWorkflow(values);
  if (to.kind === 'port') {
    const step = workflow.steps[to.step];
    const inputs = step === undefined ? null : stepInputs(catalogue, step);
    const many = inputs?.find((input) => input.name === to.port)?.many ?? false;
    return wire(values, to.step, to.port, source, many);
  }
  if (source.kind !== 'steps') return values;
  const entry = workflow.outputs.find((found) => found.name === to.entry);
  if (entry === undefined)
    return setEntry(values, freeName(source.output, sharedNames(workflow), '_'), {
      from: source,
    });
  return setEntry(
    values,
    entry.name,
    entryFields(entry, outputType(workflow, catalogue, source), { from: source }),
  );
}

/** A wire's end lifted off the port `from` to `to`; put down on nothing, it is removed. */
export function lifted(
  values: Values,
  catalogue: Catalogue,
  source: Ref,
  from: { step: number; port: string },
  to: PortTarget | null,
): Values {
  if (to?.kind === 'port' && to.step === from.step && to.port === from.port)
    return values;
  const without = unwire(values, from.step, from.port, source);
  return to === null ? without : connected(without, catalogue, source, to);
}
