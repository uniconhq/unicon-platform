import { useState } from 'react';
import type { DeclaredInput } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Chip } from '@/ui/Chip';
import { ActionMenu, type MenuEntry } from '@/ui/ActionMenu';
import { InfoTip } from '@/ui/InfoTip';
import { Modal } from '@/ui/Modal';
import { FileDrop } from '@/ui/FileDrop';
import { IconButton } from '@/ui/IconButton';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { SavedEntry } from '../../shared/FilePreview';
import { FieldBox } from '../../shared/FieldBox';
import {
  type InputValues,
  type PartValues,
  type RunValues,
  type RunsValues,
} from '../task-values';
import { BuildCard } from '../BuildCard';
import { inputTitle } from '../workflow-form';
import type { TaskPlace } from '../../shared/place';
import { waitingAt, type FileChoices, type StagedFile } from '../files/staged-files';
import { useNamed } from '../files/named-file';
import { pairRunFiles } from './run-files';
import { inParts, partName } from '../input-parts';
import { emptyRow, withoutColumn } from '../input-edits';
import tableClasses from '@/ui/table.module.css';
import { counted } from '@/lib/counted';
import classes from '../task.module.css';

function fieldName(row: number, name: string) {
  return `run-${String(row)}-${name}`;
}
const LINE =
  'What a submission is run with. Each row is one run and what it is given. A submission runs once for every row, and Scoring adds up what the runs give.';

