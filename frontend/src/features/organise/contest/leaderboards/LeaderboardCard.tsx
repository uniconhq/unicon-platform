import { useState } from 'react';
import { $api } from '@/api/query';
import type { Catalogue, DefinitionError } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Card } from '@/ui/Card';
import { IconButton } from '@/ui/IconButton';
import { Button } from '@/ui/Button';
import { RadioGroup } from '@/ui/RadioGroup';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { written } from '../../formula/tree';
import type { FlowAbout } from '../../formula/flow';
import type { FormulaAnswer, LineCheck } from '../../formula/check';
import { FieldBox } from '../../shared/FieldBox';
import { LeaderboardTable } from '@/ui/leaderboards/table';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Group } from '@/ui/layout';
import { ShownField } from '@/ui/ShownField';
import { CardPart } from '../../task/BuildCard';
import shared from '../../shared/organise.module.css';
import classes from './leaderboards.module.css';
import {
  audienceSentence,
  withLeaderboardName,
  blankColumn,
  leaderboardScope,
  previewRows,
  withColumnLine,
  type LeaderboardDraft,
  type ColumnDraft,
  type RowsKind,
  type ShowDraft,
  type SortDraft,
  type Who,
  renameColumn,
  settleColumn,
  dropColumn,
  setWho,
} from './model';
import type { TasksRead } from './use-tasks-read';
import { messagesFor } from './field-refusals';
import { FieldMessages } from './FieldMessages';
import { ColumnFields } from './ColumnFields';

const WAYS = [
  { value: 'desc', label: 'Highest first' },
  { value: 'asc', label: 'Lowest first' },
];

type ChangeLeaderboard = (
  change: (leaderboard: LeaderboardDraft) => LeaderboardDraft,
) => void;

/** What each name a column's formula may use stands for, for its drawing. */
function flowNamesOf(
  leaderboard: LeaderboardDraft,
  others: readonly LeaderboardDraft[],
  tasks: readonly string[],
  titles: Readonly<Record<string, string>>,
  answers: ReadonlyMap<string, FormulaAnswer>,
): Map<string, Omit<FlowAbout, 'name'>> {
  const about = (column: ColumnDraft) => ({
    kind: 'column' as const,
    description: answers.get(column.key)?.words ?? column.text,
  });
  return new Map<string, Omit<FlowAbout, 'name'>>([
    ...tasks.map(
      (task) =>
        [written(task), { kind: 'task', description: titles[task] ?? task }] as const,
    ),
    ...leaderboard.columns.map(
      (column) => [written(column.name), about(column)] as const,
    ),
    ...others.flatMap((other) =>
      other.columns.map(
        (column) =>
          [`${written(other.key)}.${written(column.name)}`, about(column)] as const,
      ),
    ),
  ]);
}

/** The first column `used` does not name, for the next one to rank by or to show. */
function nextColumn(
  columns: readonly ColumnDraft[],
  used: readonly { name: string }[],
): string | null {
  const next = columns.find(
    (column) => !used.some((item) => item.name === column.name),
  );
  return next === undefined || next.name === '' ? null : next.name;
}

