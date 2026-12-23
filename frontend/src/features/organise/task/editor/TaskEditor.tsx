import { useEffect, useLayoutEffect } from 'react';
import { toApiError } from '@/api/problem';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { PageSkeleton } from '@/ui/feedback/PageSkeleton';
import { Stack } from '@/ui/layout';
import { taskRequestQuery, type TaskPlace } from '../../shared/place';
import { useOwnRead } from '../../shared/use-own-read';
import { textAt } from '../../shared/values';
import { ChecksCard } from '../cards/ChecksCard';
import { InputsCard } from '../cards/InputsCard';
import { MachinesCard } from '../cards/MachinesCard';
import { RunsCard } from '../cards/RunsCard';
import { SubmissionsCard } from '../cards/SubmissionsCard';
import { ToolchainsCard } from '../cards/ToolchainsCard';
import { WorkflowCard } from '../cards/WorkflowCard';
import { TaskResumeUploads } from '../files/TaskUpload';
import { ScoringCard } from '../scoring/ScoringCard';
import { TaskSaveAnswer } from '../TaskSaveAnswer';
import type { TaskSave } from '../use-task-save';
import { formOf, useWorkflowForm } from '../workflow-form';
import { SaveBar } from './SaveBar';
import type { OnServer } from './task-editor';
import { useTaskEditor } from './use-task-editor';

type EditorProps = {
  place: TaskPlace;
  saving: TaskSave;
  admin: boolean;
  manager: boolean;
  onDirty: (dirty: boolean) => void;
};

/** The task's cards, once its request and its workflow's form were first read. */
export function TaskEditor(props: EditorProps) {
  const request = useOwnRead(taskRequestQuery(props.place));
  const form = useWorkflowForm(props.place, true);
  // A form that never read is pending again on each new try, when the cards
  // drawn without it may hold typing.
  if (request.isPending || !form.isFetched) return <PageSkeleton rows={8} />;
  if (request.data === undefined) {
    return (
      <ErrorBlock
        error={toApiError(request.error)}
        onRetry={() => void request.refetch()}
      />
    );
  }
  const server = {
    request: request.data,
    form: formOf(form, textAt(request.data.request, ['workflow'])),
  };
  const read = request.isSuccess && !request.isFetching && !form.isFetching;
  return <Cards {...props} first={server} server={read ? server : null} />;
}

/** Scoring and Checks show only once a saved workflow reads. */
function Cards({
  place,
  saving,
  admin,
  manager,
  onDirty,
  first,
  server,
}: EditorProps & { first: OnServer; server: OnServer | null }) {
  const editor = useTaskEditor({ place, first, server, saving, admin });
  const { base, values, workflow, titles, scoring, choices, lines, edit } = editor;
  // While a save asks before it publishes, its answer sends the cards as they
  // were asked about, so they stay so until it is answered or discarded.
  const asking = saving.state.stage === 'asking';
  const disabled = !manager || saving.busy || asking;
  const held = disabled || editor.reading;

  const dirty = lines.length > 0;
  // Before the page is drawn, so leaving it right after a save asks nothing.
  useLayoutEffect(() => onDirty(dirty), [dirty, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);

  return (
    <Stack gap="lg">
      <WorkflowCard
        form={base.form}
        value={values.workflow}
        onChange={(chosen) => edit({ workflow: chosen })}
        disabled={disabled}
      />
      <InputsCard
        workflow={workflow}
        values={values}
        onChange={edit}
        files={choices}
        disabled={held}
      />
      <RunsCard
        declared={workflow.declared}
        inputs={values.inputs}
        runs={values.runs}
        files={choices}
        disabled={held}
        onChange={(runs) => edit({ runs })}
      />
      {scoring !== null && (
        <>
          <ScoringCard
            place={place}
            values={values}
            titles={titles}
            scoring={scoring}
            disabled={disabled}
            errors={editor.errors}
            sentShow={(editor.sent ?? values).show}
            onChange={edit}
          />
          <ChecksCard
            values={values}
            declared={workflow.declared ?? []}
            words={base.form?.value_words ?? {}}
            files={choices}
            disabled={held}
            onChange={(checks) => edit({ checks })}
          />
        </>
      )}
      <ToolchainsCard
        toolchains={values.toolchains}
        errors={editor.errors}
        disabled={disabled}
        onChange={(toolchains) => edit({ toolchains })}
      />
      <SubmissionsCard
        values={values}
        limits={base.form?.limits ?? null}
        admin={admin}
        disabled={disabled}
        onChange={edit}
      />
      <MachinesCard values={values} disabled={disabled} onChange={edit} />
      {editor.unread !== null && (
        <ErrorBlock error={toApiError(editor.unread)} compact />
      )}
      {manager && <TaskResumeUploads place={place} disabled={disabled} />}
      <SaveBar
        lines={lines}
        problems={editor.problems}
        checking={scoring?.checking ?? false}
        saving={saving}
        onSave={editor.save}
        onDiscard={editor.discard}
      >
        <TaskSaveAnswer
          saving={saving}
          titles={titles}
          onDiscard={editor.reload}
          onResolved={editor.resolveFiles}
        />
      </SaveBar>
    </Stack>
  );
}
