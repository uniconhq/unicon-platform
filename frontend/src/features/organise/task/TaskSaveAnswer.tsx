import type { ApiError } from '@/api/problem';
import { $api } from '@/api/query';
import type { DefinitionError, Draft, Published } from '@/api/schema';
import { formatSize } from '@/lib/size';
import { BodyText } from '@/ui/BodyText';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { lastPart } from '@/lib/last-part';
import { DefinitionErrors, type PlaceOf } from '../shared/DefinitionErrors';
import { definitionErrorsOf } from '../shared/refusals';
import { Effect, Notes, SaveAnswer } from '../shared/SaveAnswer';
import { taskParams, type TaskPlace } from '../shared/place';
import type { MovedFile } from '../shared/use-save';
import { FilesMerge } from './files/FilesMerge';
import { resolvedChanges, type PlannedChange } from './files/planned';
import { fileLabel, taskPlaceOf } from './places';
import type { TaskSave, Unprepared } from './use-task-save';
import shared from '../shared/organise.module.css';

/**
 * The refusals of an upload itself, said on their own rather than as a
 * save's: an upload the server would not take for this path, one whose bytes
 * it has not got, and one that did not go through.
 */
const UPLOAD_REFUSED = new Set(['invalid_inputs', 'upload_not_ready', 'upload_failed']);

export function Refused({ error }: { error: ApiError }) {
  return (
    <div className={shared.panel} role="alert">
      <ErrorBlock error={error} compact heading="Couldn’t upload" />
    </div>
  );
}

/** What a save does to a file, in words: "answer.txt, 12 B", or "Taken out". */
function mineOf(change: PlannedChange): string {
  if ('remove' in change) return 'Taken out';
  if ('text' in change) return 'Your text';
  const size = 'source' in change ? change.source.size : change.size;
  return `${lastPart(change.path)}, ${formatSize(size)}`;
}

function PublishedAs({ result }: { result: Published }) {
  return (
    <>
      <BodyText>Saved and published as publication {result.number}.</BodyText>
      {result.check === 'checking' && (
        <BodyText>Its checks are still running.</BodyText>
      )}
      {result.check === 'unchecked' && (
        <BodyText>
          This publication was never checked. The next save checks it.
        </BodyText>
      )}
      <Effect effect={result.effect} />
      <Notes label="About the task as published:" notes={result.notes} />
    </>
  );
}

/** That a save was kept as a draft, and what the task grades with meanwhile. */
function NotPublished({ place }: { place: TaskPlace }) {
  const { data: task } = $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}',
    { params: { path: taskParams(place) } },
  );
  return (
    <BodyText>
      Saved as a draft. Nothing was published
      {task !== undefined &&
        (task.latest === null
          ? ', so the task is not published yet'
          : ', so contestants are still graded on the last publication')}
      .
    </BodyText>
  );
}

/** Why the packages of a save could not be prepared, each leading to its field where it has one. */
export function PackagesRefused({
  place,
  said,
  reason,
  errors,
}: {
  place: TaskPlace;
  said: string;
  reason: string | null;
  errors: DefinitionError[];
}) {
  if (errors.length === 0)
    return (
      <BodyText>
        {said}: {reason ?? 'no reason was given'}
      </BodyText>
    );
  return (
    <>
      <BodyText>{said}:</BodyText>
      <DefinitionErrors
        errors={errors}
        placeOf={taskPlaceOf(place.org, place.contest, place.task)}
      />
    </>
  );
}

function NotPrepared({ place, result }: { place: TaskPlace; result: Unprepared }) {
  switch (result.unprepared) {
    case 'refused':
      return (
        <>
          <NotPublished place={place} />
          <PackagesRefused
            place={place}
            said="Its packages could not be prepared"
            {...result}
          />
        </>
      );
    case 'replaced':
      return <BodyText>A later save replaced this preparation.</BodyText>;
    case 'unread':
      return (
        <BodyText>
          Saved as a draft. Whether its packages were prepared, and it was published,
          could not be read: {result.reason}
        </BodyText>
      );
  }
}

function KeptAsDraft({
  place,
  result,
  placeOf,
}: {
  place: TaskPlace;
  result: Draft;
  placeOf: PlaceOf;
}) {
  return (
    <>
      <NotPublished place={place} />
      {result.errors.length > 0 && (
        <>
          <BodyText>What stops it from publishing:</BodyText>
          <DefinitionErrors errors={result.errors} placeOf={placeOf} />
        </>
      )}
      {result.held_back.length > 0 && (
        <>
          <BodyText>What waits in the draft until it is published:</BodyText>
          <ul className={shared.named} aria-label="Held back">
            {result.held_back.map((change) => (
              <li key={change}>{change}</li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

/**
 * What the task's last save came back with, whatever made it. Where files
 * alone stand in the way, each is kept as theirs or saved over. `titles` names
 * the workflow's inputs as the page does. `onDiscard` drops the changes made
 * here, for the form to read the task as it is now; `onResolved` hears which of
 * the files `moved` are saved over as a merged save goes.
 */
export function TaskSaveAnswer({
  saving,
  titles = new Map(),
  onDiscard,
  onResolved,
}: {
  saving: TaskSave;
  titles?: ReadonlyMap<string, string>;
  onDiscard: () => void;
  onResolved?: (moved: MovedFile[], overwrite: ReadonlySet<string>) => void;
}) {
  const { place, state } = saving;
  if (state.stage === 'refused' && UPLOAD_REFUSED.has(state.error.code))
    return <Refused error={state.error} />;
  if (state.stage === 'conflict' && state.moved.length > 0 && 'planned' in state.body) {
    const { body: attempt, moved } = state;
    const paths = moved.map(({ path }) => path);
    return (
      <FilesMerge
        place={place}
        files={attempt.planned
          .filter(({ path }) => paths.includes(path))
          .map((change) => ({
            path: change.path,
            label: fileLabel(change.path, titles),
            mine: mineOf(change),
          }))}
        onSave={(overwrite) => {
          onResolved?.(moved, overwrite);
          const planned = resolvedChanges(attempt.planned, moved, overwrite);
          if (planned.length === 0 && !attempt.request) saving.drop();
          else void saving.send({ ...attempt, planned });
        }}
        onDrop={onDiscard}
      />
    );
  }
  const placeOf = taskPlaceOf(place.org, place.contest, place.task, titles);
  return (
    <SaveAnswer
      save={saving}
      drafts
      saved={(result) =>
        'number' in result ? (
          <PublishedAs result={result} />
        ) : 'unprepared' in result ? (
          <NotPrepared place={place} result={result} />
        ) : (
          <KeptAsDraft place={place} result={result} placeOf={placeOf} />
        )
      }
      problems={(error) => (
        <DefinitionErrors errors={definitionErrorsOf(error)} placeOf={placeOf} />
      )}
      onReload={onDiscard}
    />
  );
}
