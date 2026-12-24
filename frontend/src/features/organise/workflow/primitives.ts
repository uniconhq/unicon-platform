import type { Primitive } from '@/api/schema';
import type { WithValue } from './model';

type Form = Primitive['forms'][string];
/** A primitive as one step uses it: the ports and limits of its form. */
export type SteppedPrimitive = Omit<Primitive, 'forms'> &
  Pick<Form, 'limits' | 'limits_from' | 'inputs' | 'outputs'>;

export function byRef(primitives: readonly Primitive[]): Map<string, Primitive> {
  return new Map(primitives.map((primitive) => [primitive.ref, primitive]));
}

type StepGiven = {
  use: string;
  with: Readonly<Record<string, WithValue>>;
  linked?: boolean;
};

/**
 * A primitive of several forms is drawn as the first form, in the
 * declaration's order, whose inputs hold every port the step gives, so a new
 * step, or one with a required port not yet given, still
 * shows the ports to wire. This only chooses what to draw: whether the step
 * fits its form is the server's check, at the save. A step giving ports no one
 * form holds has none. A linked step is one program of the form that runs
 * programs side by side, so it has that program's ports.
 */
export function declared(
  primitives: ReadonlyMap<string, Primitive>,
  step: StepGiven,
): SteppedPrimitive | null {
  const found = primitives.get(step.use);
  if (found === undefined) return null;
  const { forms, ...named } = found;
  if (step.linked === true) {
    const program = Object.values(forms)
      .flatMap((each) => Object.values(each.inputs))
      .find((port) => port.type === 'programs');
    if (program !== undefined)
      return {
        ...named,
        limits: {},
        limits_from: {},
        inputs: program.inputs ?? {},
        outputs: program.outputs ?? {},
      };
  }
  const given = Object.keys(step.with);
  const form = Object.values(forms).find((each) =>
    given.every((name) => name in each.inputs),
  );
  if (form === undefined)
    return { ...named, limits: {}, limits_from: {}, inputs: {}, outputs: {} };
  return {
    ...named,
    description: form.description ?? found.description,
    limits: form.limits,
    limits_from: form.limits_from,
    inputs: form.inputs,
    outputs: form.outputs,
  };
}

/** Whether `output` of `step` is its primitive's reserved one, which Unicon alone reads. */
export function isReserved(
  primitives: ReadonlyMap<string, Primitive>,
  step: StepGiven | undefined,
  output: string,
): boolean {
  return (
    step !== undefined && declared(primitives, step)?.outputs[output]?.reserved === true
  );
}
