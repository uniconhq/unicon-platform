import { type SubmitEvent, type ReactNode } from 'react';
import { describeError } from '@/api/describe-error';
import type { ApiError } from '@/api/problem';
import type { InputField } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Checkbox } from '@/ui/Checkbox';
import { FileDrop } from '@/ui/FileDrop';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { Textarea } from '@/ui/Textarea';
import { formatLimit } from '@/lib/size';
import { partTitle, partsOf } from '@/lib/submitted';
import { formatWhen } from '@/lib/time';
import { useFocusOnShow } from '@/lib/use-focus-on-show';
import {
  entryOf,
  pathOf,
  takesFiles,
  takesPaths,
  type Draft,
  type Entry,
  type InputProblem,
  type OneEntry,
} from './draft';
import type { Phase } from './use-submit';
import shared from '../contest.module.css';
import classes from './submit.module.css';

export type Notice = { kind: 'submitted'; number: number };

/**
 * A panel that takes the focus as it appears, so the answer to the person's
 * own click is what a keyboard or a screen reader lands on: `status` for an
 * answer, `alert` for a refusal, which is edged in the danger colour so it
 * never reads like a submission made.
 */
function Said({ role, children }: { role: 'status' | 'alert'; children: ReactNode }) {
  const panel = useFocusOnShow<HTMLDivElement>();
  const look = role === 'alert' ? `${shared.panel} ${classes.refused}` : shared.panel;
  return (
    <div ref={panel} className={look} role={role} tabIndex={-1}>
      {children}
    </div>
  );
}

function problemsOf(error: ApiError | null): InputProblem[] {
  if (error?.code !== 'invalid_inputs') return [];
  const value = error.extensions['errors'];
  if (!Array.isArray(value)) return [];
  return value.filter(
    (item): item is InputProblem =>
      typeof item === 'object' &&
      item !== null &&
      typeof (item as InputProblem).input === 'string' &&
      typeof (item as InputProblem).message === 'string',
  );
}

function Refusal({
  error,
  inputs,
  onAgain,
}: {
  error: ApiError;
  inputs: InputField[];
  onAgain: () => void;
}) {
  const labelOf = (id: string) => inputs.find((input) => input.id === id)?.label ?? id;
  const problems = problemsOf(error);
  const input = error.extensions['input'];
  const closedAt = error.extensions['closed_at'];
  const { title, message } =
    error.code === 'task_closed' && typeof closedAt === 'string'
      ? {
          title: 'Not accepted',
          message: `The task closed at ${formatWhen(new Date(closedAt))}, before everything you were sending had arrived.`,
        }
      : describeError(
          error,
          error.code === 'submission_unanswered'
            ? 'Not known whether it was submitted'
            : 'Couldn’t submit',
        );
  return (
    <Said role="alert">
      <p className={classes.refusedTitle}>{title}</p>
      <BodyText>
        {problems.length > 0
          ? 'Nothing was submitted. Fix what is listed and submit again.'
          : message}
      </BodyText>
      {problems.length > 0 && (
        <ul className={classes.problems}>
          {problems.map((problem) => (
            <li key={`${problem.input}: ${String(problem.part)}: ${problem.message}`}>
              {namedPart(inputs, problem.input, problem.part) ?? labelOf(problem.input)}
              : {problem.message}
            </li>
          ))}
        </ul>
      )}
      {error.code === 'too_large' && typeof input === 'string' && (
        <BodyText tone="secondary">
          Too large:{' '}
          {namedPart(inputs, input, error.extensions['part']) ?? labelOf(input)}
        </BodyText>
      )}
      {error.code === 'not_ready' && (
        <Button variant="secondary" onClick={onAgain}>
          Try again
        </Button>
      )}
    </Said>
  );
}

function namedPart(inputs: InputField[], id: string, part: unknown): string | null {
  if (typeof part !== 'number') return null;
  const input = inputs.find((found) => found.id === id);
  const found = input === undefined ? undefined : partsOf(input)?.[part - 1];
  if (input === undefined || found === undefined) return null;
  return `${input.label}, ${partTitle(found.title, part - 1)}`;
}

