import { describe, expect, it } from 'vitest';
import { PRIMITIVES } from '@/test/workflows';
import { readWorkflow } from './model';
import { byRef, declared } from './primitives';

const primitives = byRef(PRIMITIVES);

/** The one step of a workflow that uses `use` with `given`, linked to itself when `linked`. */
function stepOf(use: string, given: Record<string, unknown>, linked = false) {
  const [step] = readWorkflow({
    steps: [{ id: 'game', use, with: given }],
    links: linked ? ['game -> other'] : [],
  }).steps;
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

  it('gives a linked step the ports of one program run side by side', () => {
    const linked = declared(
      primitives,
      stepOf('unicon/exec', { program: ['a'], stops_others: true }, true),
    );
    expect(linked?.inputs).toHaveProperty('stops_others');
    expect(Object.keys(linked?.outputs ?? {})).toEqual([
      'output',
      'time_ms',
      'wall_time_ms',
      'memory_kb',
      'ended',
      'signal',
      'ended_at',
      'stopped_by',
      'log',
      'facts',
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
