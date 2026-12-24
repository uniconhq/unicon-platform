import { usePlaceMay } from '../../shared/may';
import { useState } from 'react';
import { UnsavedNote } from '@/ui/UnsavedNote';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { Button } from '@/ui/Button';
import { RadioGroup } from '@/ui/RadioGroup';
import { Textarea } from '@/ui/Textarea';
import { TextInput } from '@/ui/TextInput';
import { Group } from '@/ui/layout';
import { ContestForm, type ContestFormProps } from '../../shared/ContestForm';
import { useOpenedField } from '../../shared/opened-field';
import { VISIBILITY_CHOICES } from '../words';
import {
  readContest,
  writeContest,
  type ContestValues,
} from '../../shared/contest-values';
import { Fieldset, NumberField, TimeField } from '../../shared/fields';
import { wholeNumberProblem } from '../../shared/values';
import { FieldBox } from '../../shared/FieldBox';
import classes from '../../shared/forms.module.css';

/** Whether the contest is entered in teams, from its most people in one contestant. */
function teamsOn(values: ContestValues): boolean {
  return values.most !== '' && values.most !== '1';
}

/**
 * The contest's settings that are neither how people enter, its state, its
 * tasks nor its leaderboards. A manager sees the admin's settings and cannot
 * change them.
 */
export function ContestSettings({ org, contest }: { org: string; contest: string }) {
  const manager = usePlaceMay({ kind: 'contest', org, contest }).manage;
  return (
    <ContestForm org={org} contest={contest}>
      {(props) => <SettingsForm {...props} manager={manager} />}
    </ContestForm>
  );
}

function SettingsForm({
  values: settings,
  machines,
  pool,
  busy,
  saved,
  onSave,
  admin,
  manager,
}: ContestFormProps & { manager: boolean }) {
  const [read] = useState(() => readContest(settings));
  const [values, setValues] = useState<ContestValues>(read.values);
  useOpenedField(true);
  const set = <K extends keyof ContestValues>(key: K, value: ContestValues[K]) =>
    setValues((before) => ({ ...before, [key]: value }));
  const raw = (path: string) => read.rawTimes[path];
  // Not told from the number, which is empty or 1 while another is typed.
  const [teams, setTeams] = useState(() => teamsOn(read.values));
  const mostProblem =
    teams && values.most === ''
      ? 'Enter how many people, or choose Alone.'
      : wholeNumberProblem(values.most, '3');
  const fewestProblem = wholeNumberProblem(values.fewest, '2');
  const changed = JSON.stringify(values) !== JSON.stringify(read.values);
  // Once a save of these values went through, leaving loses nothing, even
  // before the settings are read back.
  const [sent, setSent] = useState<ContestValues | null>(null);
  const unsaved = changed && !(saved && sent === values);

  return (
    <form
      className={classes.form}
      aria-label="Contest settings"
      onSubmit={(event) => {
        event.preventDefault();
        setSent(values);
        onSave((fresh) => writeContest(fresh, read.values, values, { admin }));
      }}
    >
      <fieldset
        disabled={!manager}
        role="presentation"
        className={`${classes.held} ${classes.form}`}
      >
        <Fieldset
          legend="Basics"
          note="What the contest is called, and what it is about."
        >
          <FieldBox name="name">
            <TextInput
              label="Name"
              value={values.name}
              onChange={(value) => set('name', value)}
              disabled={!admin}
            />
          </FieldBox>
          <FieldBox name="description">
            <Textarea
              label="Description"
              value={values.description}
              onChange={(value) => set('description', value)}
              readOnly={!admin}
              rows={3}
            />
          </FieldBox>
        </Fieldset>

        <Fieldset
          legend="Who sees it"
          note="Who may enter is set under How people enter."
        >
          <FieldBox name="visibility">
            <RadioGroup
              label="Who sees the contest"
              value={values.visibility}
              options={VISIBILITY_CHOICES}
              onChange={(visibility) => set('visibility', visibility)}
              disabled={!admin}
            />
          </FieldBox>
        </Fieldset>

        <Fieldset legend="Machines" note="Where the contest's gradings run.">
          <FieldBox name="machines">
            <RadioGroup
              label="Where gradings run"
              value={values.machines === '' ? pool : values.machines}
              options={machines.map(({ id, name }) => ({ value: id, label: name }))}
              onChange={(machines) => set('machines', machines)}
              disabled={!admin}
            />
          </FieldBox>
        </Fieldset>

        <Fieldset
          legend="Schedule"
          note="When the contest runs. Each task opens at the start and closes at the end, unless its own timeline in the task list says otherwise."
        >
          <div className={classes.grid}>
            <FieldBox name="start">
              <TimeField
                label="Start"
                value={values.start}
                raw={raw('start')}
                onChange={(value) => set('start', value)}
              />
            </FieldBox>
            <FieldBox name="end">
              <TimeField
                label="End"
                value={values.end}
                raw={raw('end')}
                onChange={(value) => set('end', value)}
              />
            </FieldBox>
          </div>
        </Fieldset>

        <Fieldset
          legend="Teams"
          note={
            read.unreadable.includes('contestants')
              ? 'These settings cannot be read here.'
              : 'Whether people enter alone or in teams. A team registers once and shares its submissions, its extra time and its questions.'
          }
        >
          <FieldBox name="most">
            <RadioGroup
              label="People enter"
              value={teams ? 'teams' : 'alone'}
              options={[
                { value: 'alone', label: 'Alone' },
                { value: 'teams', label: 'In teams' },
              ]}
              onChange={(how) => {
                setTeams(how === 'teams');
                setValues((before) =>
                  how === 'teams'
                    ? {
                        ...before,
                        most:
                          before.most === '' || before.most === '1' ? '3' : before.most,
                      }
                    : { ...before, most: '', fewest: '' },
                );
              }}
            />
          </FieldBox>
          {teams && (
            <>
              <div className={classes.grid}>
                <FieldBox name="most">
                  <NumberField
                    label="Most people in a team"
                    value={values.most}
                    onChange={(value) => set('most', value)}
                    error={mostProblem}
                  />
                </FieldBox>
                <FieldBox name="fewest">
                  <NumberField
                    label="Fewest people in a team"
                    value={values.fewest}
                    onChange={(value) => set('fewest', value)}
                    placeholder="Default"
                    error={fewestProblem}
                  />
                </FieldBox>
              </div>
              <FieldBox name="locks">
                <RadioGroup
                  label="Teams are fixed"
                  description="Until then, members may invite others, rename their team or leave it. After that, only managers can change who is in it."
                  value={values.locks === '' ? 'start' : values.locks}
                  options={[
                    { value: 'start', label: 'When the contest starts' },
                    {
                      value: 'first_submission',
                      label: 'At a team’s first submission',
                    },
                  ]}
                  onChange={(locks) => set('locks', locks)}
                />
              </FieldBox>
            </>
          )}
        </Fieldset>

        {manager && (
          <Group gap="xs">
            <Button
              type="submit"
              loading={busy}
              disabled={!changed || (mostProblem ?? fewestProblem) !== undefined}
            >
              Save settings
            </Button>
            {changed && <UnsavedNote />}
          </Group>
        )}
      </fieldset>
      <LeaveGuard dirty={unsaved} what="Your changes to the settings" />
    </form>
  );
}
