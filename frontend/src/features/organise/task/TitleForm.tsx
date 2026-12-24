import { useState } from 'react';
import type { TaskRequest } from '@/api/schema';
import { queryView } from '@/api/query';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { UnsavedNote } from '@/ui/UnsavedNote';
import { Button } from '@/ui/Button';
import { TextInput } from '@/ui/TextInput';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import { useFocusKept } from '@/lib/use-focus-kept';
import { FieldBox } from '../shared/FieldBox';
import { useOpenedField } from '../shared/opened-field';
import { usePlaceMay } from '../shared/may';
import { readTask, writeTask } from './task-values';
import { copyOf } from '../shared/values';
import { taskRequestQuery, type TaskPlace } from '../shared/place';
import { useEditedText } from './use-edited-text';
import { useOwnRead } from '../shared/use-own-read';
import { useTaskSave, writtenBy, type TaskSave } from './use-task-save';
import { TaskSaveAnswer } from './TaskSaveAnswer';
import shared from '../shared/organise.module.css';

const titleOf = ({ request }: Pick<TaskRequest, 'request'>) =>
  readTask(request, []).name;

/** The title the last save wrote, or null when none has. */
function titleWritten({ state }: TaskSave): string | null {
  const request = writtenBy(state)?.request;
  return request ? titleOf(request) : null;
}

function Form({
  request,
  admin,
  saving,
}: {
  request: TaskRequest;
  admin: boolean;
  saving: TaskSave;
}) {
  const {
    base,
    text: name,
    setText: setName,
    changed,
  } = useEditedText(request, titleOf, titleWritten(saving));
  useOpenedField(true);
  const asking = saving.state.stage === 'asking';
  const locked = saving.busy || asking;
  const keepFocus = useFocusKept(locked);
  return (
    <form
      className={shared.form}
      aria-label="Title"
      onFocus={keepFocus}
      onSubmit={(event) => {
        event.preventDefault();
        const { request: stored, token } = base;
        const fresh = copyOf(stored);
        const read = readTask(stored, []);
        writeTask(fresh, read, { ...read, name }, { admin });
        void saving.send({
          request: { request: fresh, read: stored, token },
          planned: [],
        });
      }}
    >
      <FieldBox name="name">
        <TextInput
          label="Title"
          value={name}
          onChange={setName}
          description="What contestants see the task called, on its pages and in the contest."
          disabled={!admin || locked}
        />
      </FieldBox>
      {admin && (
        <Group gap="xs">
          <Button
            type="submit"
            loading={saving.busy}
            disabled={!changed || asking || name.trim() === ''}
          >
            Save title
          </Button>
          {changed && <UnsavedNote />}
        </Group>
      )}
      <LeaveGuard dirty={changed} what="Your changes to the title" />
    </form>
  );
}

/**
 * The task's title, what contestants see it called: the one setting not on the
 * task's page, since it is the admin's and changes nothing of how the task
 * grades. Saving it is a save of the task, answered as any other.
 */
export function TitleForm({ place }: { place: TaskPlace }) {
  const admin = usePlaceMay(place).edit_admin_settings;
  const request = useOwnRead(taskRequestQuery(place));
  const saving = useTaskSave(place);
  /** How many times theirs was taken in place of what was typed here. */
  const [taken, setTaken] = useState(0);
  return (
    <Loaded view={queryView(request)} rows={2}>
      {(read) => (
        <div>
          <Form key={taken} request={read} admin={admin} saving={saving} />
          <TaskSaveAnswer
            saving={saving}
            onDiscard={() => {
              saving.drop();
              void request.refetch().then(({ isSuccess }) => {
                if (isSuccess) setTaken((before) => before + 1);
              });
            }}
          />
        </div>
      )}
    </Loaded>
  );
}
