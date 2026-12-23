import type { DefinitionError } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { Chip } from '@/ui/Chip';
import { IconButton } from '@/ui/IconButton';
import { TextInput } from '@/ui/TextInput';
import { Group } from '@/ui/layout';
import type { FormulaAnswer } from '../../formula/check';
import type { FlowAbout } from '../../formula/flow';
import { FormulaCard } from '../../formula/FormulaCard';
import { FieldBox } from '../../shared/FieldBox';
import { isUnder } from '../../shared/problem-path';
import { freshKey } from '../../shared/values';
import type { TaskValues } from '../task-values';
import { FACTS } from './formula-scope';
import { inGroup } from './groups';
import {
  renamed,
  renamedInChecks,
  withLine,
  withoutInChecks,
  type ScoreValue,
} from './scoring-values';
import { renamedInShow, withoutInShow } from './show';
import { useRenaming } from './use-renaming';
import type { Scoring } from './use-scoring';
import classes from '../task.module.css';

export function ValueCards({
  values,
  scoring: { catalogue, scope, answers, now, rows },
  troubles,
  errors,
  disabled,
  onChange,
}: {
  values: TaskValues;
  scoring: Scoring;
  /** What the server said of each value, by its key. */
  troubles: ReadonlyMap<string, string>;
  errors: DefinitionError[];
  disabled: boolean;
  onChange: (change: Partial<TaskValues>) => void;
}) {
  const renaming = useRenaming();
  const setValues = (scoreValues: ScoreValue[]) => onChange({ scoreValues });
  const flowNames = new Map<string, Omit<FlowAbout, 'name'>>([
    ...values.scoreGroups.map(
      (group) =>
        [
          group.name,
          {
            kind: 'group',
            description: rows
              .filter((row) => inGroup(row, group))
              .map((row) => row.title)
              .join(', '),
          },
        ] as const,
    ),
    ['all', { kind: 'group', description: rows.map((row) => row.title).join(', ') }],
    ...values.scoreValues.map(
      (value) =>
        [
          value.name,
          {
            kind: 'value',
            description: answers.get(value.key)?.words ?? value.text,
          },
        ] as const,
    ),
    ...FACTS.map(
      (fact) => [fact.name, { kind: 'fact', description: fact.line }] as const,
    ),
  ]);
  return (
    <>
      {values.scoreValues.map((value) => {
        const answer = answers.get(value.key);
        const trouble = troubles.get(value.key);
        const kind = kindOf(value.text, answer, trouble);
        const head = (
          <Group gap={8} align="end">
            <FieldBox name={`value-${value.name}`}>
              <TextInput
                label="Name"
                width="lg"
                value={value.name}
                disabled={disabled}
                onChange={(name) => {
                  renaming.start(value.key, value.name);
                  setValues(
                    values.scoreValues.map((item) =>
                      item.key === value.key ? { ...item, name } : item,
                    ),
                  );
                }}
                onCommit={() => {
                  const from = renaming.from(value.key);
                  if (from === undefined || catalogue === null) return;
                  const next = renamed(values.scoreValues, from, value.name, catalogue);
                  if (next === null) return;
                  renaming.end(value.key);
                  const show = renamedInShow(values.show, 'values', from, value.name);
                  const checks = renamedInChecks(values.checks, from, value.name);
                  onChange({ scoreValues: next, show, checks });
                }}
              />
            </FieldBox>
            {kind !== null && (
              <Chip tone={kind === 'to fix' ? 'warn' : 'quiet'}>{kind}</Chip>
            )}
            <span className={classes.formulaGap} />
            {!disabled && (
              <IconButton
                sign="✕"
                label={`Remove ${value.name}`}
                disabled={disabled}
                onClick={() => {
                  // The name what reads it still has, while a new one is typed.
                  const read = renaming.from(value.key) ?? value.name;
                  onChange({
                    scoreValues: values.scoreValues.filter(
                      (item) => item.key !== value.key,
                    ),
                    show: withoutInShow(values.show, 'values', read),
                    checks: withoutInChecks(values.checks, read),
                  });
                }}
              />
            )}
          </Group>
        );
        return (
          <div
            key={value.key}
            id={`value-${value.key}`}
            role="group"
            aria-label={`Value ${value.name}`}
            className={classes.valueCard}
          >
            {catalogue !== null && scope !== null ? (
              <FormulaCard
                disabled={disabled}
                head={head}
                name={value.name}
                names={flowNames}
                label={value.name}
                scope={scope}
                catalogue={catalogue}
                value={value.text}
                kind={kind ?? ''}
                answer={answer}
                check={now.get(value.key)}
                autoFocus={value.text === '' && value.tree === null}
                notes={notesFor(errors, value.name)}
                trouble={trouble}
                onChange={(text) =>
                  setValues(
                    values.scoreValues.map((item) =>
                      item.key === value.key ? withLine(item, text) : item,
                    ),
                  )
                }
              />
            ) : (
              <Card>
                {head}
                {trouble !== undefined && <BodyText>{trouble}</BodyText>}
              </Card>
            )}
          </div>
        );
      })}
      <div className={classes.ownWidth}>
        {!disabled && (
          <Button
            variant="secondary"
            disabled={catalogue === null}
            onClick={() => {
              const taken = new Set([
                ...values.scoreValues.map((value) => value.name),
                ...values.scoreGroups.map((group) => group.name),
                ...FACTS.map((fact) => fact.name),
                'all',
              ]);
              let index = values.scoreValues.length + 1;
              while (taken.has(`value_${String(index)}`)) index += 1;
              setValues([
                ...values.scoreValues,
                {
                  key: freshKey('v'),
                  name: `value_${String(index)}`,
                  text: '',
                  tree: null,
                  built: '',
                },
              ]);
            }}
          >
            Add a value
          </Button>
        )}
      </div>
    </>
  );
}

/**
 * What a value's chip says it gives: nothing while the server has not
 * checked its line as it stands; `to fix` for a line with a problem, or a
 * value the last save was refused for at its name.
 */
function kindOf(
  text: string,
  answer: FormulaAnswer | undefined,
  trouble: string | undefined,
): string | null {
  if (text.trim() === '') return 'empty';
  if (trouble !== undefined) return 'to fix';
  if (answer?.text !== text) return null;
  return answer.problems.length === 0 &&
    (answer.kind === 'number' || answer.kind === 'text')
    ? answer.kind
    : 'to fix';
}

/** What the last save was refused for inside a value's formula. */
function notesFor(errors: DefinitionError[], name: string): string[] {
  const top = ['scoring', 'values', name];
  return errors
    .filter((error) => error.path.length > top.length && isUnder(error.path, top))
    .map((error) => error.message);
}
