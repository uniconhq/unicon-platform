import { useState } from 'react';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Select } from '@/ui/Select';
import {
  entryFields,
  freeName,
  sharedNames,
  removeEntry,
  renameEntry,
  setEntry,
  type EntryFields,
} from '../draft/edit';
import { outputSources, outputType } from '../catalogue';
import { refLabel, sameRef, type OutputEntry } from '../model';
import { refWords } from '../words';
import classes from './panels.module.css';
import { CommitField, EditOnly, FieldProblems, RemoveButton } from './fields';
import { TAKEN, formText, nameProblem, type PanelProps } from './panel';

type OutputsProps = Omit<PanelProps, 'select'>;

function EntryRow({
  workflow,
  catalogue,
  entry,
  pins,
  change,
}: OutputsProps & { entry: OutputEntry }) {
  const from = entry.from;
  const type = outputType(workflow, catalogue, from);
  const isNumber = type === 'number';
  // What the file reads is still shown when it is not offered, so From says what it is.
  const sources = outputSources(workflow, catalogue);
  const offered =
    from === null || from.kind !== 'steps' || sources.some((ref) => sameRef(ref, from))
      ? sources
      : [...sources, from];
  const write = (next: Partial<EntryFields>) => {
    const reads = next.from ?? from;
    if (reads === null) return;
    change((values) =>
      setEntry(
        values,
        entry.name,
        entryFields(entry, outputType(workflow, catalogue, reads), {
          ...next,
          from: reads,
        }),
      ),
    );
  };
  return (
    <li className={classes.declaration} aria-label={`The output ${entry.name}`}>
      <CommitField
        label="Key"
        value={entry.name}
        apply={(name) => {
          if (name !== entry.name && sharedNames(workflow).includes(name)) return TAKEN;
          const problem = nameProblem('value', name);
          if (problem === null)
            change((values) => renameEntry(values, entry.name, name));
          return problem;
        }}
      />
      <CommitField
        label="Display name (optional)"
        value={entry.title ?? ''}
        placeholder={entry.name}
        apply={(written) => {
          write({ title: formText(written) });
          return null;
        }}
      />
      <Select
        label="From"
        value={from !== null ? refLabel(from) : ''}
        placeholder="Nothing yet"
        options={offered.map((ref) => ({ value: refLabel(ref), label: refWords(ref) }))}
        onChange={(chosen) => {
          const ref = offered.find((found) => refLabel(found) === chosen);
          if (ref !== undefined) write({ from: ref });
        }}
      />
      {(isNumber || entry.unit !== null) && (
        // Only a number takes one; text shows one only to clear it.
        <CommitField
          label="Unit"
          value={entry.unit ?? ''}
          placeholder="ms"
          description={
            type === null || isNumber
              ? undefined
              : 'Only a number takes a unit, so clear this one.'
          }
          apply={(written) => {
            write({ unit: formText(written) });
            return null;
          }}
        />
      )}
      <FieldProblems problems={pins.entries.get(entry.name)} />
      <RemoveButton onClick={() => change((values) => removeEntry(values, entry.name))}>
        Remove {entry.name} from the outputs
      </RemoveButton>
    </li>
  );
}

export function OutputsPanel(given: OutputsProps) {
  const { workflow, catalogue, change } = given;
  const sources = outputSources(workflow, catalogue);
  const [chosen, setChosen] = useState('');
  return (
    <section className={classes.panel} aria-label="Outputs">
      <BodyText size="sm" tone="secondary">
        What each run gives, such as the time a program took. A task reads each as a
        column of its runs, and a workflow that uses this one as a box wires them on.
      </BodyText>
      <ul className={classes.list}>
        {workflow.outputs.map((entry, at) => (
          // By its place, which a rename keeps, so the rename takes no focus.
          <EntryRow key={at} {...given} entry={entry} />
        ))}
      </ul>
      {sources.length > 0 && (
        <EditOnly>
          <div className={classes.add}>
            <Select
              label="A step’s output to add"
              value={chosen}
              placeholder="Choose an output"
              options={sources.map((ref) => ({
                value: refLabel(ref),
                label: refWords(ref),
              }))}
              onChange={setChosen}
            />
            <div>
              <Button
                size="xs"
                disabled={chosen === ''}
                onClick={() => {
                  const ref = sources.find((found) => refLabel(found) === chosen);
                  if (ref === undefined) return;
                  const name = freeName(ref.output, sharedNames(workflow), '_');
                  change((values) => setEntry(values, name, { from: ref }));
                  setChosen('');
                }}
              >
                Add an output
              </Button>
            </div>
          </div>
        </EditOnly>
      )}
    </section>
  );
}