export function LeaderboardCard({
  org,
  contest,
  leaderboard,
  leaderboards,
  tasks,
  tasksRead,
  catalogue,
  answers,
  checks,
  kinds,
  contestants,
  refused,
  disabled,
  onChange,
  onRemove,
}: {
  org: string;
  contest: string;
  leaderboard: LeaderboardDraft;
  leaderboards: readonly LeaderboardDraft[];
  tasks: readonly string[];
  tasksRead: TasksRead | null;
  catalogue: Catalogue | null;
  answers: ReadonlyMap<string, FormulaAnswer>;
  checks: ReadonlyMap<string, LineCheck>;
  /** What each leaderboard's columns give, by its key and the column's name. */
  kinds: Readonly<Record<string, Readonly<Record<string, string>>>>;
  contestants: { id: string; display_name: string }[];
  refused: readonly DefinitionError[];
  disabled: boolean;
  onChange: ChangeLeaderboard;
  onRemove: () => void;
}) {
  const [added, setAdded] = useState<string | null>(null);
  const others = leaderboards.filter((other) => other.id !== leaderboard.id);
  const scope =
    catalogue === null || tasksRead === null
      ? null
      : leaderboardScope(
          leaderboard,
          leaderboards,
          tasks,
          tasksRead.gives,
          catalogue.leaderboard_facts,
          {
            ...Object.fromEntries(
              others.flatMap((other) =>
                Object.entries(kinds[other.key] ?? {}).map(([name, kind]) => [
                  `${other.key}.${name}`,
                  kind,
                ]),
              ),
            ),
            ...kinds[leaderboard.key],
          },
        );
  const names = leaderboard.columns
    .filter((column) => column.name !== '')
    .map((column) => ({ value: column.name, label: column.name }));
  const flowNames = flowNamesOf(
    leaderboard,
    others,
    tasks,
    tasksRead?.titles ?? {},
    answers,
  );
  const at = (field: string) => messagesFor(field, refused);
  return (
    <section
      aria-label={`Leaderboard ${leaderboard.key === '' ? 'new' : leaderboard.key}`}
      className={shared.stack}
    >
      <Card>
        <div className={shared.stack}>
          <Group gap="md" align="flex-end" justify="space-between">
            <FieldBox name={`${leaderboard.key}.key`}>
              <FieldBox name={`${leaderboard.key}.title`}>
                <TextInput
                  label="Name"
                  value={leaderboard.title}
                  placeholder={leaderboard.key}
                  width="lg"
                  disabled={disabled}
                  error={
                    at(`${leaderboard.key}.key`)[0] ?? at(`${leaderboard.key}.title`)[0]
                  }
                  onChange={(title) =>
                    onChange((current) =>
                      withLeaderboardName(current, title, [
                        ...tasks,
                        ...leaderboards
                          .filter((other) => other.id !== current.id)
                          .map((other) => other.key),
                        ...leaderboards.flatMap((other) =>
                          other.columns.map((column) => column.name),
                        ),
                      ]),
                    )
                  }
                />
              </FieldBox>
            </FieldBox>
            {!disabled && (
              <Button variant="secondary" disabled={disabled} onClick={onRemove}>
                Remove leaderboard
              </Button>
            )}
          </Group>
          <ShownField
            label="Key"
            description="Its link, and how other leaderboards' formulas name it."
          >
            <code className={classes.key}>{leaderboard.key}</code>
          </ShownField>
          <AudienceFields
            leaderboard={leaderboard}
            refused={refused}
            disabled={disabled}
            onChange={onChange}
          />
          <CardPart title="Columns">
            {leaderboard.columns.map((column) => (
              <ColumnFields
                key={column.key}
                column={column}
                leaderboardKey={leaderboard.key}
                answer={answers.get(column.key)}
                check={checks.get(column.key)}
                catalogue={catalogue}
                scope={scope}
                refused={refused}
                disabled={disabled}
                names={flowNames}
                autoFocus={added === column.key}
                onName={(name) =>
                  onChange((current) => renameColumn(current, column.key, name))
                }
                onNamed={() => onChange((current) => settleColumn(current, column.key))}
                onLine={(line) =>
                  onChange((current) => ({
                    ...current,
                    columns: current.columns.map((item) =>
                      item.key === column.key ? withColumnLine(item, line) : item,
                    ),
                  }))
                }
                onRemove={() => onChange((current) => dropColumn(current, column.key))}
              />
            ))}
            <div className={classes.ownWidth}>
              {!disabled && (
                <Button
                  variant="secondary"
                  disabled={disabled}
                  onClick={() => {
                    const column = blankColumn(
                      [
                        ...leaderboard.columns.map((column) => column.name),
                        ...tasks,
                        ...leaderboards.map((other) => other.key),
                      ],
                      leaderboard.columns.length + 1,
                    );
                    setAdded(column.key);
                    onChange((current) => ({
                      ...current,
                      columns: [...current.columns, column],
                    }));
                  }}
                >
                  Add a column
                </Button>
              )}
            </div>
          </CardPart>
          <RankingFields
            leaderboard={leaderboard}
            names={names}
            refused={refused}
            disabled={disabled}
            onChange={onChange}
          />
          <DisplayFields
            leaderboard={leaderboard}
            names={names}
            kinds={kinds[leaderboard.key]}
            refused={refused}
            disabled={disabled}
            onChange={onChange}
          />
          <Preview
            org={org}
            contest={contest}
            leaderboard={leaderboard}
            contestants={contestants}
            disabled={disabled}
          />
        </div>
      </Card>
    </section>
  );
}

