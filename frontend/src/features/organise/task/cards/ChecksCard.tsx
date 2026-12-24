import type { DeclaredInput } from '@/api/schema';
import type { InputValues, TaskValues } from '../task-values';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { IconButton } from '@/ui/IconButton';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { Group } from '@/ui/layout';
import { FieldBox } from '../../shared/FieldBox';
import { NumberField } from '../../shared/fields';
import { freshKey } from '../../shared/values';
import { BuildCard, CardPart } from '../BuildCard';
import { FileSetting } from '../files/FileSetting';
import { choices, offeredOf, YES_NO } from './input-choices';
import { valueAt, withValueAt, type Spot } from '../files/spots';
import type { FileChoices } from '../files/staged-files';
import type { CheckDraft } from '../scoring/scoring-values';
import { inputTitle } from '../workflow-form';
import { contestantInputs, inParts, partName } from '../input-parts';
import classes from '../task.module.css';

/** A check's contestant input or one run's of it, as a field of the input's type. */
function CheckField({
  files,
  spot,
  declared,
  input,
  label,
  value,
  disabled,
  onChange,
}: {
  files: FileChoices;
  spot: Spot;
  declared: DeclaredInput | undefined;
  input: InputValues;
  label: string;
  value: string;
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
  if ((type === 'file' || type === 'folder') && declared !== undefined)
    return (
      <FileSetting
        files={files}
        spot={spot}
        declared={declared}
        label={label}
        value={value}
        onClear={() => onChange('')}
        disabled={disabled}
      />
    );
  return (
    <TextInput label={label} value={value} onChange={onChange} disabled={disabled} />
  );
}

/**
 * Made-up submissions the save grades, each with the values it should get.
 * A task with none saves as any other.
 */
export function ChecksCard({
  values,
  declared,
  words,
  files,
  disabled,
  onChange,
}: {
  values: TaskValues;
  declared: readonly DeclaredInput[];
  /** The words of each value that gives an outcome, which a check may expect. */
  words: Readonly<Record<string, readonly string[]>>;
  files: FileChoices;
  disabled: boolean;
  onChange: (checks: CheckDraft[]) => void;
}) {
  const once = contestantInputs(values.inputs);
  const parted = inParts(values.inputs);
  const field = (
    check: CheckDraft,
    input: InputValues,
    label: string,
    part: number | null,
  ) => {
    const spot: Spot = { kind: 'check', input: input.id, check: check.key, part };
    return (
      <CheckField
        key={part === null ? input.id : `${input.id}:${String(part)}`}
        files={files}
        spot={spot}
        declared={declared.find((each) => each.id === input.id)}
        input={input}
        label={label}
        value={valueAt(values, spot)}
        disabled={disabled}
        onChange={(value) => onChange(withValueAt(values, spot, value).checks)}
      />
    );
  };
  const update = (key: string, change: Partial<CheckDraft>) =>
    onChange(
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
  const unused = (check: CheckDraft) =>
    values.scoreValues.find(({ name }) => isUnused(check, name));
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
          line="The contestant's inputs, and the values it should get."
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
                        .filter(
                          ({ name }) => name === expected.name || isUnused(check, name),
                        )
                        .map(({ name }) => ({ value: name, label: name }))}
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
                    {!disabled && (
                      <IconButton
                        sign="✕"
                        label={`Remove ${expected.name} from this check`}
                        onClick={() =>
                          update(check.key, {
                            values: check.values.filter((_, index) => index !== at),
                          })
                        }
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
                disabled={unused(check) === undefined}
                onClick={() =>
                  update(check.key, {
                    values: [
                      ...check.values,
                      { name: unused(check)?.name ?? '', expected: '' },
                    ],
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
                  onChange(values.checks.filter((item) => item.key !== check.key))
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
              onChange([
                ...values.checks,
                { key: freshKey('c'), submit: {}, values: [] },
              ])
            }
          >
            Add a check
          </Button>
        </div>
      )}
    </BuildCard>
  );
}

/** A check expects each value once, so each row offers only those no other row has. */
function isUnused(check: CheckDraft, name: string): boolean {
  return name !== '' && !check.values.some((each) => each.name === name);
}

/** What the contestant's form calls the input: its label, else the workflow's title. */
function titleOf(input: InputValues, declared: readonly DeclaredInput[]): string {
  if (input.label !== '') return input.label;
  const found = declared.find((each) => each.id === input.id);
  return found === undefined ? input.id : inputTitle(found);
}
