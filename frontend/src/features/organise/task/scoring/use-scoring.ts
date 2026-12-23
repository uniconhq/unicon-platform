import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { $api } from '@/api/query';
import type { TaskRequest } from '@/api/schema';
import {
  CHECKING,
  due,
  saveBlocker,
  useFormulaChecks,
  type FormulaAnswer,
  type FormulaPlace,
} from '../../formula/check';
import { formulaValue } from '../../formula/tree';
import { namedTwice } from '../../shared/values';
import { boxOptions } from '../../workflow/use-catalogue';
import { parseUse } from '../../workflow/queries';
import type { ChosenWorkflow } from '../use-chosen-workflow';
import { runKeys, type TaskValues } from '../task-values';
import { outputColumns, scopeOf, runInputColumns } from './formula-scope';
import { inGroup, runRows } from './groups';
import type { ScoreValue } from './scoring-values';

const NONE: TaskValues['scoreValues'] = [];

/**
 * What the task's formulas read, and what the server says of each: the one
 * answer the Scoring card draws and the save waits for. `formulas` are the
 * stored values' lines as the server read them. While there is no Scoring card,
 * `on` false, no formula is checked.
 */
export function useScoring(
  values: TaskValues,
  formulas: TaskRequest['formulas'],
  workflow: ChosenWorkflow,
  on: boolean,
) {
  const { scoreGroups: groups, runs, inputs } = values;
  const scoreValues = on ? values.scoreValues : NONE;
  const blocks = $api.useQuery('get', '/api/v1/blocks', {}, { enabled: on });
  const catalogue = blocks.data ?? null;
  const ref = parseUse(values.workflow.trim());
  const box = useQuery({
    ...boxOptions(ref ?? { owner: '', name: '', version: '' }, runs.inputs),
    enabled: on && ref !== null,
    retry: false,
  });

  /** The workflow's outputs, each a column of every run. */
  const outputs = useMemo(() => {
    const texts = (box.data?.outputs ?? []).filter(({ kind }) => kind === 'text');
    return outputColumns(
      workflow.request,
      texts.map(({ name }) => name),
    );
  }, [workflow.request, box.data]);
  // A formula also reads each input set for each run, as a column of its run.
  const repeated = useMemo(
    () => runInputColumns(runs.inputs, inputs),
    [runs.inputs, inputs],
  );
  const columns = useMemo(() => [...outputs, ...repeated], [outputs, repeated]);
  const rows = useMemo(() => runRows(runs, inputs), [runs, inputs]);

  // Until the blocks and what a run gives are in, a line is not checked, so
  // no output is called unknown.
  const known =
    catalogue !== null && workflow.read === 'ready' && box.data !== undefined;
  const placeOf = (value: ScoreValue): FormulaPlace | null =>
    known
      ? {
          where: 'task',
          task: {
            value: value.name,
            values: Object.fromEntries(
              scoreValues
                .filter(({ name }) => name.trim() !== '' && name !== value.name)
                .map(({ name, tree }) => [name, formulaValue(tree)]),
            ),
            groups: groups
              .map(({ name }) => name)
              .filter((name) => name.trim() !== '' && name !== 'all'),
            columns: Object.fromEntries(columns.map(({ name, kind }) => [name, kind])),
            keys: runKeys(values),
          },
        }
      : null;
  const { latest: answers, now } = useFormulaChecks(
    scoreValues.map((value) => ({
      key: value.key,
      text: value.text,
      place: placeOf(value),
    })),
  );

  // What each value gives: as read, then as the server's latest checks say.
  const kinds = useMemo(() => {
    const found = Object.fromEntries(
      Object.entries(formulas).map(([name, { kind }]) => [name, kind]),
    );
    for (const { key } of scoreValues) Object.assign(found, answers.get(key)?.kinds);
    return found;
  }, [formulas, scoreValues, answers]);
  /** What a formula may read, null until it is known. */
  const scope = useMemo(
    () =>
      known
        ? {
            ...scopeOf(groups, scoreValues, columns, kinds),
            members: Object.fromEntries([
              ...groups.map((group) => [
                group.name,
                rows.filter((row) => inGroup(row, group)).map((row) => row.title),
              ]),
              ['all', rows.map((row) => row.title)],
            ]) as Record<string, string[]>,
          }
        : null,
    [known, columns, rows, groups, scoreValues, kinds],
  );

  const blockers = scoreValues.flatMap(
    (value) =>
      saveBlocker(
        `The formula of “${value.name}”`,
        value,
        value.tree,
        placeOf(value),
        now.get(value.key),
      ) ?? [],
  );
  const problems = [
    ...namedTwice(
      groups.map(({ name }) => name),
      (name) => `Two groups are called “${name}”. Give each its own name.`,
      'Two groups have no name.',
    ),
    ...namedTwice(
      scoreValues.map(({ name }) => name),
      (name) => `Two values are called “${name}”. Give each its own name.`,
      'Two values have no name.',
    ),
    ...new Set(blockers.filter((blocker) => blocker !== CHECKING)),
  ];

  return {
    catalogue,
    /** Whether the blocks, or the workflow's outputs, could not be read. */
    failed: {
      blocks: blocks.isLoadingError,
      outputs: workflow.read === 'failed' || box.isLoadingError,
    },
    box: box.data?.outputs,
    outputs,
    repeated,
    rows,
    answers,
    now,
    scope,
    /** The answers whose trees an edited line has still to take, by its value. */
    due: new Map(
      scoreValues.flatMap((value): [string, FormulaAnswer][] => {
        const answer = due(value, now.get(value.key));
        return answer === null ? [] : [[value.key, answer]];
      }),
    ),
    /** What keeps the save back, such as a line the server cannot read. */
    problems: on ? problems : [],
    /** Whether an edited line, whose tree a save writes, is still being checked. */
    checking: blockers.includes(CHECKING),
    /** The values that give text, whose expected value a check writes as text. */
    texts: new Set(
      scoreValues.map(({ name }) => name).filter((name) => kinds[name] === 'text'),
    ),
  };
}

export type Scoring = ReturnType<typeof useScoring>;
