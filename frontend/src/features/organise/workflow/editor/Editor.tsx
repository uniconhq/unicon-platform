import { useState } from 'react';
import { useHotkeys } from '@mantine/hooks';
import { toApiError } from '@/api/problem';
import type { Primitive, WorkflowDraft, WorkflowItem } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Checkbox } from '@/ui/Checkbox';
import { UnsavedNote } from '@/ui/UnsavedNote';
import { useUnsavedForms } from '@/lib/unsaved';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { SaveAnswer } from '../../shared/SaveAnswer';
import { useCheck } from '../draft/check';
import {
  addStep,
  freeName,
  setDescription,
  setEnvironment,
  setInput,
  sharedNames,
} from '../draft/edit';
import { placed, refusedProblems } from '../draft/pins';
import { useWorkflowDraft, type Draft } from '../draft/use-workflow-draft';
import { wireSources } from '../draft/wiring';
import { useDrawing } from '../graph/drawing';
import { Graph } from '../graph/Graph';
import { useInputsShown } from '../graph/inputs-shown';
import { readWorkflow, type ValueType } from '../model';
import { DescriptionField } from '../panels/Description';
import { DraftGuard } from '../panels/DraftGuard';
import { Drawer, DRAWER_WIDTH } from '../panels/Drawer';
import { WorkflowFiles } from '../panels/Files';
import { OwnToolchains } from '../panels/OwnToolchains';
import { PanelFor } from '../panels/PanelFor';
import { formatUse } from '../queries';
import { drawerTitle, keyOf, selectionOf } from '../selection';
import { Inside } from '../version/Inside';
import { WorkflowBar } from './Bar';
import classes from './editor.module.css';
import { ProblemList, Problems } from './Problems';
import { PublishVersion } from './Publish';
import { Tray } from './Tray';
import { usePalette } from './use-palette';
import { useSelection } from './use-selection';
import { useWiring } from './use-wiring';

/** What a new input of each type is called, before a number makes it unique. */
const INPUT_NAMES: Record<ValueType, string> = {
  text: 'text',
  number: 'number',
  boolean: 'switch',
  enum: 'choice',
  file: 'file',
  folder: 'folder',
};

/** Counts what is still being typed, which is not yet in the draft. */
function Saved({ lost }: { lost: boolean }) {
  const unsaved = useUnsavedForms().size > 0;
  if (unsaved) return <UnsavedNote />;
  if (lost) return null;
  return (
    <BodyText size="sm" tone="secondary">
      All changes saved.
    </BodyText>
  );
}

/** An upload that failed with its drawer closed, where nothing else says so. */
function Lost({ lost }: { lost: Draft['lost'] }) {
  if (lost === null) return null;
  return (
    <ErrorBlock
      error={lost.error}
      compact
      alert
      heading={`Couldn’t upload ${lost.path}`}
    />
  );
}

function Tools({
  draft: { undo, redo },
  onFiles,
  inputsShown,
  onInputsShown,
}: {
  draft: Draft;
  onFiles: () => void;
  inputsShown: boolean;
  onInputsShown: (shown: boolean) => void;
}) {
  return (
    <>
      <Button variant="secondary" disabled={undo === null} onClick={() => undo?.()}>
        Undo
      </Button>
      <Button variant="secondary" disabled={redo === null} onClick={() => redo?.()}>
        Redo
      </Button>
      <Button variant="secondary" onClick={onFiles}>
        Files
      </Button>
      <Checkbox
        label="Show inputs and files"
        checked={inputsShown}
        onChange={onInputsShown}
      />
    </>
  );
}

/**
 * The page a workflow's draft is built on, and the only place one is edited.
 * Everything on it is drawn from the draft's request, and each change is an
 * edit of the request. A draft with problems saves; a version of one is
 * refused. A save over someone else's is refused, and the draft is reloaded.
 */
