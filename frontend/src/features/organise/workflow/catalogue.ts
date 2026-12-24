import type { Primitive } from '@/api/schema';
import type { Colour } from '@/api/types';
import type { Ref, Workflow } from './model';
import { declared } from './primitives';

/** What the steps of a workflow can run, each by the ref a step names it with. */
export type Catalogue = {
  primitives: ReadonlyMap<string, Primitive>;
  /** The versions of workflows that run as one step. */
  boxes: ReadonlyMap<string, BoxDecl>;
};

export type BoxDecl = {
  newer: string | null;
  description: string | null;
  inputs: Omit<StepInput, 'many'>[];
  outputs: StepOutput[];
};

export type StepInput = {
  name: string;
  type: string;
  options: string[] | null;
  optional: boolean;
  /** The types a wire into it may carry, as the server says. */
  accepts: string[];
  many: boolean;
};

export type StepOutput = {
  name: string;
  type: string | null;
  outcomes: Record<string, Colour> | null;
};

type Step = Workflow['steps'][number];

/** Null for a step that runs nothing the page knows. */
export function stepInputs(catalogue: Catalogue, step: Step): StepInput[] | null {
  const primitive = declared(catalogue.primitives, step);
  if (primitive !== null)
    return Object.entries(primitive.inputs).map(([name, port]) => ({
      name,
      type: port.type,
      options: port.options,
      optional: port.optional,
      accepts: port.accepts ?? [],
      many: port.many,
    }));
  // A workflow's input takes one value.
  return (
    catalogue.boxes.get(step.use)?.inputs.map((input) => ({ ...input, many: false })) ??
    null
  );
}

/** A primitive's reserved output is Unicon's alone, so it is not among them. */
export function stepOutputs(catalogue: Catalogue, step: Step): StepOutput[] {
  const primitive = declared(catalogue.primitives, step);
  if (primitive !== null)
    return Object.entries(primitive.outputs)
      .filter(([, port]) => !port.reserved)
      .map(([name, port]) => ({
        name,
        type: port.type,
        outcomes: port.outcomes,
      }));
  return catalogue.boxes.get(step.use)?.outputs ?? [];
}

export function outputType(
  workflow: Workflow,
  catalogue: Catalogue,
  ref: Ref | null,
): string | null {
  if (ref?.kind !== 'steps') return null;
  const step = workflow.steps.find((found) => found.id === ref.name);
  if (step === undefined) return null;
  return (
    stepOutputs(catalogue, step).find((output) => output.name === ref.output)?.type ??
    null
  );
}

/** Every step's outputs, as an output of the workflow can read them. */
export function outputSources(
  workflow: Workflow,
  catalogue: Catalogue,
): Extract<Ref, { kind: 'steps' }>[] {
  return workflow.steps.flatMap((step) =>
    stepOutputs(catalogue, step).map((output) => ({
      kind: 'steps' as const,
      name: step.id,
      output: output.name,
    })),
  );
}
