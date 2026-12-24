import { useState } from 'react';
import { $api } from '@/api/query';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { formulaValue } from '../../formula/tree';
import { BLOCKS_UNLOADED } from '../../formula/catalogue';
import {
  CHECKING,
  due,
  saveBlocker,
  useFormulaChecks,
  type FormulaAnswer,
  type FormulaPlace,
} from '../../formula/check';
import type { ContestFormProps } from '../../shared/ContestForm';
import { useOpenedField } from '../../shared/opened-field';
import { viewFilePath } from '../../shared/contest-places';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { PageLink } from '@/ui/PageLink';
import { usePlaceMay } from '../../shared/may';
import shared from '../../shared/organise.module.css';
import classes from './leaderboards.module.css';
import {
  blankLeaderboard,
  commit,
  readLeaderboards,
  taskIds,
  writeFreeze,
  writeLeaderboards,
  type LeaderboardDraft,
  type ColumnDraft,
  type LeaderboardsAndFreeze,
} from './model';
import { useTasksRead } from './use-tasks-read';
import { FreezeFields } from './FreezeFields';
import { LeaderboardCard } from './LeaderboardCard';

/**
 * The contest's leaderboards and its freeze, edited on the leaderboards page
 * and saved with the contest's settings. A refusal's path marks the field
 * it names.
 */

type Props = ContestFormProps & { org: string; contest: string };

/**
 * What each leaderboard's columns give, as the server's latest checks say,
 * by the leaderboard's key and the column's name.
 */
function kindsOf(
  leaderboards: readonly LeaderboardDraft[],
  answers: ReadonlyMap<string, FormulaAnswer>,
): Record<string, Record<string, string>> {
  const kinds: Record<string, Record<string, string>> = {};
  for (const leaderboard of leaderboards) {
    const found: Record<string, string> = {};
    for (const column of leaderboard.columns)
      Object.assign(found, answers.get(column.key)?.kinds ?? {});
    kinds[leaderboard.key] = found;
  }
  return kinds;
}

export function LeaderboardsForm(props: Props) {
  const [loaded] = useState(() => readLeaderboards(props.values, props.formulas));
  if (loaded === null) {
    return (
      <div role="alert">
        <BodyText>
          The leaderboards cannot be read, so they cannot be changed here.
        </BodyText>
        <BodyText tone="secondary">
          Fix them as text in{' '}
          <PageLink to={viewFilePath(props.org, props.contest)}>
            the stored settings
          </PageLink>
          .
        </BodyText>
      </div>
    );
  }
  return <LeaderboardsFields {...props} loaded={loaded} />;
}