type LeaderboardFieldsProps = {
  leaderboard: LeaderboardDraft;
  refused: readonly DefinitionError[];
  disabled: boolean;
  onChange: ChangeLeaderboard;
};

type Choice = { value: string; label: string };

function AudienceFields({
  leaderboard,
  refused,
  disabled,
  onChange,
}: LeaderboardFieldsProps) {
  return (
    <>
      <div className={classes.audience}>
        <FieldBox name={`${leaderboard.key}.audience.who`}>
          <RadioGroup
            label="Who can see this leaderboard?"
            value={leaderboard.who}
            disabled={disabled}
            error={messagesFor(`${leaderboard.key}.audience.who`, refused)[0]}
            options={[
              {
                value: 'organisers',
                label: 'Organisers only',
                description:
                  'Contestants never see it. Use it to check the numbers first.',
              },
              {
                value: 'contestants',
                label: 'Contestants',
                description: 'Everyone entered in this contest, once signed in.',
              },
              {
                value: 'everyone',
                label: 'Anyone',
                description: 'Everyone who can see the contest, signed in or not.',
              },
            ]}
            onChange={(who) => onChange((current) => setWho(current, who as Who))}
          />
        </FieldBox>
        <FieldBox name={`${leaderboard.key}.audience.rows`}>
          <RadioGroup
            label="How many rows do they see?"
            value={leaderboard.rows}
            disabled={disabled || leaderboard.who === 'organisers'}
            description={
              leaderboard.who === 'organisers'
                ? 'Organisers always see every row, so this matters once contestants can see it.'
                : undefined
            }
            error={messagesFor(`${leaderboard.key}.audience.rows`, refused)[0]}
            options={[
              {
                value: 'all',
                label: 'Every row',
                description: "Every contestant's row, ranked.",
              },
              {
                value: 'own',
                label: 'Only their own row',
                description:
                  'Each contestant sees their row and no place, like a grade.',
                disabled: leaderboard.who === 'everyone',
                reason:
                  'Someone who is not signed in has no row. Choose Contestants to use this.',
              },
              {
                value: 'top',
                label: 'The top rows',
                description:
                  'Rows tied with the last stay, and each contestant also sees their own row.',
                beside: (
                  <TextInput
                    label="How many"
                    value={leaderboard.top}
                    inputMode="decimal"
                    width="xs"
                    disabled={disabled || leaderboard.who === 'organisers'}
                    onChange={(top) => onChange((current) => ({ ...current, top }))}
                  />
                ),
              },
            ]}
            onChange={(rows) =>
              onChange((current) => ({ ...current, rows: rows as RowsKind }))
            }
          />
        </FieldBox>
      </div>
      <div className={classes.sentence}>
        <BodyText>
          {audienceSentence(leaderboard.who, leaderboard.rows, leaderboard.top)}
        </BodyText>
      </div>
    </>
  );
}

