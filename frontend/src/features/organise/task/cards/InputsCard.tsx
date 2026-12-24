import type { DeclaredInput } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Checkbox } from '@/ui/Checkbox';
import { Chip } from '@/ui/Chip';
import { IconButton } from '@/ui/IconButton';
import { InfoTip } from '@/ui/InfoTip';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { Group } from '@/ui/layout';
import { FieldBox } from '../../shared/FieldBox';
import { typeWords } from '../../workflow/words';
import { NumberField } from '../../shared/fields';
import { optionsOf } from '../../shared/values';
import { givenBy, withParts } from '../input-edits';
import type { Give, InputValues, PartValues, TaskValues } from '../task-values';
import type { ChosenWorkflow } from '../use-chosen-workflow';
import { choices, offeredOf, YES_NO } from './input-choices';
import { BuildCard, CardPart } from '../BuildCard';
import { inputTitle } from '../workflow-form';
import { FileSetting } from '../files/FileSetting';
import type { FileChoices } from '../files/staged-files';
import classes from '../task.module.css';

type Change = (change: Partial<InputValues>) => void;
/** A contestant's parts, `removed` the number of one taken out. */
type ChangeParts = (parts: PartValues[], removed?: number) => void;

/**
 * What the task gives an input the workflow asks it for, as a field of the
 * input's type: a number, yes or no, one of its options, text, or a file or
 * folder of the task by its path.
 */
function ValueField({
  declared,
  input,
  onChange,
  files,
  disabled,
}: {
  declared: DeclaredInput;
  input: InputValues;
  onChange: Change;
  files: FileChoices;
  disabled: boolean;
}) {
  const label = inputTitle(declared);
  const info = declared.help ?? undefined;
  const empty = input.value.trim() === '';
  const hint = declared.optional
    ? 'Leave it empty to use none.'
    : empty
      ? 'Required: until it is set, the task is saved as a draft and not published.'
      : undefined;
  const { type } = declared;
  if (type === 'number') {
    return (
      <div className={classes.narrow}>
        <NumberField
          label={label}
          value={input.value}
          onChange={(value) => onChange({ value })}
          hint={hint}
          info={info}
          disabled={disabled}
        />
      </div>
    );
  }
  if (type === 'boolean' || type === 'enum') {
    return (
      <div className={classes.narrow}>
        <Select
          label={label}
          value={input.value}
          options={
            type === 'boolean' ? YES_NO : choices(declared.options ?? [], input.value)
          }
          placeholder="Not set"
          description={hint}
          info={info}
          onChange={(value) => onChange({ value })}
          disabled={disabled}
        />
      </div>
    );
  }
  if (type === 'file' || type === 'folder') {
    return (
      <FileSetting
        files={files}
        spot={{ kind: 'input', input: declared.id }}
        declared={declared}
        label={label}
        value={input.value}
        hint={hint}
        onClear={declared.optional ? () => onChange({ value: '' }) : null}
        disabled={disabled}
      />
    );
  }
  return (
    <TextInput
      label={label}
      value={input.value}
      onChange={(value) => onChange({ value })}
      description={hint}
      info={info}
      disabled={disabled}
    />
  );
}

/**
 * What contestants see of an input they give, as its type takes it: the label
 * shown to them, and for a choice the options they may pick from; a default
 * for a choice, text, yes or no, or a number, with a number's least and most; the most a file or folder may hold.
 */
