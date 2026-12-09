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

/** What `declared` reads of a step: what it uses and the ports it gives. */
type StepGiven = { use: string; with: Readonly<Record<string, WithValue>> };

/**
 * A primitive's declaration as `step` uses it, or null when the step uses
 * no primitive. A primitive of several forms is drawn as the
 * first form, in the declaration's order, whose inputs hold every port the
 * step gives, so a new step, or one with a required port not yet given, still
 * shows the ports to wire. This only chooses what to draw: whether the step
 * fits its form is the forge's check, at the save. A step giving ports no one
 * form holds has none. A programs form's step gives each program's outputs,
 * `<program>.<output>`, by the names it gives them.
 */
export function declared(
  primitives: Map<string, PrimitiveInfo>,
  step: StepGiven,
): SteppedPrimitive | null {
  const found = primitives.get(step.use);
  if (found === undefined) return null;
  const { forms, ...named } = found;
  const given = Object.keys(step.with);
  const form = Object.values(forms).find((each) =>
    given.every((name) => name in each.inputs),
  );
  if (form === undefined)
    return { ...named, limits: {}, limits_from: {}, inputs: {}, outputs: {} };
  const programs = Object.entries(form.inputs).flatMap(([name, port]) => {
    const value = step.with[name];
    if (port.type !== 'programs' || value?.kind !== 'mapping') return [];
    return value.entries.flatMap((program) =>
      Object.entries(port.outputs ?? {}).map(
        ([output, decl]) => [`${program.name}.${output}`, decl] as const,
      ),
    );
  });
  return {
    ...named,
    description: form.description ?? found.description,
    limits: form.limits,
    limits_from: form.limits_from,
    inputs: form.inputs,
    outputs: { ...form.outputs, ...Object.fromEntries(programs) },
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
