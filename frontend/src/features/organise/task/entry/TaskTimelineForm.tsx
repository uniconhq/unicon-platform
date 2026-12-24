import { useEffect, useState } from 'react';
import type { TaskStanding } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { RadioGroup } from '@/ui/RadioGroup';
import { Group } from '@/ui/layout';
import { NumberField, TimeField } from '../../shared/fields';
import { timeProblem } from '../../shared/times';
import {
  readContest,
  writeContest,
  type ContestValues,
  type TaskEntryValues,
} from '../../shared/contest-values';
import { ContestForm, type ContestFormProps } from '../../shared/ContestForm';
import { wholeNumberProblem } from '../../shared/values';
import { useOpenedField } from '../../shared/opened-field';
import { markedLeaderboardCovers } from './timeline';
import { FieldBox } from '../../shared/FieldBox';
import forms from '../../shared/forms.module.css';

export function TaskTimelineForm({
  org,
  contest,
  standing,
  label,
  onDirty,
}: {
  org: string;
  contest: string;
  standing: TaskStanding;
  label: string;
  onDirty: (dirty: boolean) => void;
}) {
  return (
    <ContestForm org={org} contest={contest}>
      {(props) => (
        <EntryForm {...props} standing={standing} label={label} onDirty={onDirty} />
      )}
    </ContestForm>
  );
}

function EntryForm({
  values: settings,
  busy,
  saved,
  onSave,
  admin,
  standing,
  label,
  onDirty,
}: ContestFormProps & {
  standing: TaskStanding;
  label: string;
  onDirty: (dirty: boolean) => void;
}) {
  const [read] = useState(() => readContest(settings));
  const index = read.values.tasks.findIndex((entry) => entry.id === standing.task.name);
  const [entry, setEntry] = useState(read.values.tasks[index]);
  const timed = (key: 'releaseAt' | 'due' | 'closes') =>
    entry !== undefined && entry[key] !== '';
  const [opensAt, setOpensAt] = useState(() => timed('releaseAt'));
  const [dueAt, setDueAt] = useState(() => timed('due'));
  const [closesAt, setClosesAt] = useState(() => timed('closes'));
  useOpenedField(true, { byItem: false });
  const [sent, setSent] = useState<TaskEntryValues>();
  const changed = JSON.stringify(entry) !== JSON.stringify(read.values.tasks[index]);
  const unsaved = changed && !(saved && sent === entry);
  useEffect(() => onDirty(unsaved), [unsaved, onDirty]);
  useEffect(() => () => onDirty(false), [onDirty]);

  if (entry === undefined) {
    return (
      <BodyText>
        This task is not in the contest’s list of tasks, so it has no timeline here.
      </BodyText>
    );
  }
  const set = (change: Partial<TaskEntryValues>) =>
    setEntry((before) => (before === undefined ? before : { ...before, ...change }));
  const raw = (key: string) => read.rawTimes[`tasks.${String(entry.at)}.${key}`];
  // Marks set where no leaderboard reads them stay in view, to take out.
  const marks = markedLeaderboardCovers(read.values, entry.id) || entry.marks !== '';
  const after: ContestValues = {
    ...read.values,
    tasks: read.values.tasks.map((old, at) => (at === index ? entry : old)),
  };
  const problems = {
    releaseAt: timeProblem(opensAt, entry.releaseAt),
    due: timeProblem(dueAt, entry.due),
    closes: timeProblem(closesAt, entry.closes),
    marks: wholeNumberProblem(entry.marks, '2'),
  };

  return (
    <form
      className={forms.form}
      aria-label={`${label} in this contest`}
      onSubmit={(event) => {
        event.preventDefault();
        setSent(entry);
        onSave((fresh) => writeContest(fresh, read.values, after, { admin }));
      }}
    >
      <FieldBox name="release_at">
        <RadioGroup
          label="Opens"
          value={opensAt ? 'at' : 'with'}
          options={[
            { value: 'with', label: 'When the contest starts' },
            { value: 'at', label: 'At a time' },
          ]}
          onChange={(choice) => {
            setOpensAt(choice === 'at');
            if (choice !== 'at') set({ releaseAt: '' });
          }}
        />
        {opensAt && (
          <TimeField
            label="Opens at"
            value={entry.releaseAt}
            raw={raw('release_at')}
            onChange={(releaseAt) => set({ releaseAt })}
            error={problems.releaseAt}
          />
        )}
      </FieldBox>
      <FieldBox name="due">
        <RadioGroup
          label="Due"
          value={dueAt ? 'at' : 'none'}
          options={[
            { value: 'none', label: 'No due time' },
            { value: 'at', label: 'At a time' },
          ]}
          onChange={(choice) => {
            setDueAt(choice === 'at');
            set({ due: choice === 'at' ? read.values.end : '' });
          }}
        />
        {dueAt && (
          <TimeField
            label="Due at"
            value={entry.due}
            raw={raw('due')}
            onChange={(due) => set({ due })}
            error={problems.due}
            hint="After it, a submission is late."
          />
        )}
      </FieldBox>
      <FieldBox name="closes">
        <RadioGroup
          label="Closes"
          value={closesAt ? 'at' : 'with'}
          options={[
            { value: 'with', label: 'When the contest ends' },
            { value: 'at', label: 'At a time' },
          ]}
          onChange={(choice) => {
            setClosesAt(choice === 'at');
            if (choice !== 'at') set({ closes: '' });
          }}
        />
        {closesAt && (
          <TimeField
            label="Closes at"
            value={entry.closes}
            raw={raw('closes')}
            onChange={(closes) => set({ closes })}
            error={problems.closes}
            hint="The last moment it takes a submission."
          />
        )}
      </FieldBox>
      {marks && (
        <FieldBox name="marks">
          <NumberField
            label="Submissions each contestant may mark"
            value={entry.marks}
            onChange={(value) => set({ marks: value })}
            placeholder="Default"
            hint="From 1 to 10. For the leaderboards that read only the submissions each contestant marks."
            error={problems.marks}
          />
        </FieldBox>
      )}
      <Group gap="xs">
        <Button
          type="submit"
          loading={busy}
          disabled={
            !changed || Object.values(problems).some((problem) => problem !== undefined)
          }
        >
          Save
        </Button>
      </Group>
    </form>
  );
}
