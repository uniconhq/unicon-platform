import type { FeedEntry, Rejudged } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { PageLink } from '@/ui/PageLink';
import { Group } from '@/ui/layout';
import { contestSectionPath } from '@/lib/sections';
import { counted } from '@/lib/counted';
import { submitterOf } from './feed';
import { regradeSearch } from './regrades';
import type { Asking } from './use-grading-actions';
import shared from '../shared/organise.module.css';

/** The most characters the sentence a cancel gives its contestant may run to.
 * */
const REASON_MAX = 500;

/**
 * Retry is drawn as the thing to do for a system error. Each action is
 * greyed where the feed says it may not be done, giving the feed's reason.
 */
export function AttemptActions({
  task,
  entry,
  name,
  onAsk,
}: {
  task: string;
  entry: FeedEntry;
  name: string;
  onAsk: (asking: Asking) => void;
}) {
  const { may } = entry;
  return (
    <Group gap={6} align="stretch">
      <Button
        size="xs"
        variant={entry.grading.status === 'system_error' ? 'primary' : 'secondary'}
        label={`Retry ${name}`}
        refused={may.retry}
        onClick={() => onAsk({ kind: 'retry', task, entry })}
      >
        Retry
      </Button>
      <Button
        size="xs"
        variant="secondary"
        label={`Score ${name} again`}
        refused={may.score_again}
        onClick={() => onAsk({ kind: 'score', task, entry })}
      >
        Score again
      </Button>
      <Button
        size="xs"
        variant="secondary"
        label={`Cancel ${name}`}
        refused={may.cancel}
        onClick={() => onAsk({ kind: 'cancel', task, entry, reason: '' })}
      >
        Cancel
      </Button>
    </Group>
  );
}

/** A cancel that leaves an earlier result standing ends only the attempt. */
function endsAttempt(asking: Asking): boolean {
  return asking.kind === 'cancel' && asking.entry.grading.last_good !== null;
}

function contestantOf(entry: FeedEntry): string {
  return entry.by.contestant_name ?? entry.by.username ?? 'the contestant';
}

/** "Grade submission 2 again?" */
function titleOf(asking: Asking): string {
  if (asking.kind === 'rejudge') {
    return asking.choose !== undefined || asking.task === ''
      ? 'Grade every submission to a task again?'
      : `Grade every submission to ${asking.title} again?`;
  }
  const number = String(asking.entry.grading.submission_number);
  if (asking.kind === 'retry') return `Grade submission ${number} again?`;
  if (asking.kind === 'score') return `Score submission ${number} again?`;
  return endsAttempt(asking)
    ? `Keep submission ${number}’s earlier result?`
    : `Cancel submission ${number}?`;
}

function confirmOf(asking: Asking): string {
  if (asking.kind === 'rejudge') return 'Rejudge';
  if (asking.kind === 'retry') return 'Grade it again';
  if (asking.kind === 'score') return 'Score it again';
  return endsAttempt(asking) ? 'Keep the earlier result' : 'Cancel the submission';
}

/**
 * What confirming does: what runs, on which version of the task, why one
 * would, and what the contestant and the leaderboards see meanwhile.
 */
function Consequence({ asking }: { asking: Asking }) {
  if (asking.kind === 'rejudge') {
    const task = asking.task === '' ? 'the task' : asking.title;
    return (
      <>
        {asking.task === '' && <BodyText>Choose the task to rejudge.</BodyText>}
        <BodyText>
          Every submission to {task} is graded again on the task as it is now. Use it
          after you change the task.
        </BodyText>
        <BodyText tone="secondary">
          Everyone keeps seeing the old results until the new ones are ready.
        </BodyText>
      </>
    );
  }
  const { grading } = asking.entry;
  const contestant = contestantOf(asking.entry);
  const submission = `${submitterOf(asking.entry.by)}'s submission ${String(grading.submission_number)}`;
  if (asking.kind === 'retry' && grading.retry_limit !== null) {
    return (
      <OverLimitRetry
        asking={asking}
        submission={submission}
        limit={grading.retry_limit}
      />
    );
  }
  if (asking.kind === 'score') {
    return (
      <>
        <BodyText>
          The values the task’s programs work out for {submission} to {asking.task} are
          worked out again from this grading’s runs. The grading itself does not run
          again. For when scoring went wrong, such as a program that failed on Unicon’s
          side.
        </BodyText>
        <BodyText tone="secondary">
          Until the new scores are in, {contestant} and the leaderboards keep seeing the
          current ones. If the new scoring fails, its values wait until it is scored
          again.
        </BodyText>
      </>
    );
  }
  if (asking.kind === 'retry') {
    const standing = grading.status === 'done' || grading.last_good !== null;
    return (
      <>
        <BodyText>
          {submission} to {asking.task} runs again on the same version of the task it
          was graded on (publication {grading.publication}). For when the grading itself
          went wrong, such as one that failed on Unicon’s side. To grade it against the
          task as it is now, rejudge the task.
        </BodyText>
        <BodyText tone="secondary">
          {grading.status === 'done'
            ? 'The new result replaces this one.'
            : 'The new result counts in place of this grading, which has none.'}{' '}
          This one stays in the list, marked as replaced.
        </BodyText>
        {standing && (
          <BodyText tone="secondary">
            Until the new run finishes, {contestant} and the leaderboards keep seeing
            the current result.
          </BodyText>
        )}
      </>
    );
  }
  return (
    <>
      {grading.last_good === null ? (
        <BodyText>
          {submission} to {asking.task} is not graded. {contestant} reads the sentence
          below in place of a result, and the submission no longer counts towards the
          task’s limit on submissions.
        </BodyText>
      ) : (
        <BodyText>
          The grading of {submission} to {asking.task} that failed is stopped, and the
          submission keeps the result it had, which {contestant} and the leaderboards go
          on seeing.
        </BodyText>
      )}
      <BodyText tone="secondary">
        This is final: neither a retry nor a rejudge grades it again.
      </BodyText>
    </>
  );
}

