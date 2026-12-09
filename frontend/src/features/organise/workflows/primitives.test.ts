import { describe, expect, it } from 'vitest';
import { PRIMITIVES } from '@/test/workflows';
import { readWorkflow } from './model';
import { byRef, declared } from './primitives';

const primitives = byRef(PRIMITIVES);

/** The one step of a workflow that uses `use` with `given`. */
function stepOf(use: string, given: Record<string, unknown>) {
  const [step] = readWorkflow({ steps: [{ id: 'game', use, with: given }] }).steps;
  if (step === undefined) throw new Error('the step is read');
  return step;
}

describe('a primitive as a step declares it', () => {
  it('is nothing for a step that uses a workflow', () => {
    expect(declared(primitives, stepOf('acme/inner@v1', {}))).toBeNull();
  });

  it('is the first form whose inputs hold every port the step gives', () => {
    const one = declared(
      primitives,
      stepOf('unicon/exec', {
        program: ['a'],
        language: 'c',
        data: { input: 'b' },
        cpu_time_limit: 1,
        memory_limit: 256,
      }),
    );
    expect(Object.keys(one?.inputs ?? {})).toEqual([
      'program',
      'language',
      'entry',
      'data',
      'manifest',
      'cpu_time_limit',
      'wall_time_limit',
      'memory_limit',
    ]);
    expect(Object.keys(one?.outputs ?? {})).toEqual([
      'output',
      'time_ms',
      'wall_time_ms',
      'memory_kb',
      'values_error',
      'ended',
      'log',
      'outcome',
    ]);
    expect(one?.description).toBe(
      'Compiles a program once, runs it under limits and records its outbox, time and memory.',
    );
  });

  it('is the first form for a new step, a half-wired one, or one given only what compiles a program', () => {
    const one = primitives.get('unicon/exec')?.forms.one;
    for (const given of [
      {},
      { program: ['a'], cpu_time_limit: 1 },
      { program: ['a'], language: 'c' },
    ]) {
      const drawn = declared(primitives, stepOf('unicon/exec', given));
      expect(drawn?.inputs).toBe(one?.inputs);
      expect(drawn?.outputs).toEqual(one?.outputs);
    }
  });

  it('gives each program of a programs form its outputs, by the name the step gives it', () => {
    const programs = declared(
      primitives,
      stepOf('unicon/exec', {
        programs: {
          entrant: { program: ['a'], language: 'c', cpu_time_limit: 1 },
          judge: { program: ['b'], language: 'python', cpu_time_limit: 2 },
        },
      }),
    );
    expect(Object.keys(programs?.outputs ?? {})).toEqual([
      'facts',
      'outcome',
      ...['entrant', 'judge'].flatMap((program) =>
        [
          'output',
          'time_ms',
          'wall_time_ms',
          'memory_kb',
          'ended',
          'signal',
          'ended_at',
          'stopped_by',
          'log',
        ].map((output) => `${program}.${output}`),
      ),
    ]);
  });

  it('has no ports when no one form holds every port the step gives', () => {
    const none = declared(
      primitives,
      stepOf('unicon/exec', { program: ['a'], language: 'c', programs: {} }),
    );
    expect(none?.inputs).toEqual({});
    expect(none?.outputs).toEqual({});
  });
});