function RankingFields({
  leaderboard,
  names,
  refused,
  disabled,
  onChange,
}: LeaderboardFieldsProps & { names: Choice[] }) {
  return (
    <CardPart
      title="Ranking"
      line="Rows are ordered by the first; when two rows tie on it, the next decides, and so on."
    >
      <FieldBox name={`${leaderboard.key}.sort`}>
        <FieldMessages messages={messagesFor(`${leaderboard.key}.sort`, refused)} />
        {leaderboard.sort.map((item, index) => (
          <SortRow
            key={`${item.name}:${String(index)}`}
            item={item}
            index={index}
            names={names.filter(
              (name) =>
                name.value === item.name ||
                !leaderboard.sort.some((other) => other.name === name.value),
            )}
            disabled={disabled}
            onChange={(sort) =>
              onChange((current) => ({
                ...current,
                sort: current.sort.map((entry, atIndex) =>
                  atIndex === index ? sort : entry,
                ),
              }))
            }
            onRemove={() =>
              onChange((current) => ({
                ...current,
                sort: current.sort.filter((_, atIndex) => atIndex !== index),
              }))
            }
          />
        ))}
        {!disabled && (
          <Button
            variant="secondary"
            disabled={names.length === 0}
            onClick={() =>
              onChange((current) => {
                const name = nextColumn(current.columns, current.sort);
                if (name === null) return current;
                return { ...current, sort: [...current.sort, { name, way: 'desc' }] };
              })
            }
          >
            {leaderboard.sort.length === 0 ? 'Rank by' : 'Add a tie-break'}
          </Button>
        )}
      </FieldBox>
    </CardPart>
  );
}

function DisplayFields({
  leaderboard,
  names,
  kinds,
  refused,
  disabled,
  onChange,
}: LeaderboardFieldsProps & {
  names: Choice[];
  /** What each column gives, by its name. */
  kinds: Readonly<Record<string, string>> | undefined;
}) {
  return (
    <CardPart title="Shown on the leaderboard">
      <FieldBox name={`${leaderboard.key}.display`}>
        <FieldMessages messages={messagesFor(`${leaderboard.key}.display`, refused)} />
        {leaderboard.display.map((item, index) => (
          <DisplayRow
            key={`${item.name}:${String(index)}`}
            item={item}
            names={names}
            kind={kinds?.[item.name]}
            disabled={disabled}
            onChange={(display) =>
              onChange((current) => ({
                ...current,
                display: current.display.map((entry, atIndex) =>
                  atIndex === index ? display : entry,
                ),
              }))
            }
            onRemove={() =>
              onChange((current) => ({
                ...current,
                display: current.display.filter((_, atIndex) => atIndex !== index),
              }))
            }
          />
        ))}
        {!disabled && (
          <Button
            variant="secondary"
            disabled={names.length === 0}
            onClick={() =>
              onChange((current) => {
                const name = nextColumn(current.columns, current.display);
                if (name === null) return current;
                return {
                  ...current,
                  display: [...current.display, { name, decimals: '' }],
                };
              })
            }
          >
            Add a column to show
          </Button>
        )}
      </FieldBox>
    </CardPart>
  );
}

function SortRow({
  index,
  item,
  names,
  disabled,
  onChange,
  onRemove,
}: {
  index: number;
  item: SortDraft;
  names: Choice[];
  disabled: boolean;
  onChange: (item: SortDraft) => void;
  onRemove: () => void;
}) {
  return (
    <div className={classes.row}>
      <span>{index === 0 ? 'Rank by' : 'then'}</span>
      <Select
        label={`Rank by, ${String(index + 1)}${index === 0 ? 'st' : index === 1 ? 'nd' : index === 2 ? 'rd' : 'th'}`}
        width="md"
        labelHidden
        value={item.name}
        options={names}
        disabled={disabled}
        onChange={(name) => onChange({ ...item, name })}
      />
      <Select
        label={`Order of ${item.name}`}
        labelHidden
        width="sm"
        value={item.way}
        options={WAYS}
        disabled={disabled}
        onChange={(way) => onChange({ ...item, way: way === 'asc' ? 'asc' : 'desc' })}
      />
      {!disabled && (
        <IconButton
          sign="✕"
          label={`Remove ranking ${String(index + 1)}`}
          disabled={disabled}
          onClick={onRemove}
        />
      )}
    </div>
  );
}

