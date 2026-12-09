import type { DeclaredInput } from '@/api/types';
import type { InputValues, TaskValues } from '../forms/task-values';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { Group } from '@/ui/layout';
import { FieldBox } from '../contest/ContestFile';
import { NumberField } from '../forms/fields';
import { freshKey } from '../forms/values';
import { BuildCard, CardPart } from './BuildCard';
import { FileSetting } from './FileSetting';
import { choices, offeredOf, YES_NO } from './input-choices';
import { stageInputFiles, stageStoredUpload, type StagedInput } from './input-files';
import { entrantInputs, inParts, partName, type CheckDraft } from './scoring-model';
import { inputTitle } from './build-data';
import type { TaskPlace } from '../files/place';
import classes from './task.module.css';

/**
 * How a check's file is chosen: it waits for the task's save, as a
 * setting's does, and `apply` names it in the check once read.
 */
export type CheckFiles = {
  staged: StagedInput[];
  stage: (
    work: Promise<StagedInput>,
    was: string,
    apply: (value: string) => void,
  ) => void;
  unstage: (id: string) => void;
};

/** A check's entrant input or one run's of it, as a field of the input's type. */
function CheckField({
  place,
  declared,
  input,
  label,
  value,
  files,
  disabled,
  onChange,
}: {
  place: TaskPlace;
  declared: DeclaredInput | undefined;
  input: InputValues;
  label: string;
  value: string;
  files: CheckFiles;
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  const type = declared?.type ?? input.type;
  if (type === 'number')
    return (
      <NumberField
        label={label}
        value={value}
        onChange={onChange}
        disabled={disabled}
      />
    );
  if (type === 'boolean' || (type === 'enum' && declared !== undefined))
    return (
      <Select
        label={label}
        value={value}
        options={
          type === 'boolean' || declared === undefined
            ? YES_NO
            : choices(offeredOf(declared, input), value)
        }
        placeholder="Not set"
        onChange={onChange}
        disabled={disabled}
      />
    );
  if ((type === 'file' || type === 'folder') && declared !== undefined) {
    const named = { ...declared, title: label };
    return (
      <FileSetting
        place={place}
        declared={named}
        value={value}
        staged={files.staged.find((each) => each.id === value)}
        hint={undefined}
        onChoose={(chosen) =>
          files.stage(stageInputFiles(place, named, chosen, value), value, onChange)
        }
        onUseUpload={(upload) =>
          files.stage(stageStoredUpload(place, named, upload, value), value, onChange)
        }
        onUndo={() => {
          const undone = files.staged.find((each) => each.id === value);
          files.unstage(value);
          if (undone !== undefined) onChange(undone.was);
        }}
        onClear={() => onChange('')}
        disabled={disabled}
      />
    );
  }
  return (
    <TextInput label={label} value={value} onChange={onChange} disabled={disabled} />
  );
}

/**
 * Made-up submissions the save grades, each with the values it should get.
 * A task with none saves as any other.
 */
export function ChecksCard({
  place,
  values,
  declared,
  words,
  files,
  disabled,
  onChange,
  onSubmit,
}: {
  place: TaskPlace;
  values: TaskValues;
  declared: readonly DeclaredInput[];
  /** The words of each value that gives an outcome, which a check may expect. */
  words: Readonly<Record<string, readonly string[]>>;
  files: CheckFiles;
  disabled: boolean;
  onChange: (checks: CheckDraft[]) => void;
  /** Changes one entrant input of a check, from what it holds when the change lands. */
  onSubmit: (
    key: string,
    input: string,
    next: (held: string | string[] | undefined) => string | string[],
  ) => void;
}) {
  const once = entrantInputs(values.inputs);
  const parted = inParts(values.inputs);
  const field = (
    check: CheckDraft,
    input: InputValues,
    label: string,
    at: number | null,
  ) => (
    <CheckField
      key={at === null ? input.id : `${input.id}:${String(at)}`}
      place={place}
      declared={declared.find((each) => each.id === input.id)}
      input={input}
      label={label}
      value={
        at === null
          ? textAt(check.submit[input.id])
          : listAt(check.submit[input.id], at)
      }
      files={files}
      disabled={disabled}
      onChange={(value) =>
        onSubmit(check.key, input.id, (held) => {
          if (at === null) return value;
          const list = Array.isArray(held) ? [...held] : input.parts.map(() => '');
          list[at] = value;
          return list;
        })
      }
    />
  );
  const set = (checks: CheckDraft[]) => onChange(checks);
  const update = (key: string, change: Partial<CheckDraft>) =>
    set(
      values.checks.map((check) =>
        check.key === key ? { ...check, ...change } : check,
      ),
    );
  const expect = (check: CheckDraft, at: number, text: string) =>
    update(check.key, {
      values: check.values.map((item, index) =>
        index === at ? { ...item, expected: text } : item,
      ),
    });
  return (
    <BuildCard
      id="checks"
      title="Checks"
      line="Made-up submissions that prove the task grades correctly. Each save grades them and is refused if one gets the wrong result. A task can have none."
    >
      {values.checks.length === 0 && (
        <BodyText>No checks yet. The next save publishes without grading one.</BodyText>
      )}
      {values.checks.map((check, index) => (
        <CardPart
          key={check.key}
          title={`Check ${String(index + 1)}`}
          line="The entrant's inputs, and the values it should get."
        >
          <FieldBox name={`check-${String(index)}`}>
            <div className={classes.grid}>
              {once.map((input) => field(check, input, titleOf(input, declared), null))}
              {parted.flatMap((input) =>
                input.parts.map((part, at) =>
                  field(
                    check,
                    input,
                    `${titleOf(input, declared)}, ${partName(at + 1, part)}`,
                    at,
                  ),
                ),
              )}
            </div>
            <div className={classes.grid}>
              {check.values.map((expected, at) => {
                const listed = words[expected.name];
                // A saved word not listed is offered too, so it never reads as unset.
                const offered =
                  listed === undefined ||
                  expected.expected === '' ||
                  listed.includes(expected.expected)
                    ? listed
                    : [expected.expected, ...listed];
                return (
                  <Group key={`${expected.name}:${String(at)}`} gap={8} align="end">
                    <Select
                      label="Value"
                      value={expected.name}
                      disabled={disabled}
                      options={values.scoreValues
                        .filter((value) => value.name !== '')
                        .map((value) => ({ value: value.name, label: value.name }))}
                      onChange={(name) =>
                        update(check.key, {
                          values: check.values.map((item, index) =>
                            index === at ? { ...item, name } : item,
                          ),
                        })
                      }
                    />
                    {offered !== undefined ? (
                      <Select
                        label="Should be"
                        value={expected.expected}
                        disabled={disabled}
                        options={offered.map((word) => ({
                          value: word,
                          label: word,
                        }))}
                        placeholder="Not set"
                        onChange={(text) => expect(check, at, text)}
                      />
                    ) : (
                      <TextInput
                        label="Should be"
                        value={expected.expected}
                        disabled={disabled}
                        onChange={(text) => expect(check, at, text)}
                      />
                    )}
                  </Group>
                );
              })}
            </div>
          </FieldBox>
          {!disabled && (
            <div className={classes.ownWidth}>
              <Button
                size="xs"
                variant="secondary"
                disabled={disabled}
                onClick={() =>
                  update(check.key, {
                    values: [...check.values, { name: '', expected: '' }],
                  })
                }
              >
                Add a value it should get
              </Button>
            </div>
          )}
          {!disabled && (
            <div className={classes.ownWidth}>
              <Button
                size="xs"
                variant="secondary"
                disabled={disabled}
                onClick={() =>
                  set(values.checks.filter((item) => item.key !== check.key))
                }
              >
                Remove this check
              </Button>
            </div>
          )}
        </CardPart>
      ))}
      {!disabled && (
        <div className={classes.ownWidth}>
          <Button
            variant="secondary"
            disabled={disabled}
            onClick={() =>
              set([...values.checks, { key: freshKey('c'), submit: {}, values: [] }])
            }
          >
            Add a check
          </Button>
        </div>
      )}
    </BuildCard>
  );
}

/** What the entrant's form calls the input: its label, else the workflow's title. */
function titleOf(input: InputValues, declared: readonly DeclaredInput[]): string {
  if (input.label !== '') return input.label;
  const found = declared.find((each) => each.id === input.id);
  return found === undefined ? input.id : inputTitle(found);
}

function textAt(value: string | string[] | undefined): string {
  return typeof value === 'string' ? value : '';
}

function listAt(value: string | string[] | undefined, index: number): string {
  return Array.isArray(value) ? (value[index] ?? '') : '';
}