export function Editor({
  page,
  draft: read,
  primitives,
  onReload,
}: {
  page: WorkflowItem;
  draft: WorkflowDraft;
  primitives: Primitive[];
  onReload: () => void;
}) {
  const { owner, name } = page;
  const draft = useWorkflowDraft(owner, name, read);
  const { values, workflow, edit, save, savedPaths } = draft;
  const { catalogue, reading, offered, finding } = usePalette(
    page,
    workflow,
    primitives,
  );
  const check = useCheck(values, workflow, draft.paths);
  const selection = useSelection(workflow, catalogue);
  const { selected, select, frames, openProblem } = selection;
  const wiring = useWiring(draft, catalogue, select);
  const [inputsShown, showInputs] = useInputsShown();
  const [publishing, setPublishing] = useState(false);
  const drawing = useDrawing(workflow, catalogue, {
    open: keyOf(selected),
    inputs: inputsShown ? 'shown' : 'hidden',
    pins: check.pins,
  });

  // Not in a field, where they are the field's own, nor inside a box, where
  // nothing is changed.
  useHotkeys(
    frames.length > 0
      ? []
      : [
          ['mod+Z', () => draft.undo?.()],
          ['mod+shift+Z', () => draft.redo?.()],
          ['mod+Y', () => draft.redo?.()],
        ],
  );

  const add = (use: string, id: string) => {
    const next = readWorkflow(edit((current) => addStep(current, use, id)));
    select({ kind: 'step', index: next.steps.length - 1 }, next);
  };
  const addInput = (type: ValueType) => {
    // Inputs and outputs are one set of names, which the server writes with
    // underscores.
    const id = freeName(INPUT_NAMES[type], sharedNames(workflow), '_');
    const options = type === 'enum' ? ['a', 'b'] : null;
    edit((current) => setInput(current, id, { type, options }));
    select({ kind: 'input', id });
  };

  return (
    <div className={classes.editor}>
      <WorkflowBar
        page={page}
        version={null}
        status={<Saved lost={draft.lost !== null} />}
        tools={
          frames.length > 0 ? undefined : (
            <Tools
              draft={draft}
              onFiles={() => select({ kind: 'files' })}
              inputsShown={inputsShown}
              onInputsShown={showInputs}
            />
          )
        }
      >
        <Button
          disabled={!draft.dirty || draft.uploading}
          loading={save.busy}
          onClick={() => void draft.write()}
        >
          Save
        </Button>
        <PublishVersion
          page={page}
          draft={draft}
          check={check}
          open={publishing}
          onToggle={setPublishing}
          onOpen={openProblem}
          onReload={onReload}
        />
      </WorkflowBar>
      {draft.published !== null && (
        <p role="status" className={classes.note}>
          {draft.published} is published. Tasks can choose it now.
        </p>
      )}
      {/* The dialog says itself why its save was refused, and keeps the focus. */}
      {!publishing && (
        <SaveAnswer
          save={save}
          problems={(error, { request }) => {
            const sent = readWorkflow(request);
            return (
              <ProblemList
                placed={placed(refusedProblems(error), sent)}
                onOpen={(item) => openProblem(item, sent)}
              />
            );
          }}
          onReload={onReload}
        />
      )}
      <Lost lost={draft.lost} />
      {savedPaths.isError && (
        <ErrorBlock
          error={toApiError(savedPaths.error)}
          compact
          onRetry={() => void savedPaths.refetch()}
        />
      )}
      <Problems check={check} onOpen={(item) => openProblem(item, workflow)} />
      {frames.length === 0 ? (
        <>
          <DescriptionField
            value={workflow.description}
            apply={(said) => edit((current) => setDescription(current, said))}
          />
          <OwnToolchains
            value={values.environment}
            problems={check.problems}
            apply={(environment) =>
              edit((current) => setEnvironment(current, environment))
            }
          />
          <Tray
            exclude={`${owner}/${name}`}
            primitives={primitives}
            workflows={offered}
            finding={finding}
            onInput={addInput}
            onPrimitive={(primitive) => add(primitive.ref, primitive.name)}
            onWorkflow={(use) => add(formatUse(use), use.name)}
          />
          <Graph
            drawing={drawing}
            wiring={wiring}
            selected={keyOf(selected)}
            picks={selection.picks}
            onSelect={(key) => select(selectionOf(key))}
            onOpenBox={selection.openBox}
            cover={selected === null ? 0 : DRAWER_WIDTH}
          />
        </>
      ) : (
        <Inside
          root={name}
          draft={drawing}
          frames={frames}
          primitives={primitives}
          onCrumb={selection.backTo}
          onGo={(next, box) => selection.go(next, selectionOf(box?.key))}
          onDetails={(index) => select({ kind: 'step', index })}
        />
      )}
      <Drawer title={drawerTitle(selected, workflow)} onClose={() => select(null)}>
        {selected?.kind === 'files' && (
          <WorkflowFiles
            // A save reads the folders shown again from the top.
            key={draft.saved.revision ?? 'draft'}
            {...draft.staging}
            workflow={workflow}
          />
        )}
        {selected !== null && selected.kind !== 'files' && (
          <PanelFor
            selected={selected}
            workflow={workflow}
            catalogue={catalogue}
            pins={check.pins}
            pipes={check.pipes}
            fitting={(step, port) =>
              wireSources(workflow, catalogue, draft.files).filter(
                (source) =>
                  wiring.refusal(source, { kind: 'port', step, port }) === null,
              )
            }
            onOpenBox={selection.openBox}
            reading={reading}
            files={draft.files}
            listed={savedPaths.isSuccess}
            staging={draft.staging}
            change={edit}
            select={select}
          />
        )}
      </Drawer>
      <DraftGuard dirty={draft.dirty} />
    </div>
  );
}
