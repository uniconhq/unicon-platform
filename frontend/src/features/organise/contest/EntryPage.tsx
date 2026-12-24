import { useState } from 'react';
import type { EntryDefaults } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { UnsavedNote } from '@/ui/UnsavedNote';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { Checkbox } from '@/ui/Checkbox';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { PageLink } from '@/ui/PageLink';
import { RadioGroup } from '@/ui/RadioGroup';
import { TextInput } from '@/ui/TextInput';
import { Group } from '@/ui/layout';
import { useContestParams } from '@/lib/route-params';
import { CONTEST_SECTIONS, contestSectionPath, sectionOf } from '@/lib/sections';
import {
  readContest,
  writeContest,
  type ContestValues,
} from '../shared/contest-values';
import { Fieldset, NumberField, TimeField } from '../shared/fields';
import { timeProblem } from '../shared/times';
import { approvesAtOnce, defaultWays, newSignup, type WayValues } from '../shared/ways';
import { InvitesSection } from '../invites/InvitesSection';
import { usePlaceMay } from '../shared/may';
import { SectionPage } from '../shared/SectionPage';
import { ContestForm, type ContestFormProps } from '../shared/ContestForm';
import { useOpenedField } from '../shared/opened-field';
import { wholeNumberProblem } from '../shared/values';
import { viewFilePath } from '../shared/contest-places';
import { FieldBox } from '../shared/FieldBox';
import shared from '../shared/organise.module.css';
import forms from '../shared/forms.module.css';
import classes from './contest.module.css';

type Signup = Extract<WayValues, { kind: 'signup' }>;

/** The conditions ticked on a sign-up, which an empty field does not untick. */
type Ticks = { code: boolean; domains: boolean };

const NO_TICKS: Ticks = { code: false, domains: false };

function ticksOf(way: WayValues): Ticks {
  return way.kind === 'signup'
    ? { code: way.code !== '', domains: way.domains !== '' || way.emailPattern !== '' }
    : NO_TICKS;
}

/** The first way a new contest starts from, by what its organiser picks. */
const STARTERS: { label: string; ways: WayValues[]; ticks: Ticks }[] = [
  {
    label: 'Anyone can sign up',
    ways: [newSignup()],
    ticks: NO_TICKS,
  },
  {
    label: 'Organiser invite',
    ways: [{ kind: 'invite', approval: '' }],
    ticks: NO_TICKS,
  },
  {
    label: 'Contest code',
    ways: [newSignup({ code: '' })],
    ticks: { ...NO_TICKS, code: true },
  },
  {
    label: 'Email domain',
    ways: [newSignup()],
    ticks: { ...NO_TICKS, domains: true },
  },
];

const APPROVAL = [
  { value: 'auto', label: 'Approved straight away' },
  { value: 'manual', label: 'A manager approves each one' },
];

/** A ticked condition left empty, which the settings have no place for. */
function problemsOf(ways: WayValues[], ticks: Ticks[]): string[] {
  return ways.flatMap((way, at) => {
    if (way.kind !== 'signup') return [];
    const tick = ticks[at] ?? ticksOf(way);
    return [
      ...(tick.code && way.code.trim() === ''
        ? [`Way in ${String(at + 1)}: enter its code, or untick “Needs a code”.`]
        : []),
      ...(tick.domains && way.domains.trim() === '' && way.emailPattern.trim() === ''
        ? [
            `Way in ${String(at + 1)}: enter at least one domain, or untick “Only email addresses at these domains”.`,
          ]
        : []),
    ];
  });
}

