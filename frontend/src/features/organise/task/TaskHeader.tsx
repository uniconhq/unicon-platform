import { Fragment, useEffect, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import type { CheckRun, Missing, TaskState } from '@/api/schema';
import type { FileChange } from '@/api/types';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { HubCard } from '@/ui/HubCard';
import { Chip } from '@/ui/Chip';
import { LogText } from '@/ui/LogText';
import { Loaded } from '@/ui/feedback/Loaded';
import { StatusBadge } from '@/ui/StatusBadge';
import { keyLine, runTitle } from '@/ui/scored/scored-text';
import { Group } from '@/ui/layout';
import { taskSectionPath } from '@/lib/sections';
import { formatExact } from '@/lib/exact';
import { formatDateTime } from '@/lib/time';
import { DefinitionErrors } from '../shared/DefinitionErrors';
import { TaskInContest } from './entry/TaskEntry';
import { taskParams, type TaskPlace } from '../shared/place';
import { usePlaceMay } from '../shared/may';
import { preparationQuery } from './preparation';
import { PackagesRefused } from './TaskSaveAnswer';
import type { TaskSave } from './use-task-save';
import { taskPlaceOf } from './places';
import { publishedLine, savedBy } from './published';
import { Checklist, StatusBox, Summary, type Check } from '../shared/Status';
import classes from './task.module.css';

const TASK = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}';

/** A check's run by its row and what it is given: "Run 2 · 1.in · 1.ans". */
function runName(run: CheckRun, at: number): string {
  const given = keyLine(run.key);
  const title = runTitle({ place: at + 1 });
  return given === '' ? title : `${title} · ${given}`;
}

/** A failed check's run: its numbers, and its outcomes as badges. */
function CheckRunParts({ run }: { run: CheckRun }) {
  const parts: [string, ReactNode][] = [
    ...Object.entries(run.reports).map(([name, number]): [string, ReactNode] => [
      name,
      `${name} ${formatExact(number)}`,
    ]),
    ...Object.entries(run.outcomes).map(([name, outcome]): [string, ReactNode] => [
      name,
      <>
        {name} <StatusBadge outcome={outcome} />
      </>,
    ]),
  ];
  return parts.map(([name, shown], at) => (
    <Fragment key={name}>
      {at > 0 && ' · '}
      {shown}
    </Fragment>
  ));
}

/** Only a draft without problems waits for packages, and only a manager may read how they do. */
function usePreparation(place: TaskPlace, state: TaskState) {
  const { manage } = usePlaceMay(place);
  const waits = manage && state.draft && state.errors.length === 0;
  const { data, isLoading } = useQuery({
    ...preparationQuery(place),
    enabled: waits,
  });
  return { preparation: waits ? data : undefined, reading: isLoading };
}

/** Where the task's files stand, in a word beside its name. */
function StateChip({ place, state }: { place: TaskPlace; state: TaskState }) {
  const { preparation } = usePreparation(place, state);
  if (state.draft && state.errors.length > 0) {
    return <Chip tone="warn">Last save has problems</Chip>;
  }
  if (preparation?.status === 'preparing') return <Chip>Preparing</Chip>;
  if (state.latest === null) return <Chip>Not published</Chip>;
  if (state.latest.check === 'checking') return <Chip>Checking</Chip>;
  if (state.latest.check === 'refused') return <Chip tone="warn">Refused</Chip>;
  if (state.latest.check === 'unchecked') return <Chip>Never checked</Chip>;
  if (state.draft) return <Chip>Draft, not published</Chip>;
  return <Chip tone="live">Published</Chip>;
}

/** Each part the server says the task lacks, going to where it is fixed. */
function checksOf(place: TaskPlace, missing: Missing[]): Check[] {
  const placeOf = taskPlaceOf(place.org, place.contest, place.task);
  return missing.map((part) => ({
    key: part.part,
    ok: false,
    text: part.text,
    to: placeOf(part.part === 'task' ? [] : [part.part]).to,
  }));
}

/**
 * What a save left the task with, and what to do next: a save with problems,
 * each linked to where it is fixed; or a draft kept back, with Publish it.
 */
