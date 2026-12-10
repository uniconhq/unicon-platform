import type { Primitive, PrimitivePort } from '@/api/types';
import type { WithValue } from './model';

/**
 * The platform's primitives as the tray and the graph read them: each with
 * its forms, each form's ports and the limits it raises.
 */
export type PrimitiveInfo = Primitive;
export type PortDecl = PrimitivePort;
type Form = PrimitiveInfo['forms'][string];
/** A primitive as one step uses it: the ports and limits of its form. */
export type SteppedPrimitive = Omit<PrimitiveInfo, 'forms'> &
  Pick<Form, 'limits' | 'limits_from' | 'inputs' | 'outputs'>;

/** The primitives by the reference a step uses them by. */
export function byRef(primitives: PrimitiveInfo[]): Map<string, PrimitiveInfo> {
  return new Map(primitives.map((primitive) => [primitive.ref, primitive]));
}

/** What `declared` reads of a step: what it uses, the ports it gives, and whether it is linked. */
type StepGiven = {
  use: string;
  with: Readonly<Record<string, WithValue>>;
  linked?: boolean;
};

/**
 * A primitive's declaration as `step` uses it, or null when the step uses
 * no primitive. A primitive of several forms is drawn as the
 * first form, in the declaration's order, whose inputs hold every port the
 * step gives, so a new step, or one with a required port not yet given, still
 * shows the ports to wire. This only chooses what to draw: whether the step
 * fits its form is the forge's check, at the save. A step giving ports no one
 * form holds has none. A linked step is one program of the form that runs
 * programs side by side, so it has that program's ports.
 */
export function declared(
  primitives: Map<string, PrimitiveInfo>,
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

/** Whether `output` of `step` is its primitive's reserved one, which forge alone reads. */
export function isReserved(
  primitives: Map<string, PrimitiveInfo>,
  step: StepGiven | undefined,
  output: string,
): boolean {
  return (
    step !== undefined && declared(primitives, step)?.outputs[output]?.reserved === true
  );
}
