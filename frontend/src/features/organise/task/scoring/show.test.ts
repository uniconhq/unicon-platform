import { describe, expect, it } from 'vitest';
import { requestOf } from '@/test/task-values';
import { readScoring, writeScoring } from './scoring-values';
import {
  emptyShow,
  momentsOf,
  runMoments,
  showSpot,
  showTroublesOf,
  withMoment,
  withRunMoment,
} from './show';

const SHOWN = [
  'name: Mean',
  'scoring:',
  '  groups:',
  '    sample: {input: sample.in}',
  '  values:',
  '    points: 1',
  '    bonus: 2',
  '    extra: 3',
  '  show:',
  '    always:',
  '      values: [points]',
  '      inputs: [time_limit, memory_limit]',
  '      outputs: [log]',
  '      runs:',
  '        - {of: sample, fields: [input, answer, score, time_ms]}',
  '    after_deadline:',
  '      values: [bonus]',
  '      runs:',
  '        - {of: all, fields: [input, answer, score]}',
  '    after_release:',
  '      values: [extra]',
  '',
].join('\n');

describe('a show', () => {
  it('round-trips unchanged: a switch turned on and off again writes nothing', () => {
    const doc = requestOf(SHOWN);
    const before = readScoring(doc);
    const toggled = withMoment(
      withMoment(before.show, 'values', 'bonus', 'always', true),
      'values',
      'bonus',
      'always',
      false,
    );
    const back = withMoment(toggled, 'values', 'bonus', 'after_deadline', true);
    expect(back).toEqual(before.show);
    writeScoring(doc, before, { ...before, show: back });
    expect(doc).toEqual(requestOf(SHOWN));
  });

  it('writes each moment as it read it when the rest of scoring changes', () => {
    const doc = requestOf(SHOWN);
    const before = readScoring(doc);
    const after = {
      ...before,
      scoreValues: before.scoreValues.map((value) =>
        value.name === 'bonus' ? { ...value, tree: '3' } : value,
      ),
    };
    writeScoring(doc, before, after);
    expect(doc['scoring']).toMatchObject({
      values: { points: 1, bonus: 3 },
      show: (requestOf(SHOWN)['scoring'] as { show: unknown }).show,
    });
  });

  it('leaves out an empty moment, list and run entry, and show itself when nothing is shown', () => {
    const doc = requestOf(SHOWN);
    const before = readScoring(doc);
    let show = before.show;
    for (const [moment, name] of [
      ['always', 'points'],
      ['after_deadline', 'bonus'],
      ['after_release', 'extra'],
    ] as const) {
      show = withMoment(show, 'values', name, moment, false);
    }
    for (const name of ['time_limit', 'memory_limit'])
      show = withMoment(show, 'inputs', name, 'always', false);
    show = withMoment(show, 'outputs', 'log', 'always', false);
    for (const [of, fields, moment] of [
      ['sample', ['input', 'answer', 'score', 'time_ms'], 'always'],
      ['all', ['input', 'answer', 'score'], 'after_deadline'],
    ] as const) {
      for (const field of fields) show = withRunMoment(show, of, field, moment, false);
    }
    expect(show).toEqual(emptyShow());
    writeScoring(doc, before, { ...before, show });
    expect(doc['scoring']).not.toHaveProperty('show');
  });

  it('keeps one moment for each name, turning one on taking it out of the others', () => {
    let show = emptyShow();
    show = withMoment(show, 'values', 'score', 'after_deadline', true);
    expect(momentsOf(show, 'values', 'score')).toEqual(['after_deadline']);
    show = withMoment(show, 'values', 'score', 'after_release', true);
    expect(momentsOf(show, 'values', 'score')).toEqual(['after_release']);
    show = withMoment(show, 'values', 'score', 'always', true);
    expect(momentsOf(show, 'values', 'score')).toEqual(['always']);
    expect(withMoment(show, 'values', 'score', 'always', false)).toEqual(emptyShow());
  });

  it('turns a run field on and off as a name, its entry going with its last field', () => {
    let show = emptyShow();
    show = withRunMoment(show, 'sample', 'time_ms', 'after_deadline', true);
    show = withRunMoment(show, 'sample', 'score', 'after_release', true);
    show = withRunMoment(show, 'sample', 'score', 'after_deadline', true);
    expect(show.after_deadline.runs).toEqual([
      { of: 'sample', fields: ['time_ms', 'score'] },
    ]);
    // One moment: the deadline took it out of the release.
    expect(runMoments(show, 'sample', 'score')).toEqual(['after_deadline']);
    expect(show.after_release.runs).toEqual([]);
    show = withRunMoment(show, 'sample', 'score', 'always', true);
    expect(runMoments(show, 'sample', 'score')).toEqual(['always']);
    expect(show.after_release.runs).toEqual([]);
    expect(show.after_deadline.runs).toEqual([{ of: 'sample', fields: ['time_ms'] }]);
    show = withRunMoment(show, 'sample', 'time_ms', 'after_deadline', false);
    expect(show.after_deadline.runs).toEqual([]);
  });

  it('puts what the server said by the row it names, counted in show as the file writes it', () => {
    const show = emptyShow();
    show.always.inputs = ['token'];
    show.after_release.runs = [
      { of: 'samples', fields: [] },
      { of: 'all', fields: ['score', 'log'] },
    ];
    const troubles = showTroublesOf(show, [
      { path: ['scoring', 'show', 'always', 'inputs', 0], message: 'A setting.' },
      {
        path: ['scoring', 'show', 'after_release', 'runs', 0, 'fields', 1],
        message: 'A file.',
      },
      { path: ['scoring', 'show', 'after_release', 'runs', 0, 'of'], message: 'Of.' },
      { path: ['scoring', 'show', 'always', 'outputs', 3], message: 'No such row.' },
    ]);
    expect([...troubles]).toEqual([
      [showSpot('inputs', 'token'), 'A setting.'],
      [showSpot('runs', 'all', 'log'), 'A file.'],
      [showSpot('runs', 'all'), 'Of.'],
    ]);
  });
});