function NextStep({
  place,
  state,
  saving,
  manager,
}: {
  place: TaskPlace;
  state: TaskState;
  saving: TaskSave;
  manager: boolean;
}) {
  const { preparation, reading } = usePreparation(place, state);
  const queryClient = useQueryClient();
  const { org, contest, task } = place;
  // Ready, they were published with. The request is left as the form read it.
  const ready = preparation?.status === 'ready' ? preparation.id : null;
  useEffect(() => {
    if (ready === null) return;
    for (const path of [TASK, `${TASK}/history`, `${TASK}/publications`])
      void queryClient.invalidateQueries({
        queryKey: ['get', path, { params: { path: { org, contest, task } } }],
      });
  }, [ready, queryClient, org, contest, task]);

  // Its packages ready, the draft publishes on its own.
  if (!state.draft || saving.state.stage === 'preparing') return null;
  if (state.errors.length > 0) {
    return (
      <>
        <BodyText>
          The last save has problems, so it was kept as a draft
          {state.latest === null ? '' : ' and contestants are graded as before'}. Fix
          each where it says, then save:
        </BodyText>
        <DefinitionErrors
          errors={state.errors}
          placeOf={taskPlaceOf(place.org, place.contest, place.task)}
        />
      </>
    );
  }
  if (reading) return null;
  if (preparation?.status === 'preparing')
    return (
      <BodyText>
        The last save’s packages are being prepared. It is published once they are
        ready.
      </BodyText>
    );
  return (
    <>
      {preparation?.status === 'refused' && (
        <PackagesRefused
          place={place}
          said="The last save’s packages could not be prepared"
          {...preparation}
        />
      )}
      <Group gap="6px 10px">
        <BodyText>
          {state.latest === null
            ? 'The task is saved and has no problems, but it is not published yet.'
            : 'The last save was kept as a draft, so contestants are graded as before.'}
        </BodyText>
        {manager && (
          <Button
            size="xs"
            loading={saving.busy}
            onClick={() => void saving.send({ planned: [] })}
          >
            Publish it
          </Button>
        )}
      </Group>
    </>
  );
}

/** Where the task's files stand, and when they were last saved, by whom. */
export function TaskStateLine({ place }: { place: TaskPlace }) {
  const path = taskParams(place);
  const state = $api.useQuery('get', TASK, { params: { path } }).data;
  const last = $api.useQuery('get', `${TASK}/history`, { params: { path } }).data?.[0];
  if (state === undefined) return null;
  return (
    <>
      <StateChip place={place} state={state} />
      {last !== undefined && (
        <BodyText tone="secondary">
          Last saved {formatDateTime(last.at)}
          {last.author === null ? '' : ` by ${last.author}`}
        </BodyText>
      )}
    </>
  );
}

/**
 * Under a task's title: a box with what the server says the task lacks,
 * each going to where it is fixed, and what to do next when a save is
 * stuck; then its facts at a glance.
 */
export function TaskStanding({
  place,
  saving,
  manager,
}: {
  place: TaskPlace;
  saving: TaskSave;
  manager: boolean;
}) {
  const path = taskParams(place);
  const state = queryView($api.useQuery('get', TASK, { params: { path } }));
  const history = $api.useQuery('get', `${TASK}/history`, { params: { path } });
  const changes: FileChange[] | undefined = history.data;

  return (
    <Loaded view={state} rows={2}>
      {(task) => {
        const toolchains = Object.entries(task.toolchains);
        return (
          <div className={classes.standing} aria-label="Where the task stands">
            <StatusBox>
              {task.missing.length > 0 ? (
                <Checklist
                  label="Before it is ready"
                  checks={checksOf(place, task.missing)}
                />
              ) : (
                <BodyText>Nothing is missing.</BodyText>
              )}
              {(task.latest?.failed_checks ?? []).length > 0 && (
                <ul aria-label="Failed checks">
                  {(task.latest?.failed_checks ?? []).map((check) => (
                    <li key={check.index}>
                      Check {String(check.index)}
                      <ul>
                        {check.failing.map((sentence) => (
                          <li key={sentence}>{sentence}</li>
                        ))}
                        {check.runs.map((run, at) => (
                          <li key={run.id}>
                            {runName(run, at)}: <CheckRunParts run={run} />
                            {run.state !== null && (
                              <>
                                {' '}
                                <StatusBadge status={run.state} />
                              </>
                            )}
                          </li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ul>
              )}
              {(task.latest?.failed_programs ?? []).length > 0 && (
                <ul aria-label="Programs that do not compile">
                  {(task.latest?.failed_programs ?? []).map(({ name, files, log }) => (
                    <li key={name}>
                      {name} does not compile ({files.join(', ')})
                      {log !== '' && (
                        <LogText title={`Compiler log of ${name}`} text={log} />
                      )}
                    </li>
                  ))}
                </ul>
              )}
              <BodyText>
                {publishedLine(
                  task.latest,
                  task.latest === null ? null : savedBy(task.latest, changes),
                )}
              </BodyText>
              <NextStep place={place} state={task} saving={saving} manager={manager} />
            </StatusBox>
            <HubCard
              title="Settings"
              to={taskSectionPath(place.org, place.contest, place.task, 'settings')}
            >
              <Summary
                label="The settings"
                items={[
                  {
                    term: 'Timeline',
                    value: (
                      <TaskInContest
                        org={place.org}
                        contest={place.contest}
                        task={place.task}
                        readOnly
                      />
                    ),
                  },
                  {
                    term: 'Results',
                    value: task.results.released ? 'Released' : 'Not released',
                  },
                  ...(toolchains.length === 0
                    ? []
                    : [
                        {
                          term: 'Toolchains',
                          value: toolchains.map(([language, toolchain]) => (
                            <div key={language}>
                              {toolchain.name}: {toolchain.tool} (
                              {toolchain.version === null
                                ? 'newest when first prepared'
                                : `named ${toolchain.version}`}
                              )
                            </div>
                          )),
                        },
                      ]),
                ]}
              />
            </HubCard>
          </div>
        );
      }}
    </Loaded>
  );
}