function fileHint(input: InputField): string {
  const limit = formatLimit(input.max_size);
  return input.type === 'folder' ? `At most ${limit} in all.` : `At most ${limit}.`;
}

function numberHint(input: InputField): string | undefined {
  if (input.min !== null && input.max !== null) {
    return `From ${input.min} to ${input.max}.`;
  }
  if (input.min !== null) return `At least ${input.min}.`;
  if (input.max !== null) return `At most ${input.max}.`;
  return undefined;
}

function Field({
  input,
  entry,
  problems,
  onChange,
  busy,
  sentOf,
}: {
  input: InputField;
  entry: Entry;
  problems: InputProblem[];
  onChange: (entry: Entry) => void;
  busy: boolean;
  sentOf: (file: File) => number | null;
}) {
  const problemAt = (part?: number) =>
    problems.find((each) => each.input === input.id && each.part === part)?.message;
  if (entry.kind !== 'parts') {
    return (
      <OneField
        input={input}
        label={input.label}
        sizeHint={fileHint(input)}
        entry={entry}
        error={problemAt()}
        onChange={onChange}
        busy={busy}
        sentOf={sentOf}
      />
    );
  }
  const parts = partsOf(input) ?? [];
  // The parts sit under their input, so two inputs given in parts tell their
  // boxes apart.
  return (
    <fieldset className={classes.parts}>
      <legend className={classes.partsLegend}>{input.label}</legend>
      {problemAt() !== undefined && (
        <p className={classes.refusedTitle}>{problemAt()}</p>
      )}
      {parts.map((part, index) => {
        const one = entry.parts[index];
        if (one === undefined) return null;
        const title = partTitle(part.title, index);
        return (
          <OneField
            key={`${String(index)}:${title}`}
            input={input}
            label={title}
            sizeHint={`At most ${formatLimit(part.max_size)}.`}
            entry={one}
            error={problemAt(index + 1)}
            onChange={(next) =>
              onChange({
                kind: 'parts',
                parts: entry.parts.map((was, at) => (at === index ? next : was)),
              })
            }
            busy={busy}
            sentOf={sentOf}
          />
        );
      })}
    </fieldset>
  );
}

/** An enum with only one option has nothing to choose, so it is a line saying which. */
function OneField({
  input,
  label,
  sizeHint,
  entry,
  error,
  onChange,
  busy,
  sentOf,
}: {
  input: InputField;
  label: string;
  /** How large its files may be, for a drop zone. */
  sizeHint: string;
  entry: OneEntry;
  error: string | undefined;
  onChange: (entry: OneEntry) => void;
  busy: boolean;
  sentOf: (file: File) => number | null;
}) {
  switch (entry.kind) {
    case 'files':
      return (
        <FileDrop
          label={label}
          description={sizeHint}
          error={error}
          folder={takesPaths(input)}
          pathOf={(file) => pathOf(input, file)}
          files={entry.files}
          onChange={(files) => onChange({ kind: 'files', files })}
          progressOf={sentOf}
          disabled={busy}
        />
      );
    case 'choice': {
      const options = input.options ?? [];
      if (options.length === 1) {
        return (
          <BodyText>
            {label}: {options[0]?.name}
          </BodyText>
        );
      }
      return (
        <div className={classes.narrow}>
          <Select
            label={label}
            value={entry.option}
            error={error}
            options={options.map((option) => ({
              value: option.id,
              label: option.name,
            }))}
            placeholder="Choose one"
            onChange={(option) => onChange({ kind: 'choice', option })}
            required
            disabled={busy}
          />
        </div>
      );
    }
    case 'flag':
      return (
        <Checkbox
          label={label}
          checked={entry.checked}
          onChange={(checked) => onChange({ kind: 'flag', checked })}
          disabled={busy}
        />
      );
    case 'text':
      return input.type === 'number' ? (
        <div className={classes.narrow}>
          <TextInput
            label={label}
            description={numberHint(input)}
            error={error}
            value={entry.text}
            onChange={(text) => onChange({ kind: 'text', text })}
            inputMode="decimal"
            disabled={busy}
          />
        </div>
      ) : (
        <Textarea
          label={label}
          error={error}
          value={entry.text}
          onChange={(text) => onChange({ kind: 'text', text })}
          readOnly={busy}
          rows={3}
        />
      );
  }
}