/** The runs, one table of the inputs that change from run to run, with uploads staged by the task’s save. */
export function RunsCard({
  declared: known,
  inputs,
  runs,
  files,
  disabled,
  onChange,
}: {
  /** The inputs the workflow declares, null when it cannot be read. */
  declared: readonly DeclaredInput[] | null;
  /** The task's inputs, so a contestant's column picks one of its parts. */
  inputs: readonly InputValues[];
  runs: RunsValues;
  files: FileChoices;
  disabled: boolean;
  onChange: (runs: RunsValues) => void;
}) {
  const declared = known ?? [];
  const [pending, setPending] = useState<File[]>([]);
  const parts = new Map(inParts(inputs).map((input) => [input.id, input.parts]));
  const fileColumns = runs.inputs.filter(
    (id) =>
      !parts.has(id) && declared.find((input) => input.id === id)?.type === 'file',
  );
  const pairing = pairRunFiles(pending, runs, fileColumns, [...parts.keys()]);
  const count = runs.rows.length;
  const table = (
    <div>
      <div className={tableClasses.scroll}>
        <table
          className={classes.runTable}
          aria-label="Runs"
          style={{ minWidth: `${String(5.5 + runs.inputs.length * 14)}rem` }}
        >
          <thead>
            <tr>
              <th className={classes.runNumber}>#</th>
              {runs.inputs.map((id) => {
                const input = declared.find((input) => input.id === id);
                return (
                  <th key={id}>
                    {input === undefined ? id : inputTitle(input)} ·{' '}
                    {parts.has(id)
                      ? 'a part the contestant gives'
                      : input?.type === 'number'
                        ? 'a number'
                        : input?.type === 'file' || input?.type === 'folder'
                          ? 'a file'
                          : 'text'}
                    {input?.help && (
                      <InfoTip about={input.title ?? id}>{input.help}</InfoTip>
                    )}
                    {input === undefined && (
                      <>
                        <BodyText size="sm">Not an input of the workflow</BodyText>
                        {!disabled && (
                          <Button
                            size="xs"
                            variant="danger"
                            label={`Remove ${id}`}
                            onClick={() => onChange(withoutColumn(runs, id))}
                          >
                            Remove
                          </Button>
                        )}
                      </>
                    )}
                  </th>
                );
              })}
              <th className={classes.runMenu} />
            </tr>
          </thead>
          <tbody>
            {runs.rows.map((entry, row) => (
              <RunsRow
                key={row}
                files={files}
                row={row}
                entry={entry}
                inputs={runs.inputs}
                parts={parts}
                declared={declared}
                disabled={disabled}
                onChange={(next) =>
                  onChange({
                    ...runs,
                    rows: runs.rows.map((item, at) => (at === row ? next : item)),
                  })
                }
                onRemove={() =>
                  onChange({
                    ...runs,
                    rows: runs.rows.filter((_, at) => at !== row),
                  })
                }
              />
            ))}
          </tbody>
        </table>
      </div>
      <div className={classes.runFoot}>
        {!disabled && (
          <Button
            variant="secondary"
            onClick={() =>
              onChange({
                ...runs,
                rows: [...runs.rows, emptyRow(runs.inputs, [...parts.keys()])],
              })
            }
          >
            Add a row
          </Button>
        )}
        <BodyText>{`This makes ${counted(count, 'run')}.`}</BodyText>
      </div>
    </div>
  );
  return (
    <BuildCard id="runs" title="Runs" line={LINE}>
      {known === null ? (
        <BodyText>
          The runs are set here once the workflow can be read, as they give its inputs.
        </BodyText>
      ) : runs.inputs.length === 0 ? (
        <BodyText>
          A submission runs once, since nothing changes from run to run. To run it
          several times, set an input to 'You set one for each run' on the Inputs card,
          or give a contestant's input in parts.
        </BodyText>
      ) : (
        <>
          {fileColumns.length > 0 && !disabled && (
            <FileDrop
              label="Batch add"
              layout="button"
              multiple
              keepSameNames
              files={pending}
              onChange={setPending}
              description="Drop many files at once. Files with the same name make one row (1.in and 1.ans), and the ending picks the column. A file already in a row stays: replace it on its row."
            />
          )}
          {pending.length > 0 && (
            <div className={classes.item}>
              <h3 className={classes.itemTitle}>Where these files go</h3>
              <ul>
                {pairing.pairs.map((pair) => (
                  <li key={`${String(pair.row)}:${pair.input}`}>
                    {pair.file.name} → row {String(pair.row + 1)},{' '}
                    {declared.find((input) => input.id === pair.input)?.title ??
                      pair.input}
                  </li>
                ))}
              </ul>
              {[...new Set(pairing.problems)].map((problem) => (
                <BodyText key={problem}>{problem}</BodyText>
              ))}
              <div className={classes.runFoot}>
                <Button
                  disabled={disabled || pairing.problems.length > 0}
                  onClick={() => {
                    // The rows come first, their files' cells as they were, and
                    // each file names its cell once it is read.
                    onChange({
                      ...pairing.runs,
                      rows: pairing.runs.rows.map((entry, row) => ({
                        cells: {
                          ...entry.cells,
                          ...Object.fromEntries(
                            pairing.pairs
                              .filter((pair) => pair.row === row)
                              .map((pair) => [
                                pair.input,
                                runs.rows[row]?.cells[pair.input] ?? '',
                              ]),
                          ),
                        },
                      })),
                    });
                    for (const pair of pairing.pairs)
                      files.choose(
                        { kind: 'run', input: pair.input, row: pair.row },
                        { files: [pair.file], folder: false },
                      );
                    setPending([]);
                  }}
                >
                  Add these
                </Button>
                <Button variant="secondary" onClick={() => setPending([])}>
                  Cancel
                </Button>
              </div>
            </div>
          )}
          {table}
        </>
      )}
    </BuildCard>
  );
}

