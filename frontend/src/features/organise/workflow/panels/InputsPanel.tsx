import { useState } from 'react';
import { BodyText } from '@/ui/BodyText';
import { Checkbox } from '@/ui/Checkbox';
import { Select } from '@/ui/Select';
import { optionsOf } from '../../shared/values';
import {
  inputToFile,
  sharedNames,
  removeInput,
  renameInput,
  setInput,
  type InputFields,
} from '../draft/edit';
import { type Staging } from '../draft/staged-upload';
import { VALUE_TYPES, type Ref, type InputDecl } from '../model';
import { typeWords } from '../words';
import classes from './panels.module.css';
import { CommitField, FieldProblems, ReadBy, RemoveButton } from './fields';
import { GiveFromWorkflow } from './GiveFromWorkflow';
import { TAKEN, formText, nameProblem, readersOf, type PanelProps } from './panel';

const TYPE_OPTIONS = VALUE_TYPES.map((type) => ({
  value: type,
  label: typeWords(type),
}));

function optionsText(options: string[] | null): string {
  return (options ?? []).join(', ');
}

type InputsProps = Omit<PanelProps, 'catalogue'> & {
  /** The workflow's files and folders, saved and staged. */
  files: Ref[];
  staging: Staging;
};

function InputRow({
  workflow,
  input,
  pins,
  files,
  staging,
  change,
  select,
}: InputsProps & { input: InputDecl }) {
  const [giving, setGiving] = useState(false);
  const isFile = input.type === 'file' || input.type === 'folder';
  const fields: InputFields = {
    type: input.type,
    options: input.options,
    optional: input.optional,
    title: input.title,
    help: input.help,
    unit: input.unit,
  };
  const update = (next: Partial<InputFields>) => {
    const merged = { ...fields, ...next };
    if (merged.type !== 'enum') merged.options = null;
    else if (merged.options === null || merged.options?.length === 0)
      merged.options = ['a', 'b'];
    // A unit goes after a number's title on the task's form, and only there.
    if (merged.type !== 'number') merged.unit = null;
    change((values) => setInput(values, input.id, merged));
  };
  const unread = readersOf(workflow, { kind: 'inputs', name: input.id }).length === 0;
  return (
    <li className={classes.declaration} aria-label={`The input ${input.id}`}>
      <CommitField
        label="Key"
        value={input.id}
        apply={(id) => {
          if (sharedNames(workflow).some((other) => other !== input.id && other === id))
            return TAKEN;
          const problem = nameProblem('value', id);
          if (problem !== null) return problem;
          change((values) => renameInput(values, input.id, id));
          select({ kind: 'input', id });
          return null;
        }}
      />
      <CommitField
        label="Display name (optional)"
        value={input.title ?? ''}
        placeholder={input.id}
        apply={(written) => {
          update({ title: formText(written) });
          return null;
        }}
      />
      {isFile && (
        <Select
          label="Comes from"
          value={giving ? 'workflow' : 'task'}
          options={[
            { value: 'task', label: 'The task, on every run' },
            unread
              ? {
                  value: 'workflow',
                  label: `A ${input.type} of this workflow, once a step reads it`,
                  disabled: true,
                }
              : { value: 'workflow', label: `A ${input.type} of this workflow` },
          ]}
          onChange={(chosen) => setGiving(chosen === 'workflow')}
        />
      )}
      {isFile && giving && (
        <GiveFromWorkflow
          id={input.id}
          type={input.type === 'folder' ? 'folder' : 'file'}
          files={files}
          staging={staging}
          onFile={(path) => {
            change((values) => inputToFile(values, input.id, path));
            select({ kind: 'file', path });
          }}
        />
      )}
      <Select
        label="Type"
        value={input.type}
        options={TYPE_OPTIONS}
        onChange={(type) => update({ type })}
      />
      {input.type === 'enum' && (
        <CommitField
          label="Options"
          description="Separated by commas."
          value={optionsText(input.options)}
          apply={(written) => {
            const options = optionsOf(written);
            if (options.length === 0) return 'List the options to choose from.';
            if (new Set(options).size !== options.length)
              return 'List each option once.';
            update({ options });
            return null;
          }}
        />
      )}
      <Checkbox
        label="Optional"
        checked={input.optional}
        onChange={(optional) => update({ optional })}
      />
      {(input.type === 'number' || input.unit !== null) && (
        // Only a number takes one; another type shows one only to clear it.
        <CommitField
          label="Unit"
          value={input.unit ?? ''}
          placeholder="seconds"
          description={
            input.type === 'number'
              ? undefined
              : 'Only a number takes a unit, so clear this one.'
          }
          apply={(written) => {
            update({ unit: formText(written) });
            return null;
          }}
        />
      )}
      <CommitField
        label="Description (optional)"
        value={input.help ?? ''}
        apply={(written) => {
          update({ help: formText(written) });
          return null;
        }}
      />
      <FieldProblems problems={pins.inputs.get(input.id)} />
      <ReadBy workflow={workflow} source={{ kind: 'inputs', name: input.id }} />
      <RemoveButton onClick={() => change((values) => removeInput(values, input.id))}>
        Remove the input {input.id}
      </RemoveButton>
    </li>
  );
}

export function InputsPanel({ id, ...given }: InputsProps & { id: string }) {
  const at = given.workflow.inputs.findIndex((input) => input.id === id);
  const input = given.workflow.inputs[at];
  return (
    <section className={classes.panel} aria-label="The inputs">
      <BodyText size="sm" tone="secondary">
        An input: what a task gives this workflow for each run, such as a time limit, or
        what each contestant gives, such as their program. The task’s form names it by
        its title.
      </BodyText>
      <ul className={classes.list}>
        {/* By its place, which a rename keeps, so the rename takes no focus. */}
        {input !== undefined && <InputRow key={at} {...given} input={input} />}
      </ul>
    </section>
  );
}
