import { useState } from 'react';
import { queryView } from '@/api/query';
import { UnsavedNote } from '@/ui/UnsavedNote';
import { Button } from '@/ui/Button';
import { TextInput } from '@/ui/TextInput';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import { FieldBox } from '../contest/ContestFile';
import { useOpenedField } from '../contest/opened';
import { SaveOutcome } from '../files/SaveOutcome';
import { usePlaceMay } from '../may';
import { readTask, writeTask } from '../forms/task-values';
import { copyOf, type Values } from '../forms/values';
import { taskRequestQuery, type TaskPlace } from '../files/place';
import { useOwnRead } from '../forms/settings-hooks';
import { useTaskSave, type TaskSave } from './build-save';
import { taskPlaceOf } from './places';
import shared from '../organise.module.css';

function Form({
  stored,
  token,
  admin,
  saving,
}: {
  stored: Values;
  token: string;
  admin: boolean;
  saving: TaskSave;
}) {
  const [read] = useState(() => readTask(stored, []));
  const [name, setName] = useState(read.name);
  useOpenedField(true);
  const busy = saving.state.stage !== 'idle';
  const asking =
    saving.outcome?.kind === 'refused' &&
    saving.outcome.error.code === 'confirmation_required';
  const changed = name !== read.name;
  return (
    <form
      className={shared.form}
      aria-label="Title"
      onSubmit={(event) => {
        event.preventDefault();
        const fresh = copyOf(stored);
        writeTask(fresh, read, { ...read, name }, { admin });
        void saving.save({ request: { request: fresh, token }, planned: [] });
      }}
    >
      <FieldBox name="name">
        <TextInput
          label="Title"
          value={name}
          onChange={setName}
          description="What entrants see the task called, on its pages and in the contest."
          disabled={!admin || asking}
        />
      </FieldBox>
      {admin && (
        <Group gap="xs">
          <Button
            type="submit"
            loading={busy}
            disabled={!changed || asking || name.trim() === ''}
          >
            Save title
          </Button>
          {changed && <UnsavedNote />}
        </Group>
      )}
    </form>
  );
}

/**
 * The task's title, what entrants see it called: the one setting not on the
 * task's page, since it is the admin's and changes nothing of how the task
 * grades. Saving it is a save of the task, answered as any other.
 */
export function TitleForm({ place }: { place: TaskPlace }) {
  const admin = usePlaceMay(place).edit_admin_settings;
  const request = useOwnRead(taskRequestQuery(place));
  const saving = useTaskSave(place, () => undefined);
  return (
    <Loaded view={queryView(request)} rows={2}>
      {(read) => (
        <div>
          <Form
            key={read.token}
            stored={read.request}
            token={read.token}
            admin={admin}
            saving={saving}
          />
          {saving.outcome !== null && (
            <SaveOutcome
              outcome={saving.outcome}
              placeOf={taskPlaceOf(place.org, place.contest, place.task)}
              onConfirm={(body, asked) => saving.again(body, { confirm: true, asked })}
              onKeepAsDraft={(body) => saving.again(body, { keep_as_draft: true })}
              onCancel={saving.forget}
              onReload={() => {
                saving.forget();
                void request.refetch();
              }}
            />
          )}
        </div>
      )}
    </Loaded>
  );
}
