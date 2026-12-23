import { useEffect, useLayoutEffect, useReducer, type Dispatch } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import type { DefinitionError } from '@/api/schema';
import { definitionErrorsOf } from '../../shared/refusals';
import { useReadAfterWrite, type TaskPlace } from '../../shared/place';
import { toolchainProblems } from '../../shared/toolchain-values';
import { tokenListed, tokenNow } from '../../shared/use-task-upload';
import type { MovedFile } from '../../shared/use-save';
import {
  stageFiles,
  stageUpload,
  type FileChoices,
  type StagedFile,
} from '../files/staged-files';
import type { Spot } from '../files/spots';
import { useScoring } from '../scoring/use-scoring';
import { type TaskValues } from '../task-values';
import { useChosenWorkflow } from '../use-chosen-workflow';
import { writtenBy, type TaskSave } from '../use-task-save';
import { inputTitle, readableForm } from '../workflow-form';
import { changeLines } from './changes';
import {
  attemptOf,
  opened,
  taskEditor,
  type OnServer,
  type TaskEditorEvent,
} from './task-editor';

function errorsOf(state: TaskSave['state']): DefinitionError[] {
  if (state.stage === 'refused') return definitionErrorsOf(state.error);
  return state.stage === 'saved' && 'errors' in state.result ? state.result.errors : [];
}

function cardsOf(state: TaskSave['state']): TaskValues | undefined {
  return 'body' in state && 'cards' in state.body ? state.body.cards : undefined;
}

/** Reads again the token of each file the last save wrote that a waiting file writes too. */
function useNewTokens(
  { org, contest, task }: TaskPlace,
  rewritten: string[],
  dispatch: Dispatch<TaskEditorEvent>,
) {
  useEffect(() => {
    if (rewritten.length === 0) return;
    const at = { kind: 'task' as const, org, contest, task };
    let asked = true;
    void Promise.all(
      rewritten.map(async (path) => ({ path, now: await tokenNow(at, path) })),
    )
      // Left with their old tokens, the next save asks which version to keep.
      .catch(() => [])
      .then((moved) => {
        if (asked)
          dispatch({ type: 'filesMoved', moved, overwrite: new Set(rewritten) });
      });
    // Asked again, with any path since, once the list changes.
    return () => {
      asked = false;
    };
  }, [rewritten, org, contest, task, dispatch]);
}

/**
 * The task's cards and their one save. `server` is the task as last read, or
 * null while it is being read again.
 */
export function useTaskEditor({
  place,
  first,
  server,
  saving,
  admin,
}: {
  place: TaskPlace;
  first: OnServer;
  server: OnServer | null;
  saving: TaskSave;
  admin: boolean;
}) {
  const queryClient = useQueryClient();
  const [editor, dispatch] = useReducer(taskEditor, first, opened);
  const { base, values, files } = editor;
  const { state, drop } = saving;
  const readAgain = useReadAfterWrite(place);

  const request = server?.request;
  const form = server?.form;
  useEffect(() => {
    if (request !== undefined && form !== undefined)
      dispatch({ type: 'serverMoved', server: { request, form } });
  }, [request, form]);

  const through = writtenBy(state);
  // Before the page is drawn, so it never lists as unsaved what the answer
  // beside it says is saved.
  useLayoutEffect(() => {
    if (through !== null) dispatch({ type: 'saveSucceeded', attempt: through });
  }, [through]);

  const { rewritten } = editor;
  useNewTokens(place, rewritten, dispatch);

  const chosen = values.workflow.trim();
  const workflow = useChosenWorkflow(chosen, base.form);
  const { declared } = workflow;
  const backAtSaved = chosen === (base.form?.workflow ?? '');
  if (editor.workflow !== chosen && (declared !== null || backAtSaved))
    dispatch({ type: 'workflowChosen', workflow: chosen, declared });

  // Scoring and checks are shown only once the saved workflow reads.
  const scored = readableForm(base.form) !== null;
  const scoring = useScoring(values, base.request.formulas, workflow, scored);
  if (scoring.due.size > 0) dispatch({ type: 'formulasChecked', answers: scoring.due });

  const titles = new Map(
    (declared ?? []).map((input) => [input.id, inputTitle(input)]),
  );
  const reading = editor.reading > 0 || rewritten.length > 0;
  const lines = changeLines(base.values, values, titles, files);

  /**
   * The last answer is about the save it answers, so it goes with the next
   * change, but for why packages could not be prepared, which nothing else says.
   */
  const changing = () => {
    if (state.stage === 'saved' && !('unprepared' in state.result)) drop();
  };
  const stage = (spot: Spot, read: () => Promise<StagedFile>) => {
    changing();
    dispatch({ type: 'fileReading' });
    read()
      .then((file) => dispatch({ type: 'fileStaged', spot, file }))
      .catch((error: unknown) => dispatch({ type: 'fileUnread', error }));
  };
  const choices: FileChoices = {
    place,
    files,
    choose: (spot, chosen) =>
      stage(spot, () => stageFiles(place, spot, chosen, { values, files })),
    chooseUpload: (spot, upload) =>
      stage(spot, async () =>
        stageUpload(
          place,
          spot,
          upload,
          await tokenListed(queryClient, place, upload.path),
          { values, files },
        ),
      ),
    undo: (spot) => {
      changing();
      dispatch({ type: 'fileUndone', spot });
    },
  };

  const discard = () => {
    dispatch({ type: 'discarded' });
    // What is discarded was changed since the save whose publication is awaited.
    if (state.stage !== 'preparing') drop();
  };

  return {
    base,
    values,
    workflow,
    titles,
    scoring: scored ? scoring : null,
    choices,
    lines,
    reading,
    unread: editor.unread,
    /**
     * Only what the request cannot hold holds a save back; the server answers
     * everything else as the draft's problems, on the fields they are about.
     */
    problems: [
      ...scoring.problems,
      ...toolchainProblems(values.toolchains),
      ...(reading ? ['A chosen file is still being read.'] : []),
    ],
    /** What the server said of the last save, for the fields it is about. */
    errors: errorsOf(state),
    /** The cards the last save sent, which `errors` count places in. */
    sent: cardsOf(state),
    edit: (change: Partial<TaskValues>) => {
      changing();
      dispatch({ type: 'edited', change });
    },
    save: () => void saving.send(attemptOf(editor, admin, scoring.texts)),
    discard,
    /** Someone else's version in place of what is typed. */
    reload: () => {
      discard();
      void readAgain();
    },
    resolveFiles: (moved: MovedFile[], overwrite: ReadonlySet<string>) =>
      dispatch({ type: 'filesMoved', moved, overwrite }),
  };
}