function ContestantFields({
  declared,
  input,
  onChange,
  onParts,
  disabled,
}: {
  declared: DeclaredInput;
  input: InputValues;
  onChange: Change;
  onParts: ChangeParts;
  disabled: boolean;
}) {
  const { type } = declared;
  const options = declared.options ?? [];
  const chosen = optionsOf(input.options);
  const offered = offeredOf(declared, input);
  const strays = chosen.filter((option) => !options.some((each) => each.id === option));
  const toggle = (option: string, on: boolean) =>
    onChange({
      options: options
        .filter((kept) => (kept.id === option ? on : chosen.includes(kept.id)))
        .map((kept) => kept.id)
        .join(', '),
    });

  return (
    <>
      <div className={classes.grid}>
        <TextInput
          label="Label shown to contestants"
          value={input.label}
          onChange={(label) => onChange({ label })}
          placeholder={declared.title ?? declared.id}
          disabled={disabled}
        />
        {type === 'text' && (
          <TextInput
            label="Default"
            value={input.default}
            onChange={(value) => onChange({ default: value })}
            disabled={disabled}
          />
        )}
        {(type === 'boolean' || type === 'enum') && (
          <Select
            label="Default"
            value={input.default}
            options={type === 'boolean' ? YES_NO : choices(offered, input.default)}
            placeholder="Nothing chosen"
            onChange={(value) => onChange({ default: value })}
            disabled={disabled}
          />
        )}
        {type === 'number' && (
          <>
            <NumberField
              label="Default"
              value={input.default}
              onChange={(value) => onChange({ default: value })}
              disabled={disabled}
            />
            <NumberField
              label="Smallest allowed"
              value={input.min}
              onChange={(min) => onChange({ min })}
              disabled={disabled}
            />
            <NumberField
              label="Largest allowed"
              value={input.max}
              onChange={(max) => onChange({ max })}
              disabled={disabled}
            />
          </>
        )}
        {(type === 'file' || type === 'folder') && (
          <TextInput
            label="Maximum size"
            value={input.maxSize}
            onChange={(maxSize) => onChange({ maxSize })}
            placeholder="Default"
            description="Such as 500KB or 2MB. The default if left empty."
            disabled={disabled}
          />
        )}
      </div>
      {type === 'enum' && (
        <fieldset className={classes.item}>
          <legend className={classes.partTitle}>
            Contestants can choose from (all of them, if none are ticked)
          </legend>
          {strays.length > 0 && (
            <BodyText tone="secondary">
              The task also offers {strays.join(', ')}, which the workflow does not
              have. Ticking any here leaves {strays.length === 1 ? 'it' : 'them'} out.
            </BodyText>
          )}
          <div className={classes.grid}>
            {options.map((option) => (
              <Checkbox
                key={option.id}
                label={option.name}
                checked={chosen.includes(option.id)}
                onChange={(on) => toggle(option.id, on)}
                disabled={disabled}
              />
            ))}
          </div>
        </fieldset>
      )}
      <Parts
        declared={declared}
        parts={input.parts}
        onParts={onParts}
        disabled={disabled}
      />
    </>
  );
}

/**
 * A contestant's input given in parts: the contestant gives one for each part,
 * and each run names the part it uses. A part's title is the label on the
 * submit form; a file or folder's part may hold up to its own size.
 */
function Parts({
  declared,
  parts,
  onParts,
  disabled,
}: {
  declared: DeclaredInput;
  parts: PartValues[];
  onParts: ChangeParts;
  disabled: boolean;
}) {
  const sized = declared.type === 'file' || declared.type === 'folder';
  const set = (index: number, change: Partial<PartValues>) =>
    onParts(parts.map((part, at) => (at === index ? { ...part, ...change } : part)));
  return (
    <fieldset className={classes.item}>
      <legend className={classes.partTitle}>Parts</legend>
      <BodyText size="sm" tone="secondary">
        {parts.length === 0
          ? 'Given once. Add parts to have the contestant give one for each, each run naming the part it uses.'
          : 'The contestant gives one for each part, and each run names the part it uses.'}
      </BodyText>
      {parts.map((part, index) => {
        const number = String(index + 1);
        return (
          <Group key={index} gap={8} align="end">
            <TextInput
              label={`Title of part ${number}`}
              value={part.title}
              placeholder={`Part ${number}`}
              onChange={(title) => set(index, { title })}
              disabled={disabled}
            />
            {sized && (
              <TextInput
                label={`Maximum size of part ${number}`}
                value={part.maxSize}
                placeholder="The input's"
                onChange={(maxSize) => set(index, { maxSize })}
                disabled={disabled}
              />
            )}
            {!disabled && (
              <IconButton
                sign="✕"
                label={`Remove part ${number}`}
                onClick={() =>
                  onParts(
                    parts.filter((_, at) => at !== index),
                    index + 1,
                  )
                }
              />
            )}
          </Group>
        );
      })}
      {!disabled && (
        <div className={classes.ownWidth}>
          <Button
            size="xs"
            variant="secondary"
            onClick={() => onParts([...parts, { title: '', maxSize: '' }])}
          >
            Add a part
          </Button>
        </div>
      )}
    </fieldset>
  );
}

/**
 * One input the workflow declares, as a box of its own named for it: by its
 * title, or its key where the workflow gives it none, with its help behind
 * an ⓘ, as each setting's field has it. The key is the workflow
 * author's word, so it is not shown beside a title.
 */