/** Invites list and make the contest's invites right in the card, once the way is saved. */
function WayCard({
  way,
  defaults,
  index,
  ticks,
  saved,
  disabled,
  org,
  contest,
  manages,
  onChange,
  onRemove,
}: {
  way: WayValues;
  defaults: EntryDefaults;
  index: number;
  ticks: Ticks;
  saved: boolean;
  disabled: boolean;
  org: string;
  contest: string;
  manages: boolean;
  onChange: (way: WayValues, ticks: Ticks) => void;
  onRemove: () => void;
}) {
  const [asking, setAsking] = useState(false);
  const title =
    way.kind === 'invite'
      ? 'People you invite'
      : way.name.trim() === ''
        ? 'Sign-up'
        : `Sign-up: ${way.name.trim()}`;
  const signup = (change: Partial<Signup>, ticked: Partial<Ticks> = {}) => {
    if (way.kind === 'signup') onChange({ ...way, ...change }, { ...ticks, ...ticked });
  };

  return (
    <li data-item={index}>
      <FieldBox name="way">
        <Fieldset legend={title}>
          <FieldBox name="approval">
            <RadioGroup
              label="Approval"
              value={approvesAtOnce(way, defaults) ? 'auto' : 'manual'}
              options={APPROVAL}
              onChange={(approval) => onChange({ ...way, approval }, ticks)}
              disabled={disabled}
            />
          </FieldBox>
          {way.kind === 'invite' ? (
            saved ? (
              <InvitesSection
                place={{ kind: 'contest', org, contest }}
                audience="contestants"
                manages={manages}
                giveAdmin={false}
              />
            ) : (
              <BodyText tone="secondary">
                Save first, then invite people by username or email address here.
              </BodyText>
            )
          ) : (
            <>
              <BodyText tone="secondary">
                People register themselves. With nothing ticked below, anyone with an
                account can.
              </BodyText>
              <FieldBox name="name">
                <TextInput
                  label="Name of this sign-up"
                  description="Optional. Shown beside each person who came in this way: to you on the Contestants page, and to their teammates."
                  placeholder="Such as NUS students"
                  value={way.name}
                  onChange={(name) => signup({ name })}
                  disabled={disabled}
                />
              </FieldBox>
              <FieldBox name="code">
                <Checkbox
                  label="Needs a code"
                  checked={ticks.code}
                  onChange={(code) => signup(code ? {} : { code: '' }, { code })}
                  disabled={disabled}
                />
                {ticks.code && (
                  <TextInput
                    label="Code"
                    description="People type it to register. Give it to those it is for."
                    value={way.code}
                    onChange={(code) => signup({ code })}
                    disabled={disabled}
                  />
                )}
              </FieldBox>
              <FieldBox name="domains">
                <Checkbox
                  label="Only email addresses at these domains"
                  checked={ticks.domains}
                  onChange={(domains) =>
                    signup(domains ? {} : { domains: '', emailPattern: '' }, {
                      domains,
                    })
                  }
                  disabled={disabled}
                />
                {ticks.domains && (
                  <>
                    <TextInput
                      label="Email domains"
                      description="Separate them with commas. Only confirmed addresses count. u.nus.edu lets in addresses at u.nus.edu alone; *.nus.edu.sg lets in nus.edu.sg and every domain under it, such as comp.nus.edu.sg."
                      placeholder="u.nus.edu"
                      value={way.domains}
                      onChange={(domains) => signup({ domains })}
                      disabled={disabled}
                    />
                    <details className={classes.advanced}>
                      <summary>Advanced</summary>
                      <FieldBox name="email_pattern">
                        <TextInput
                          label="Email pattern"
                          description="A regular expression a confirmed address must match, ignoring case, as well as the domains."
                          value={way.emailPattern}
                          onChange={(emailPattern) => signup({ emailPattern })}
                          disabled={disabled}
                        />
                      </FieldBox>
                    </details>
                  </>
                )}
              </FieldBox>
            </>
          )}
          {!disabled && (
            <Group gap="xs">
              <Button
                size="xs"
                variant="danger"
                label={`Remove ${title}`}
                onClick={() => setAsking(true)}
              >
                Remove this way
              </Button>
            </Group>
          )}
          <ConfirmDialog
            opened={asking}
            onClose={() => setAsking(false)}
            title={`Remove ${title}?`}
            confirm="Remove"
            variant="danger"
            onConfirm={() => {
              setAsking(false);
              onRemove();
            }}
          >
            <BodyText>
              Nobody new comes in this way once it is saved. Those already in stay.
            </BodyText>
          </ConfirmDialog>
        </Fieldset>
      </FieldBox>
    </li>
  );
}

/**
 * The ways in, or a choice of four to start from while none is written: the
 * server's default is then anyone signing up.
 */