function LeaderboardsFields({
  org,
  contest,
  values,
  loaded,
  busy,
  asking,
  saved,
  onSave,
  refused,
}: Props & { loaded: LeaderboardsAndFreeze }) {
  const manager = usePlaceMay({ kind: 'contest', org, contest }).manage;
  const [draft, setDraft] = useState(loaded);
  // Once a save of this draft went through, leaving loses nothing, even
  // before the file is read back.
  const [sent, setSent] = useState<typeof draft | null>(null);
  const unsaved =
    JSON.stringify(draft) !== JSON.stringify(loaded) && !(saved && sent === draft);
  const [tasks] = useState(() => taskIds(values));
  const blocks = $api.useQuery('get', '/api/v1/blocks');
  const tasksRead = useTasksRead(org, contest, tasks);
  // Formulas are read once the blocks and what every task gives are in.
  const catalogue = tasksRead === null ? null : (blocks.data ?? null);
  const contestants = $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/organise/contestants',
    { params: { path: { org, contest } } },
  );
  // Each column's line is checked by the server among every leaderboard's
  // columns as they stand.
  const leaderboardsNow = Object.fromEntries(
    draft.leaderboards
      .filter((leaderboard) => leaderboard.key !== '')
      .map((leaderboard) => [
        leaderboard.key,
        Object.fromEntries(
          leaderboard.columns.map((column) => [column.name, formulaValue(column.tree)]),
        ),
      ]),
  );
  // A line's place holds the other columns' trees; its own the server takes
  // from the line, so its tree is left out and taking it moves no place.
  const placeOf = (
    leaderboard: LeaderboardDraft,
    column: ColumnDraft,
  ): FormulaPlace | null =>
    catalogue === null || tasksRead === null
      ? null
      : {
          where: 'leaderboard',
          leaderboard: {
            leaderboard: leaderboard.key,
            column: column.name,
            leaderboards:
              leaderboard.key === ''
                ? leaderboardsNow
                : {
                    ...leaderboardsNow,
                    [leaderboard.key]: {
                      ...leaderboardsNow[leaderboard.key],
                      [column.name]: null,
                    },
                  },
            tasks,
            task_values: tasksRead.trees,
          },
        };
  const { latest: answers, now } = useFormulaChecks(
    draft.leaderboards.flatMap((leaderboard) =>
      leaderboard.columns.map((column) => ({
        key: column.key,
        text: column.text,
        place: placeOf(leaderboard, column),
      })),
    ),
  );
  // An edited line saves the tree of the server's answer for it at its
  // place as it stands, and takes it again once the place changes.
  const taking = draft.leaderboards.flatMap((leaderboard) =>
    leaderboard.columns.flatMap((column) => {
      const answer = due(column, now.get(column.key));
      return answer === null ? [] : [[column.key, answer] as const];
    }),
  );
  // Taken as the page renders, as each answer takes the column's line once.
  if (taking.length > 0) setDraft(commit(draft, new Map(taking)));
  const kinds = kindsOf(draft.leaderboards, answers);
  const blockers = draft.leaderboards.flatMap((leaderboard) =>
    leaderboard.columns.flatMap((column) => {
      const blocker = saveBlocker(
        `The column “${column.name}” of “${leaderboard.title === '' ? leaderboard.key : leaderboard.title}”`,
        column,
        column.tree,
        placeOf(leaderboard, column),
        now.get(column.key),
      );
      return blocker === null ? [] : [blocker];
    }),
  );
  useOpenedField(true);
  const disabled = !manager || busy || asking;
  const save = () => {
    if (catalogue === null || blockers.length > 0) return;
    setSent(draft);
    onSave((fresh) => {
      writeLeaderboards(fresh, loaded, draft);
      writeFreeze(fresh, loaded, draft);
    });
  };
  const edit = (
    id: string,
    change: (leaderboard: LeaderboardDraft) => LeaderboardDraft,
  ) =>
    setDraft((current) => ({
      ...current,
      leaderboards: current.leaderboards.map((leaderboard) =>
        leaderboard.id === id ? change(leaderboard) : leaderboard,
      ),
    }));
  return (
    <form
      aria-label="Leaderboards"
      className={shared.stack}
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      {blocks.isError && <BodyText>{BLOCKS_UNLOADED}</BodyText>}
      <UncheckedTasks tasks={tasks.filter((task) => tasksRead?.gives[task] === null)} />
      {draft.leaderboards.map((leaderboard) => (
        <LeaderboardCard
          key={leaderboard.id}
          org={org}
          contest={contest}
          leaderboard={leaderboard}
          leaderboards={draft.leaderboards}
          tasks={tasks}
          tasksRead={tasksRead}
          catalogue={catalogue}
          answers={answers}
          checks={now}
          kinds={kinds}
          contestants={contestants.data ?? []}
          refused={refused}
          disabled={disabled}
          onChange={(change) => edit(leaderboard.id, change)}
          onRemove={() =>
            setDraft((current) => ({
              ...current,
              leaderboards: current.leaderboards.filter(
                (item) => item.id !== leaderboard.id,
              ),
            }))
          }
        />
      ))}
      <div className={classes.ownWidth}>
        {!disabled && (
          <Button
            variant="secondary"
            onClick={() =>
              setDraft((current) => ({
                ...current,
                leaderboards: [
                  ...current.leaderboards,
                  blankLeaderboard([
                    ...tasks,
                    ...current.leaderboards.map((leaderboard) => leaderboard.key),
                    ...current.leaderboards.flatMap((leaderboard) =>
                      leaderboard.columns.map((column) => column.name),
                    ),
                  ]),
                ],
              }))
            }
          >
            Add a leaderboard
          </Button>
        )}
      </div>
      {/* A freeze set with no leaderboard left stays shown, so it can be turned off. */}
      {(draft.leaderboards.length > 0 || draft.freeze.on) && (
        <FreezeFields
          freeze={draft.freeze}
          end={values['end']}
          refused={refused}
          disabled={disabled}
          locked={loaded.freeze.locked}
          onChange={(freeze) => setDraft((current) => ({ ...current, freeze }))}
        />
      )}
      {manager && !asking && (
        <SaveLeaderboards ready={catalogue !== null} busy={busy} blockers={blockers} />
      )}
      <LeaveGuard dirty={unsaved} what="Your changes to the leaderboards" />
    </form>
  );
}

/** The tasks whose requests could not be read, which nothing here can check. */
function UncheckedTasks({ tasks }: { tasks: string[] }) {
  if (tasks.length === 0) return null;
  return (
    <BodyText tone="secondary">
      {`The requests of ${tasks.join(', ')} could not be read, so what a leaderboard reads of ${tasks.length === 1 ? 'it' : 'them'} is not checked here.`}
    </BodyText>
  );
}

function SaveLeaderboards({
  ready,
  busy,
  blockers,
}: {
  ready: boolean;
  busy: boolean;
  /** Why a save must wait, for each line it waits for. */
  blockers: string[];
}) {
  const problems = [...new Set(blockers.filter((blocker) => blocker !== CHECKING))];
  return (
    <div className={classes.ownWidth}>
      <Button type="submit" disabled={!ready || blockers.length > 0} loading={busy}>
        Save
      </Button>
      {problems.length > 0 && (
        <BodyText tone="secondary">Fix before saving: {problems.join(' ')}</BodyText>
      )}
      {blockers.includes(CHECKING) && <BodyText tone="secondary">{CHECKING}</BodyText>}
    </div>
  );
}