function RunsRow({
  files,
  row,
  entry,
  inputs,
  parts,
  declared,
  disabled,
  onChange,
  onRemove,
}: {
  files: FileChoices;
  row: number;
  entry: RunValues;
  inputs: readonly string[];
  parts: ReadonlyMap<string, PartValues[]>;
  declared: readonly DeclaredInput[];
  disabled: boolean;
  onChange: (entry: RunValues) => void;
  onRemove: () => void;
}) {
  const set = (id: string, value: string) =>
    onChange({ cells: { ...entry.cells, [id]: value } });
  return (
    <tr>
      <td>{String(row + 1)}</td>
      {inputs.map((id) => {
        const given = parts.get(id);
        const value = entry.cells[id] ?? '';
        return (
          <td key={id}>
            <FieldBox name={fieldName(row, id)}>
              {given === undefined ? (
                <RunCell
                  files={files}
                  input={declared.find((input) => input.id === id)}
                  id={id}
                  row={row}
                  value={value}
                  disabled={disabled}
                  onChange={(next) => set(id, next)}
                />
              ) : (
                <Select
                  label={`Part for row ${String(row + 1)} ${id}`}
                  labelHidden
                  value={value}
                  placeholder="Choose a part"
                  disabled={disabled}
                  options={given.map((part, index) => ({
                    value: String(index + 1),
                    label: partName(index + 1, part),
                  }))}
                  onChange={(next) => set(id, next)}
                />
              )}
            </FieldBox>
          </td>
        );
      })}
      <td>
        {!disabled && (
          <IconButton
            sign="✕"
            label={`Remove row ${String(row + 1)}`}
            onClick={onRemove}
          />
        )}
      </td>
    </tr>
  );
}

function RunCell({
  files,
  input,
  id,
  row,
  value,
  disabled,
  onChange,
}: {
  files: FileChoices;
  input: DeclaredInput | undefined;
  id: string;
  row: number;
  value: string;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  const folder = input?.type === 'folder';
  const file = folder || input?.type === 'file';
  const [replacing, setReplacing] = useState(false);
  const label = `File for row ${String(row + 1)} ${id}`;
  const spot = { kind: 'run' as const, input: id, row };
  const drop = (layout?: 'compact') => (
    <FileDrop
      label={label}
      layout={layout}
      folder={folder}
      files={[]}
      disabled={disabled}
      onChange={(chosen) => {
        if (chosen.length === 0) return;
        setReplacing(false);
        files.choose(spot, { files: chosen, folder });
      }}
    />
  );
  const entries: MenuEntry[] = [
    ...(file
      ? [{ kind: 'item' as const, text: 'Replace', onSelect: () => setReplacing(true) }]
      : []),
    { kind: 'item', text: 'Remove', onSelect: () => onChange('') },
  ];
  return (
    <div className={classes.runCell}>
      {!file ? (
        <TextInput
          label={`${id} of row ${String(row + 1)}`}
          labelHidden
          value={value}
          disabled={disabled}
          onChange={onChange}
        />
      ) : value === '' ? (
        drop('compact')
      ) : (
        <RunFile
          place={files.place}
          waiting={waitingAt(files.files, spot, value)}
          value={value}
        />
      )}
      {!disabled && (
        <ActionMenu
          text="✎"
          className={classes.cellMenu}
          label={`Actions for row ${String(row + 1)} ${id}`}
          entries={entries}
        />
      )}
      <Modal opened={replacing} title={label} onClose={() => setReplacing(false)}>
        {drop()}
      </Modal>
    </div>
  );
}

/** The file a run's cell names, opened to read once the task has it. */
function RunFile({
  place,
  waiting,
  value,
}: {
  place: TaskPlace;
  waiting: StagedFile | undefined;
  value: string;
}) {
  const named = useNamed(place, waiting === undefined ? value : '');
  const [viewing, setViewing] = useState(false);
  if (waiting !== undefined) {
    const [first] = waiting.planned;
    return (
      <>
        <span>
          {first !== undefined && first.path === value && 'source' in first
            ? first.source.path
            : value}
        </span>
        <Chip tone="live">New</Chip>
      </>
    );
  }
  if (!named) return <span>{value}</span>;
  return (
    <>
      <Button
        size="xs"
        variant="secondary"
        label={`View ${value}`}
        onClick={() => setViewing(true)}
      >
        {value}
      </Button>
      <Modal opened={viewing} title={value} onClose={() => setViewing(false)} wide>
        <SavedEntry place={place} entry={named} />
      </Modal>
    </>
  );
}
