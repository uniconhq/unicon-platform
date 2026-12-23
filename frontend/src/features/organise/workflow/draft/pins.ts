import type { ApiError } from '@/api/problem';
import type { DefinitionProblem } from '@/api/schema';
import { definitionErrorsOf } from '../../shared/refusals';
import type { ProblemPath } from '../../shared/problem-path';
import type { Selected } from '../selection';
import { readWorkflow, type Workflow } from '../model';

/** The head of the page when it names nothing drawn. */
type Pin =
  | { kind: 'step'; index: number; port: string | null }
  | { kind: 'link'; index: number }
  | { kind: 'input'; id: string }
  | { kind: 'entry'; name: string }
  | { kind: 'page' };

function pinOf(path: ProblemPath): Pin {
  const [top, second, third, fourth] = path;
  if (top === 'steps' && typeof second === 'number') {
    const port = third === 'with' && typeof fourth === 'string' ? fourth : null;
    return { kind: 'step', index: second, port };
  }
  if (top === 'links' && typeof second === 'number')
    return { kind: 'link', index: second };
  if (top === 'inputs' && typeof second === 'string')
    return { kind: 'input', id: second };
  if (top === 'outputs' && typeof second === 'string')
    return { kind: 'entry', name: second };
  return { kind: 'page' };
}

export type Pinned = {
  steps: Map<number, DefinitionProblem[]>;
  ports: Map<string, DefinitionProblem[]>;
  links: Map<number, DefinitionProblem[]>;
  inputs: Map<string, DefinitionProblem[]>;
  entries: Map<string, DefinitionProblem[]>;
};

function add<K>(map: Map<K, DefinitionProblem[]>, key: K, problem: DefinitionProblem) {
  map.set(key, [...(map.get(key) ?? []), problem]);
}

/**
 * A problem with where it is in words and what to open to fix it: the box
 * it is pinned to, or nothing for one about the workflow as a whole.
 */
export type Placed = {
  problem: DefinitionProblem;
  where: string;
  opens: Selected | null;
};

const WHOLE: Record<string, string> = {
  '': 'The workflow',
  environment: 'Toolchains',
  inputs: 'Inputs',
  steps: 'Steps',
  links: 'Links',
  outputs: 'Outputs',
};

export function refusedProblems(error: ApiError): DefinitionProblem[] {
  return definitionErrorsOf(error).map((found) => ({ step: null, ...found }));
}

export function placed(problems: DefinitionProblem[], workflow: Workflow): Placed[] {
  return problems.map((problem) => {
    const pin = pinOf(problem.path);
    if (pin.kind === 'step') {
      const step = workflow.steps[pin.index];
      if (step !== undefined)
        return {
          problem,
          where: `Step ${step.id || '(no name)'}${pin.port === null ? '' : `, ${pin.port}`}`,
          opens: { kind: 'step', index: pin.index },
        };
    }
    if (pin.kind === 'link' && pin.index < workflow.links.length)
      return {
        problem,
        where: `Link ${String(pin.index + 1)}`,
        opens: { kind: 'link', index: pin.index },
      };
    if (pin.kind === 'input' && workflow.inputs.some((input) => input.id === pin.id))
      return {
        problem,
        where: `Input ${pin.id}`,
        opens: { kind: 'input', id: pin.id },
      };
    if (
      pin.kind === 'entry' &&
      workflow.outputs.some((entry) => entry.name === pin.name)
    )
      return { problem, where: `Outputs, ${pin.name}`, opens: { kind: 'outputs' } };
    const [head = ''] = problem.path;
    return { problem, where: WHOLE[head] ?? problem.path.join(' › '), opens: null };
  });
}

/** A port's key is `<step>.<port>`. */
export function pinned(
  problems: DefinitionProblem[],
  { steps, links, inputs, outputs }: Workflow,
): Pinned {
  const found: Pinned = {
    steps: new Map(),
    ports: new Map(),
    links: new Map(),
    inputs: new Map(),
    entries: new Map(),
  };
  for (const problem of problems) {
    const pin = pinOf(problem.path);
    if (pin.kind === 'step' && pin.index < steps.length) {
      if (pin.port === null) add(found.steps, pin.index, problem);
      else add(found.ports, `${String(pin.index)}.${pin.port}`, problem);
    } else if (pin.kind === 'link' && pin.index < links.length)
      add(found.links, pin.index, problem);
    else if (pin.kind === 'input' && inputs.some((input) => input.id === pin.id))
      add(found.inputs, pin.id, problem);
    else if (pin.kind === 'entry' && outputs.some((entry) => entry.name === pin.name))
      add(found.entries, pin.name, problem);
  }
  return found;
}

export const NO_PINS: Pinned = pinned([], readWorkflow({}));

export type Warning =
  { kind: 'problem'; problem: DefinitionProblem } | { kind: 'newer'; version: string };

/**
 * The line under each box's head, by the box's key (`layout.ts`): a step's
 * first problem, its own or a port's, else a newer version of the workflow
 * it uses.
 */
export function warnings(
  pins: Pinned,
  workflow: Workflow,
  newerOf: (use: string) => string | null,
): Map<string, Warning> {
  const found = new Map<string, Warning>();
  const problem = (key: string, list: DefinitionProblem[]) => {
    const first = list[0];
    if (first !== undefined) found.set(key, { kind: 'problem', problem: first });
  };
  workflow.steps.forEach((step, index) => {
    const key = `step:${String(index)}`;
    problem(key, [
      ...(pins.steps.get(index) ?? []),
      ...[...pins.ports]
        .filter(([port]) => port.startsWith(`${String(index)}.`))
        .flatMap(([, list]) => list),
    ]);
    const version = newerOf(step.use);
    if (!found.has(key) && version !== null) found.set(key, { kind: 'newer', version });
  });
  for (const [id, list] of pins.inputs) problem(`input:${id}`, list);
  problem('outputs', [...pins.entries.values()].flat());
  return found;
}