const PHASE: Record<Exclude<Phase, 'idle'>, string> = {
  hashing: 'Reading your files.',
  uploading: 'Sending your files.',
  resending: 'The connection was cut, so the file is being sent again from the start.',
  submitting: 'Submitting.',
};

/** What came of the last submit, said on a task that has closed since too. */
export function SubmitAnswer({
  inputs,
  refusal,
  notice,
  onAgain,
}: {
  inputs: InputField[];
  refusal: ApiError | null;
  notice: Notice | null;
  /** Sends the same submission once more. */
  onAgain: () => void;
}) {
  if (refusal !== null) {
    return <Refusal error={refusal} inputs={inputs} onAgain={onAgain} />;
  }
  if (notice === null) return null;
  return (
    <Said key={`submitted ${notice.number}`} role="status">
      <BodyText>Submitted as #{notice.number}.</BodyText>
      <BodyText tone="secondary">
        It is in your submissions below, and graded there.
      </BodyText>
    </Said>
  );
}

/**
 * What the upload must finish before. A submission of files and choices alone
 * is taken a little after the close, so only that it may not count is said.
 */
function leaveTimeFor(
  inputs: InputField[],
  due: string | null,
  closes: string | null,
): string | null {
  if (!inputs.some(takesFiles) || (due === null && closes === null)) return null;
  const typed = inputs.some(({ type }) => type === 'text' || type === 'number');
  if (typed || closes === null || (due !== null && due !== closes)) {
    return 'It counts as submitted once your files have finished uploading, so leave time for that.';
  }
  return 'Leave time for the upload. If it’s still running when the task closes, your submission may not count.';
}

/** `draft` is owned by the page, which empties it once a submit has gone through. */
export function SubmitPanel({
  inputs,
  draft,
  onDraftChange,
  onSubmit,
  phase,
  sentOf,
  refusal,
  due,
  closes,
  off,
}: {
  inputs: InputField[];
  draft: Draft;
  onDraftChange: (draft: Draft) => void;
  onSubmit: () => void;
  phase: Phase;
  sentOf: (file: File) => number | null;
  refusal: ApiError | null;
  due: string | null;
  closes: string | null;
  /** Nothing may be submitted now: what is filled in can be read and copied. */
  off: boolean;
}) {
  const busy = phase !== 'idle';
  const leaveTime = leaveTimeFor(inputs, due, closes);

  const submit = (event: SubmitEvent) => {
    event.preventDefault();
    onSubmit();
  };

  if (inputs.length === 0) {
    return (
      <BodyText tone="secondary">
        This task takes nothing to submit from this page.
      </BodyText>
    );
  }

  return (
    <form className={shared.stack} aria-label="Submit" onSubmit={submit} noValidate>
      {inputs.map((input) => (
        <Field
          key={input.id}
          input={input}
          entry={entryOf(draft, input)}
          problems={problemsOf(refusal)}
          onChange={(entry) => onDraftChange({ ...draft, [input.id]: entry })}
          busy={busy || off}
          sentOf={sentOf}
        />
      ))}
      {leaveTime !== null && !off && <BodyText tone="secondary">{leaveTime}</BodyText>}
      <div>
        <Button type="submit" loading={busy} disabled={off}>
          Submit
        </Button>
      </div>
      <div role="status" aria-label="Sending">
        {busy && <BodyText tone="secondary">{PHASE[phase]}</BodyText>}
      </div>
    </form>
  );
}