function DisplayRow({
  item,
  names,
  kind,
  disabled,
  onChange,
  onRemove,
}: {
  item: ShowDraft;
  names: Choice[];
  kind: string | null | undefined;
  disabled: boolean;
  onChange: (item: ShowDraft) => void;
  onRemove: () => void;
}) {
  return (
    <div className={classes.row}>
      <Select
        label={`Shown column ${item.name}`}
        width="md"
        labelHidden
        value={item.name}
        options={names}
        disabled={disabled}
        onChange={(name) => onChange({ ...item, name })}
      />
      {kind !== 'text' && kind !== 'submission' && (
        <>
          <span>with</span>
          <TextInput
            label={`Decimals of ${item.name}`}
            labelHidden
            width="xs"
            value={item.decimals}
            inputMode="decimal"
            disabled={disabled}
            placeholder="Up to 4"
            onChange={(decimals) => onChange({ ...item, decimals })}
          />
          <span>decimals</span>
        </>
      )}
      {kind === 'text' && <BodyText tone="secondary">shown as text</BodyText>}
      {!disabled && (
        <IconButton
          sign="✕"
          label={`Stop showing ${item.name}`}
          disabled={disabled}
          onClick={onRemove}
        />
      )}
    </div>
  );
}

function Preview({
  org,
  contest,
  leaderboard,
  contestants,
  disabled,
}: {
  org: string;
  contest: string;
  leaderboard: LeaderboardDraft;
  contestants: { id: string; display_name: string }[];
  disabled: boolean;
}) {
  const [contestant, setContestant] = useState('');
  const asked = contestant !== '' && leaderboard.who !== 'organisers';
  const preview = $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/leaderboards/{leaderboard}',
    { params: { path: { org, contest, leaderboard: leaderboard.key } } },
    {
      enabled: asked && leaderboard.saved,
      retry: false,
      // Read again once a save has changed it.
      staleTime: 0,
    },
  );
  const options = contestants.map((item) => ({
    value: item.id,
    label: item.display_name === '' ? item.id : item.display_name,
  }));
  return (
    <FieldBox name={`${leaderboard.key}.preview`}>
      <Select
        label="See it as"
        width="lg"
        value={contestant}
        options={options}
        placeholder="A contestant"
        disabled={disabled || options.length === 0}
        description={
          options.length === 0
            ? 'Nobody has registered, so there is no row to preview.'
            : undefined
        }
        onChange={setContestant}
      />
      {leaderboard.who === 'organisers' && contestant !== '' && (
        <BodyText>Contestants do not see this leaderboard.</BodyText>
      )}
      {asked && !leaderboard.saved && (
        <BodyText>Save the leaderboard to preview it.</BodyText>
      )}
      {asked && preview.isError && (
        <ErrorBlock
          error={preview.error}
          compact
          heading="Couldn’t read the leaderboard"
          onRetry={() => void preview.refetch()}
        />
      )}
      {asked && preview.data !== undefined && (
        <>
          <BodyText tone="secondary">
            The columns and the ranking are as last saved. Save to see your changes.
            Results the freeze or a task hides from contestants are not hidden here.
          </BodyText>
          <LeaderboardTable
            leaderboard={{
              ...preview.data,
              rows: previewRows(
                preview.data.rows,
                contestant,
                leaderboard.rows,
                Number(leaderboard.top),
              ),
            }}
          />
        </>
      )}
    </FieldBox>
  );
}