function DeclaredItem({
  declared,
  input,
  onChange,
  onGive,
  onParts,
  files,
  disabled,
}: {
  declared: DeclaredInput;
  input: InputValues;
  onChange: Change;
  onGive: (give: Give) => void;
  onParts: ChangeParts;
  files: FileChoices;
  disabled: boolean;
}) {
  const give = input.give ?? (input.kind === 'details' ? 'contestant' : 'setting');
  const contestant = give === 'contestant';
  const perRun = give === 'per-run';
  return (
    <FieldBox name={declared.id}>
      <div className={classes.item} role="group" aria-label={inputTitle(declared)}>
        <Group gap="4px 12px" align="baseline" justify="space-between">
          <Group gap={4} wrap="nowrap">
            <h4 className={classes.itemTitle}>{declared.title ?? declared.id}</h4>
            {/* A value's field carries its help; the others have it here. */}
            {(contestant || perRun) && declared.help !== null && (
              <InfoTip about={declared.title ?? declared.id}>{declared.help}</InfoTip>
            )}
          </Group>
          <Chip tone="quiet">{typeWords(declared.type)}</Chip>
        </Group>
        <div className={classes.narrow}>
          <Select
            label="Who gives it"
            value={give}
            options={[
              { value: 'setting', label: 'You set one value' },
              { value: 'contestant', label: 'The contestant gives it' },
              { value: 'per-run', label: 'You set one for each run' },
            ]}
            onChange={(next) => onGive(next as Give)}
            disabled={disabled}
          />
        </div>
        {perRun ? (
          <BodyText size="sm" tone="secondary">
            A column in Runs.
          </BodyText>
        ) : contestant ? (
          <ContestantFields
            declared={declared}
            input={input}
            onChange={onChange}
            onParts={onParts}
            disabled={disabled}
          />
        ) : (
          <ValueField
            declared={declared}
            input={input}
            onChange={onChange}
            files={files}
            disabled={disabled}
          />
        )}
      </div>
    </FieldBox>
  );
}

/**
 * The Inputs card: the form the workflow's inputs make, in the order the
 * workflow declares them, each saying who gives it: the task, the contestant,
 * or each run, as a column in Runs. Inputs the task has that the workflow
 * does not are listed to remove.
 */
export function InputsCard({
  workflow: { declared, problem },
  values,
  onChange,
  files,
  disabled,
}: {
  workflow: ChosenWorkflow;
  values: TaskValues;
  onChange: (change: Partial<TaskValues>) => void;
  files: FileChoices;
  disabled: boolean;
}) {
  const { inputs } = values;
  const line =
    'What the workflow needs, and who gives each: you once, the contestant when they submit, or a different one for every run.';
  if (declared === null) {
    return (
      <BuildCard id="inputs" title="Inputs" line={line}>
        <BodyText>Choose a workflow.</BodyText>
        <BodyText tone="secondary">{problem}</BodyText>
      </BuildCard>
    );
  }

  const undeclared = inputs.filter(
    (input) => !declared.some((found) => found.id === input.id),
  );
  const item = (each: DeclaredInput) => {
    const input = inputs.find((found) => found.id === each.id);
    return input === undefined ? null : (
      <DeclaredItem
        key={each.id}
        declared={each}
        input={input}
        onChange={(change) =>
          onChange({
            inputs: inputs.map((found) =>
              found.id === each.id ? { ...found, ...change } : found,
            ),
          })
        }
        onGive={(give) => onChange(givenBy(values, each.id, give))}
        onParts={(parts, removed) =>
          onChange(withParts(values, each.id, parts, removed))
        }
        files={files}
        disabled={disabled}
      />
    );
  };

  return (
    <BuildCard id="inputs" title="Inputs" line={line}>
      {declared.map(item)}
      {undeclared.length > 0 && (
        <CardPart
          title="Not used by this workflow"
          line="The task has these, but the workflow has no such input, so the task cannot be saved until they are removed."
        >
          {undeclared.map((input) => (
            <div key={input.id} className={classes.item}>
              <Group gap="4px 12px" align="baseline" justify="space-between">
                <span className={classes.id}>{input.id}</span>
                {!disabled && (
                  <Button
                    size="xs"
                    variant="danger"
                    onClick={() =>
                      onChange({ inputs: inputs.filter(({ id }) => id !== input.id) })
                    }
                    label={`Remove ${input.id}`}
                  >
                    Remove
                  </Button>
                )}
              </Group>
            </div>
          ))}
        </CardPart>
      )}
    </BuildCard>
  );
}