/**
 * A retry of a submission with no result that would end over the limit: its
 * contestant has as many submissions with a result as the task takes, so the
 * retry grades nothing and the submission ends not graded. It is asked all
 * the same, since room may open before it runs.
 */
function OverLimitRetry({
  asking,
  submission,
  limit,
}: {
  asking: Extract<Asking, { kind: 'retry' }>;
  submission: string;
  limit: number;
}) {
  const contestant = contestantOf(asking.entry);
  return (
    <>
      <BodyText>
        A retry now ends not graded: {contestant} has reached the limit of{' '}
        {counted(limit, 'submission')} for {asking.task}, counting their submissions
        with a result, those waiting that are not delayed, and the delayed ones made
        before this one.
      </BodyText>
      <BodyText tone="secondary">
        {submission} then has no result and counts on no leaderboard, and {contestant}{' '}
        reads that they had reached the limit. A delayed submission is graded only while
        its contestant has room under the limit, so their earliest submissions are the
        ones that count.
      </BodyText>
    </>
  );
}

const REFUSED_HEADING: Record<Asking['kind'], string> = {
  cancel: 'Couldn’t cancel',
  retry: 'Couldn’t retry',
  score: 'Couldn’t score again',
  rejudge: 'Couldn’t rejudge',
};

function CancelReason({
  asking,
  pending,
  onChange,
}: {
  asking: Extract<Asking, { kind: 'cancel' }>;
  pending: boolean;
  onChange: (asking: Asking) => void;
}) {
  const unread = asking.entry.grading.last_good !== null;
  return (
    <TextInput
      label={unread ? 'Why it was cancelled' : 'What the contestant reads'}
      description={`One sentence, at most ${String(REASON_MAX)} characters, ${
        unread
          ? 'kept with the grading for the organisers.'
          : 'shown with the submission.'
      }`}
      value={asking.reason}
      onChange={(reason) => onChange({ ...asking, reason })}
      readOnly={pending}
      required
    />
  );
}

/** Keeps a refusal, and closes once the change has gone through. */
export function AskingDialog({
  asking,
  pending,
  error,
  onChange,
  onConfirm,
  onClose,
}: {
  asking: Asking | null;
  pending: boolean;
  error: unknown;
  onChange: (asking: Asking) => void;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <ConfirmDialog
      opened={asking !== null}
      onClose={onClose}
      title={asking === null ? '' : titleOf(asking)}
      confirm={asking === null ? '' : confirmOf(asking)}
      cancel="Not now"
      variant={asking?.kind === 'cancel' ? 'danger' : 'primary'}
      loading={pending}
      disabled={
        (asking?.kind === 'cancel' && asking.reason.trim() === '') ||
        (asking?.kind === 'rejudge' && asking.task === '')
      }
      error={error}
      refused={asking === null ? undefined : REFUSED_HEADING[asking.kind]}
      onConfirm={onConfirm}
    >
      {asking !== null && (
        <>
          {asking.kind === 'rejudge' && asking.choose !== undefined && (
            <Select
              label="Task"
              value={asking.task}
              placeholder="Choose a task"
              options={asking.choose}
              onChange={(task) =>
                onChange({
                  ...asking,
                  task,
                  title:
                    asking.choose?.find((found) => found.value === task)?.label ?? task,
                })
              }
            />
          )}
          <Consequence asking={asking} />
          {asking.kind === 'cancel' && (
            <CancelReason asking={asking} pending={pending} onChange={onChange} />
          )}
        </>
      )}
    </ConfirmDialog>
  );
}

/**
 * What a rejudge did: how many it queued, cancelled and left running, how
 * many ended not graded since their contestants had reached the task's limit,
 * and the way to what it changes.
 */
export function RejudgeOutcome({
  path,
  title,
  rejudged,
}: {
  path: { org: string; contest: string };
  title: string;
  rejudged: Rejudged;
}) {
  return (
    <div className={shared.panel} role="status">
      <BodyText>
        {title} rejudged against publication {rejudged.publication}:{' '}
        {counted(rejudged.queued, 'attempt')} queued.
      </BodyText>
      {rejudged.cancelled > 0 && (
        <BodyText tone="secondary">
          {counted(rejudged.cancelled, 'attempt')} against an older publication
          cancelled first.
        </BodyText>
      )}
      {rejudged.left_running > 0 && (
        <BodyText tone="secondary">
          {counted(rejudged.left_running, 'attempt')} already grading against it left to
          finish.
        </BodyText>
      )}
      {rejudged.over_limit > 0 && (
        <BodyText tone="secondary">
          {rejudged.over_limit === 1
            ? '1 submission ended not graded, since its contestant had reached the task’s limit on submissions.'
            : `${String(rejudged.over_limit)} submissions ended not graded, since their contestants had reached the task’s limit on submissions.`}
        </BodyText>
      )}
      {rejudged.regrade !== null && (
        <PageLink
          to={`${contestSectionPath(path.org, path.contest, 'gradings')}?${regradeSearch(rejudged.regrade, null)}`}
        >
          See what the rejudge changes
        </PageLink>
      )}
    </div>
  );
}