function WaysIn({
  ways,
  ticks,
  onChange,
  disabled,
  ...card
}: {
  ways: WayValues[] | null;
  /** One for each of `ways`, in its order. */
  ticks: Ticks[];
  onChange: (ways: WayValues[], ticks: Ticks[]) => void;
  disabled: boolean;
  defaults: EntryDefaults;
  saved: boolean;
  org: string;
  contest: string;
  manages: boolean;
}) {
  if (ways === null) {
    return (
      <Fieldset legend="Ways in">
        <div className={classes.starters} role="group" aria-label="Start from">
          {STARTERS.map((starter, at) => (
            <Button
              key={starter.label}
              variant={at === 0 ? 'primary' : 'secondary'}
              disabled={disabled}
              onClick={() => onChange(starter.ways, [starter.ticks])}
            >
              {starter.label}
            </Button>
          ))}
        </div>
      </Fieldset>
    );
  }
  return (
    <Fieldset legend="Ways in">
      {ways.length === 0 ? (
        <div className={shared.panel} role="alert">
          <BodyText>Nobody can register: the contest has no way in. Add one.</BodyText>
        </div>
      ) : (
        <ol className={forms.entries} aria-label="Ways in">
          {ways.map((way, index) => (
            <WayCard
              {...card}
              key={index}
              way={way}
              index={index}
              ticks={ticks[index] ?? NO_TICKS}
              disabled={disabled}
              onChange={(next, nextTicks) =>
                onChange(ways.with(index, next), ticks.with(index, nextTicks))
              }
              onRemove={() =>
                onChange(ways.toSpliced(index, 1), ticks.toSpliced(index, 1))
              }
            />
          ))}
        </ol>
      )}
      {!disabled && (
        <Group gap="xs">
          <Button
            size="xs"
            variant="secondary"
            onClick={() => onChange([...ways, newSignup()], [...ticks, NO_TICKS])}
          >
            Add a sign-up
          </Button>
          {!ways.some((way) => way.kind === 'invite') && (
            <Button
              size="xs"
              variant="secondary"
              onClick={() =>
                onChange(
                  [...ways, { kind: 'invite', approval: '' }],
                  [...ticks, NO_TICKS],
                )
              }
            >
              Add invites
            </Button>
          )}
        </Group>
      )}
    </Fieldset>
  );
}

type SetValue = <K extends keyof ContestValues>(
  key: K,
  value: ContestValues[K],
) => void;

/** Whether registration opens and closes at a time, chosen before the time is typed. */
type AtTime = { opens: boolean; closes: boolean };

function RegistrationTimes({
  values,
  rawTimes,
  atTime,
  onAtTime,
  set,
  disabled,
}: {
  values: ContestValues;
  rawTimes: Record<string, string>;
  atTime: AtTime;
  onAtTime: (change: Partial<AtTime>) => void;
  set: SetValue;
  disabled: boolean;
}) {
  return (
    <Fieldset
      legend="When"
      note="Registration is only ever open while the contest is open and before it ends."
    >
      <FieldBox name="opens">
        <RadioGroup
          label="Registration opens"
          value={atTime.opens ? 'at' : 'open'}
          options={[
            { value: 'open', label: 'When the contest is opened' },
            { value: 'at', label: 'At a time' },
          ]}
          onChange={(choice) => {
            onAtTime({ opens: choice === 'at' });
            if (choice !== 'at') set('opens', '');
          }}
          disabled={disabled}
        />
        {atTime.opens && (
          <TimeField
            label="Opens at"
            value={values.opens}
            raw={rawTimes['registration.opens']}
            onChange={(opens) => set('opens', opens)}
            error={timeProblem(atTime.opens, values.opens)}
            disabled={disabled}
          />
        )}
      </FieldBox>
      <FieldBox name="closes">
        <RadioGroup
          label="Registration closes"
          value={atTime.closes ? 'at' : 'end'}
          options={[
            { value: 'end', label: 'When the contest ends' },
            { value: 'at', label: 'At a time' },
          ]}
          onChange={(choice) => {
            onAtTime({ closes: choice === 'at' });
            if (choice === 'at' && values.closes === '') set('closes', values.start);
            if (choice !== 'at') set('closes', '');
          }}
          disabled={disabled}
        />
        {atTime.closes && (
          <TimeField
            label="Closes at"
            value={values.closes}
            raw={rawTimes['registration.closes']}
            onChange={(closes) => set('closes', closes)}
            error={timeProblem(atTime.closes, values.closes)}
            hint="Starts at the contest’s start. Closing registration then keeps late contestants out."
            disabled={disabled}
          />
        )}
      </FieldBox>
    </Fieldset>
  );
}

/**
 * A sign-up on a contest only its contestants see is warned of, since nobody can
 * find it to sign up.
 */
