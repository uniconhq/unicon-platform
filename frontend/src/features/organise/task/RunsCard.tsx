import { useState } from 'react';
import type { DeclaredInput } from '@/api/types';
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
import { SavedFile, SavedFolder } from '../files/FilePreview';
import { FieldBox } from '../contest/ContestFile';
import {
  emptyRow,
  withoutColumn,
  type InputValues,
  type PartValues,
  type RunValues,
  type RunsValues,
} from '../forms/task-values';
import { BuildCard } from './BuildCard';
import { inputTitle } from './build-data';
import type { TaskPlace } from '../files/place';
import type { StagedInput } from './input-files';
import { useNamed } from './named-file';
import { pairRunFiles } from './run-files';
import { inParts, partName } from './scoring-model';
import tableClasses from '@/ui/table.module.css';
import classes from './task.module.css';

function fieldName(row: number, name: string) {
  return `run-${String(row)}-${name}`;
}
const FILE = new Set(['file', 'folder']);
const LINE =
  'What a submission is run with. Each row is one run and what it is given. A submission runs once for every row, and Scoring adds up what the runs give.';
type Target = { row: number; input: string };
type ChooseFile = (target: Target, file: File) => void;

/** The runs, one table of the inputs that change from run to run, with uploads staged by the task’s save. */
export function RunsCard({
  active,
  place,
  declared,
  inputs,
  runs,
  staged,
  disabled,
  onChange,
  onFile,
  onDiscard,
}: {
  active: boolean;
  place: TaskPlace;
  declared: readonly DeclaredInput[];
  /** The task's inputs, so an entrant's column picks one of its parts. */
  inputs: readonly InputValues[];
  runs: RunsValues;
  staged: StagedInput[];
  disabled: boolean;
  onChange: (runs: RunsValues) => void;
  onFile: ChooseFile;
  onDiscard: (path: string) => void;
}) {
  const [pending, setPending] = useState<File[]>([]);
  const parts = new Map(inParts(inputs).map((input) => [input.id, input.parts]));
  const fileColumns = runs.inputs.filter(
    (id) =>
      !parts.has(id) && FILE.has(declared.find((input) => input.id === id)?.type ?? ''),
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
                      ? 'a part the entrant gives'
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
                place={place}
                row={row}
                entry={entry}
                inputs={runs.inputs}
                parts={parts}
                declared={declared}
                staged={staged}
                disabled={disabled}
                onChange={(next) =>
                  onChange({
                    ...runs,
                    rows: runs.rows.map((item, at) => (at === row ? next : item)),
                  })
                }
                onRemove={() => {
                  Object.values(entry.cells).forEach(onDiscard);
                  onChange({
                    ...runs,
                    rows: runs.rows.filter((_, at) => at !== row),
                  });
                }}
                onFile={onFile}
                onDiscard={onDiscard}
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
        <BodyText>{`This makes ${String(count)} ${count === 1 ? 'run' : 'runs'}.`}</BodyText>
      </div>
    </div>
  );
  return (
    <BuildCard id="runs" title="Runs" line={LINE}>
      {!active ? (
        <BodyText>
          The runs are set here once the workflow can be read, as they give its inputs.
        </BodyText>
      ) : runs.inputs.length === 0 ? (
        <BodyText>
          A submission runs once, since nothing changes from run to run. To run it
          several times, set an input to 'You set one for each run' on the Inputs card,
          or give an entrant's input in parts.
        </BodyText>
      ) : (
        <>
          {fileColumns.length > 0 && !disabled && (
            <FileDrop
              label="Batch add"
              layout="button"
              multiple
              files={pending}
              onChange={setPending}
              description="Drop many files at once. Files with the same name make one row (1.in and 1.ans), and the ending picks the column."
            />
          )}
          {pending.length > 0 && (
            <div className={classes.item}>
              <h3 className={classes.itemTitle}>Where these files go</h3>
              <ul>
                {pairing.pairs.map((pair) => (
                  <li key={pair.file.name}>
                    {pair.file.name} → row {String(pair.row + 1)},{' '}
                    {declared.find((input) => input.id === pair.input)?.title ??
                      pair.input}
                  </li>
                ))}
              </ul>
              {pairing.problems.map((problem) => (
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
                      onFile({ row: pair.row, input: pair.input }, pair.file);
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
  place,
  row,
  entry,
  inputs,
  parts,
  declared,
  staged,
  disabled,
  onChange,
  onRemove,
  onFile,
  onDiscard,
}: {
  place: TaskPlace;
  row: number;
  entry: RunValues;
  inputs: readonly string[];
  parts: ReadonlyMap<string, PartValues[]>;
  declared: readonly DeclaredInput[];
  staged: StagedInput[];
  disabled: boolean;
  onChange: (entry: RunValues) => void;
  onRemove: () => void;
  onFile: ChooseFile;
  onDiscard: (path: string) => void;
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
                  place={place}
                  input={declared.find((input) => input.id === id)}
                  id={id}
                  row={row}
                  value={value}
                  disabled={disabled}
                  staged={staged.find((file) => file.value === value)}
                  onChange={(next) => set(id, next)}
                  onFile={(file) => onFile({ row, input: id }, file)}
                  onDiscard={onDiscard}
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
  place,
  input,
  id,
  row,
  value,
  staged,
  disabled,
  onChange,
  onFile,
  onDiscard,
}: {
  place: TaskPlace;
  input: DeclaredInput | undefined;
  id: string;
  row: number;
  value: string;
  staged: StagedInput | undefined;
  disabled: boolean;
  onChange: (value: string) => void;
  onFile: (file: File) => void;
  onDiscard: (path: string) => void;
}) {
  const file = FILE.has(input?.type ?? '');
  const named = useNamed(place, !file || staged !== undefined ? '' : value);
  const [viewing, setViewing] = useState(false);
  const [replacing, setReplacing] = useState(false);
  const planned = staged?.planned.find((change) => change.path === value);
  const source =
    planned !== undefined && 'source' in planned ? planned.source : undefined;
  const name = source?.path ?? value;
  const label = `File for row ${String(row + 1)} ${id}`;
  const drop = (compact: boolean) => (
    <FileDrop
      label={label}
      layout={compact ? 'compact' : undefined}
      folder={!compact && input?.type === 'folder'}
      files={[]}
      disabled={disabled}
      onChange={(files) => {
        const chosen = files[0];
        if (chosen !== undefined) {
          setReplacing(false);
          onFile(chosen);
        }
      }}
    />
  );
  const entries: MenuEntry[] = [
    ...(file
      ? [{ kind: 'item' as const, text: 'Replace', onSelect: () => setReplacing(true) }]
      : []),
    {
      kind: 'item',
      text: 'Remove',
      onSelect: () => {
        onDiscard(value);
        onChange('');
      },
    },
  ];
  return (
    <>
      <div className={classes.runCell}>
        {file ? (
          value === '' ? (
            drop(true)
          ) : (
            <>
              {staged === undefined && named != null ? (
                <Button
                  size="xs"
                  variant="secondary"
                  label={`View ${name}`}
                  onClick={() => setViewing(true)}
                >
                  {name}
                </Button>
              ) : (
                <span>{name}</span>
              )}
              {staged !== undefined && <Chip tone="live">New</Chip>}
            </>
          )
        ) : (
          <TextInput
            label={`${id} of row ${String(row + 1)}`}
            labelHidden
            value={value}
            disabled={disabled}
            onChange={onChange}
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
      </div>
      <Modal opened={replacing} title={label} onClose={() => setReplacing(false)}>
        {drop(false)}
      </Modal>
      <Modal opened={viewing} title={name} onClose={() => setViewing(false)} wide>
        {named != null &&
          (named.kind === 'directory' ? (
            <SavedFolder place={place} path={named.path} />
          ) : (
            <SavedFile
              place={place}
              path={value}
              size={named.size}
              upload={named.upload}
              href={named.href}
            />
          ))}
      </Modal>
    </>
  );
}
