import type { MenuEntry } from '@/ui/ActionMenu';
import { outputSources, stepInputs, type Catalogue } from '../catalogue';
import { clearPort, freeName, setInput, sharedNames, unwire } from '../draft/edit';
import type { Draft } from '../draft/use-workflow-draft';
import { connected, wireSources, type PortTarget, type Target } from '../draft/wiring';
import { NEW_OUTPUT, sourceAt, targetAt, type Drop } from '../graph/ends';
import { OUTPUTS_BOX, stepBox, type Box } from '../graph/layout';
import type { Side } from '../graph/view';
import { refsOf, type Ref } from '../model';
import type { Selected } from '../selection';
import { refWords } from '../words';

/**
 * A port's menu, which does with the keyboard what a drag does. Every source
 * and target is offered, each one refused with its reason, so a menu is built
 * only when it opens.
 */

export type MenuParts = {
  draft: Draft;
  catalogue: Catalogue;
  refusal: (source: Ref, target: Target) => string | null;
  connect: (source: Ref, drop: Drop) => void;
  select: (next: Selected) => void;
};

export function portLabel(
  { workflow }: Draft,
  box: Box,
  port: string,
  side: Side,
): string | null {
  if (side === 'left') {
    const target = targetAt(box, port);
    if (target === null) return null;
    return target.kind === 'port'
      ? `The port ${port} of ${workflow.steps[target.step]?.id ?? ''}`
      : `The output ${port}`;
  }
  const source = sourceAt(box, port, workflow);
  if (source === null) return null;
  if (source.kind === 'steps') return `The output ${source.output} of ${source.name}`;
  return `The ${source.kind === 'inputs' ? 'input' : 'file'} ${source.name}`;
}

export function portEntries(
  parts: MenuParts,
  box: Box,
  port: string,
  side: Side,
): MenuEntry[] {
  if (side === 'right') {
    const source = sourceAt(box, port, parts.draft.workflow);
    return source === null ? [] : outOf(parts, source);
  }
  const target = targetAt(box, port);
  if (target === null) return [];
  return target.kind === 'port'
    ? intoStep(parts, { target, box: box.key, port })
    : intoOutput(parts, { target, box: box.key, port });
}

function wireTo(
  { refusal, connect }: MenuParts,
  text: string,
  source: Ref,
  drop: Drop,
): MenuEntry {
  return {
    kind: 'item',
    text,
    reason: refusal(source, drop.target),
    onSelect: () => connect(source, drop),
  };
}

/** What a step's port can be given, and what it is given now to take away. */
function intoStep(
  parts: MenuParts,
  drop: Drop & { target: Extract<PortTarget, { kind: 'port' }> },
): MenuEntry[] {
  const { draft, catalogue, select } = parts;
  const { workflow, edit } = draft;
  const { step: index, port } = drop.target;
  const step = workflow.steps[index];
  if (step === undefined) return [];
  const input = stepInputs(catalogue, step)?.find((found) => found.name === port);
  const value = step.with[port];

  const giving: MenuEntry[] =
    input === undefined
      ? []
      : [
          {
            kind: 'item',
            text: 'Give it a value in the step’s drawer',
            onSelect: () => select({ kind: 'step', index }),
          },
          {
            kind: 'item',
            text: `A new input, of type ${input.type}, wired here`,
            onSelect: () => {
              const id = freeName(port, sharedNames(workflow), '_');
              const { type, options } = input;
              edit((values) =>
                connected(
                  setInput(values, id, { type, options }),
                  catalogue,
                  { kind: 'inputs', name: id },
                  drop.target,
                ),
              );
            },
          },
        ];

  const taking = (): MenuEntry[] => {
    if (value === undefined) return [];
    if (input?.many === true && value.kind === 'list')
      return refsOf(value).map((ref) => ({
        kind: 'item',
        text: `Remove the wire from ${refWords(ref)}`,
        onSelect: () => edit((values) => unwire(values, index, port, ref)),
      }));
    return [
      {
        kind: 'item',
        text: value.kind === 'wire' ? 'Remove the wire' : 'Clear the value',
        onSelect: () => edit((values) => clearPort(values, index, port)),
      },
    ];
  };

  return [
    { kind: 'heading', text: 'Wire from' },
    ...wireSources(workflow, catalogue, draft.files).map((source) =>
      wireTo(parts, refWords(source), source, drop),
    ),
    { kind: 'divider' },
    ...giving,
    ...taking(),
  ];
}

function intoOutput(parts: MenuParts, drop: Drop): MenuEntry[] {
  const { draft, catalogue, select } = parts;
  return [
    { kind: 'heading', text: 'Read from' },
    ...outputSources(draft.workflow, catalogue).map((source) =>
      wireTo(parts, refWords(source), source, drop),
    ),
    { kind: 'divider' },
    {
      kind: 'item',
      text: 'Change it in the outputs',
      onSelect: () => select({ kind: 'outputs' }),
    },
  ];
}

/** Every port of another step a wire from `source` could go to. */
function outOf(parts: MenuParts, source: Ref): MenuEntry[] {
  const { draft, catalogue, connect } = parts;
  const naming: MenuEntry = {
    kind: 'item',
    text: 'Name it as an output',
    onSelect: () =>
      connect(source, {
        target: { kind: 'outputs', entry: null },
        box: OUTPUTS_BOX,
        port: NEW_OUTPUT,
      }),
  };
  return [
    ...(source.kind === 'steps' ? [naming] : []),
    { kind: 'heading', text: 'Wire to' },
    ...draft.workflow.steps.flatMap((step, index) =>
      source.kind === 'steps' && source.name === step.id
        ? []
        : (stepInputs(catalogue, step) ?? []).map(({ name: port }) =>
            wireTo(parts, `${port} of ${step.id}`, source, {
              target: { kind: 'port', step: index, port },
              box: stepBox(index),
              port,
            }),
          ),
    ),
  ];
}