function EntryForm({
  values: settings,
  defaults,
  busy,
  saved,
  onSave,
  admin,
  org,
  contest,
  manages,
}: ContestFormProps & {
  admin: boolean;
  org: string;
  contest: string;
  manages: boolean;
}) {
  const [read] = useState(() => readContest(settings));
  const [values, setValues] = useState<ContestValues>(read.values);
  const savedWays = read.values.ways ?? [];
  const [ticks, setTicks] = useState<Ticks[]>(() => savedWays.map(ticksOf));
  const [atTime, setAtTime] = useState<AtTime>({
    opens: read.values.opens !== '',
    closes: read.values.closes !== '',
  });
  useOpenedField(true);
  const set: SetValue = (key, value) =>
    setValues((before) => ({ ...before, [key]: value }));
  const locked = !admin;
  const unreadable =
    read.unreadable.includes('registration') || read.unreadable.includes('ways');
  const ways = values.ways ?? defaultWays(defaults);
  const changed = JSON.stringify(values) !== JSON.stringify(read.values);
  const problems = problemsOf(ways, ticks);
  const [sent, setSent] = useState<ContestValues | null>(null);
  const unsaved = changed && !(saved && sent === values);
  const capacityProblem = wholeNumberProblem(values.capacity, '1000');
  const timesWrong = (['opens', 'closes'] as const).some(
    (key) => timeProblem(atTime[key], values[key]) !== undefined,
  );

  if (unreadable) {
    return (
      <BodyText>
        How people enter cannot be read here. Check the contest’s stored settings.
      </BodyText>
    );
  }

  return (
    <div className={forms.form} role="group" aria-label="How people enter">
      {values.visibility === 'hidden' && ways.some(({ kind }) => kind === 'signup') && (
        <div className={shared.panel} role="note">
          <BodyText>
            Only contestants and organisers can see this contest, so nobody can find it
            to sign up. Change who sees it in Settings, or invite people instead.
          </BodyText>
        </div>
      )}

      <WaysIn
        ways={values.ways}
        ticks={ticks}
        onChange={(next, nextTicks) => {
          set('ways', next);
          setTicks(nextTicks);
        }}
        defaults={defaults}
        saved={savedWays.some((way) => way.kind === 'invite')}
        disabled={locked}
        org={org}
        contest={contest}
        manages={manages}
      />

      <RegistrationTimes
        values={values}
        rawTimes={read.rawTimes}
        atTime={atTime}
        onAtTime={(change) => setAtTime({ ...atTime, ...change })}
        set={set}
        disabled={locked}
      />

      <Fieldset legend="Limit">
        <FieldBox name="capacity">
          <NumberField
            label="Max number of contestants"
            value={values.capacity}
            onChange={(capacity) => set('capacity', capacity)}
            placeholder="No limit"
            error={capacityProblem}
            disabled={locked}
          />
        </FieldBox>
      </Fieldset>

      {problems.length > 0 && (
        <ul className={shared.named} aria-label="To fix before saving">
          {problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      )}
      {!locked && (
        <Group gap="xs">
          <Button
            loading={busy}
            disabled={
              !changed ||
              problems.length > 0 ||
              timesWrong ||
              capacityProblem !== undefined
            }
            onClick={() => {
              setSent(values);
              onSave((fresh) => writeContest(fresh, read.values, values, { admin }));
            }}
          >
            Save how people enter
          </Button>
          {changed && <UnsavedNote />}
        </Group>
      )}
      <LeaveGuard dirty={unsaved} what="Your changes to how people enter" />
    </div>
  );
}

export function ContestEntryPage() {
  const { org, contest } = useContestParams();
  const may = usePlaceMay({ kind: 'contest', org, contest });
  const manages = may.manage;
  return (
    <SectionPage
      place={{ kind: 'contest', org, contest }}
      allowed={may.edit_admin_settings}
      section={sectionOf(CONTEST_SECTIONS, 'entry')}
      links={
        <>
          <PageLink to={contestSectionPath(org, contest, 'contestants')}>
            Contestants
          </PageLink>
          <PageLink to={viewFilePath(org, contest)}>View file</PageLink>
        </>
      }
    >
      <Card>
        <ContestForm org={org} contest={contest}>
          {(props) => (
            <EntryForm {...props} org={org} contest={contest} manages={manages} />
          )}
        </ContestForm>
      </Card>
    </SectionPage>
  );
}
