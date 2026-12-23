import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate } from 'react-router';
import { $api, queryView } from '@/api/query';
import type { TakeOut, TaskStanding } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { Modal } from '@/ui/Modal';
import { contestPath } from '@/lib/organiser-paths';
import { usePlaceMay } from '../../shared/may';
import { useContestSettings } from '../../shared/contest-settings';
import { STANDINGS, labelledTitle, useTaskTitles } from '../../shared/task-titles';
import { TaskTimelineForm } from './TaskTimelineForm';
import { TakeOutFoot, TakingOutBody } from './TakeOut';
import { takingOutTitle, type TakingOut } from './take-out';
import { entrySentence } from './timeline';
import shared from '../../shared/organise.module.css';
import classes from './entry.module.css';

export function EntryLine({
  sentence,
  label,
  onOpen,
}: {
  sentence: string;
  /** The task, as "A · sum", for the button's name. */
  label: string;
  onOpen: (() => void) | null;
}) {
  if (onOpen === null) return <span>{sentence}</span>;
  return (
    <button
      type="button"
      className={classes.entryLine}
      aria-label={`Change ${label} in this contest`}
      onClick={onOpen}
    >
      <span>{sentence}</span>
      <span className={classes.change} aria-hidden>
        <span className={classes.dot}>·</span>Change
      </span>
    </button>
  );
}

/**
 * Opened while `standing` is given, on its question to put the task back when
 * `start` says so, as the row's Put back opens it. `onTakenOut` hears what
 * taking the task out did, once the dialog has closed.
 */
export function TaskEntryDialog({
  org,
  contest,
  standing,
  label,
  start = null,
  onClose,
  onTakenOut,
}: {
  org: string;
  contest: string;
  standing: TaskStanding | undefined;
  label: string;
  start?: 'put-back' | null;
  onClose: () => void;
  onTakenOut?: (done: TakeOut) => void;
}) {
  const [asking, setAsking] = useState<TakingOut | null>(null);
  // Each opening starts at the timeline, or at the question the row asked.
  const opened = standing === undefined ? null : `${standing.task.name} ${start ?? ''}`;
  const [shownOpened, setShownOpened] = useState(opened);
  if (shownOpened !== opened) {
    setShownOpened(opened);
    setAsking(start === 'put-back' ? { step: 'put-back' } : null);
  }
  const [dirty, setDirty] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const close = () => {
    setAsking(null);
    setLeaving(false);
    onClose();
  };
  return (
    <Modal
      opened={standing !== undefined}
      onClose={() => (dirty ? setLeaving(true) : close())}
      title={
        asking === null ? `${label} in this contest` : takingOutTitle(asking, label)
      }
    >
      {standing !== undefined &&
        (asking !== null ? (
          <TakingOutBody
            org={org}
            contest={contest}
            task={standing.task.name}
            label={label}
            asking={asking}
            onAsk={setAsking}
            onDone={(done) => {
              close();
              if (done !== 'put-back') onTakenOut?.(done);
            }}
            onCancel={() => (start === null ? setAsking(null) : close())}
          />
        ) : (
          <div className={shared.stack}>
            <TaskTimelineForm
              key={standing.task.name}
              org={org}
              contest={contest}
              standing={standing}
              label={label}
              onDirty={setDirty}
            />
            <LeaveGuard dirty={dirty} what="Your changes to the timeline" />
            <ConfirmDialog
              opened={leaving}
              onClose={() => setLeaving(false)}
              title="Close without saving?"
              confirm="Close without saving"
              cancel="Stay"
              variant="danger"
              onConfirm={close}
            >
              <BodyText>
                Your changes to the timeline are not saved. Closing loses them.
              </BodyText>
            </ConfirmDialog>
            <div className={classes.foot}>
              <TakeOutFoot standing={standing} label={label} onAsk={setAsking} />
            </div>
          </div>
        ))}
    </Modal>
  );
}

/**
 * Where a task stands in its contest, under the task's title on its own
 * page: "In Sample contest: open for the whole contest · Change". Someone
 * whose role is at this task alone is refused the contest's list of tasks,
 * and sees no line.
 */
export function TaskInContest({
  org,
  contest,
  task,
  readOnly = false,
}: {
  org: string;
  contest: string;
  task: string;
  /** Says it without Change, as a summary does. */
  readOnly?: boolean;
}) {
  const path = { org, contest };
  const view = queryView(
    $api.useQuery('get', STANDINGS, { params: { path } }, { retry: false }),
  );
  const standing =
    view.state === 'ready'
      ? view.data.find((found) => found.task.name === task)
      : undefined;
  if (standing === undefined) return null;
  return (
    <EntryOfTask org={org} contest={contest} standing={standing} readOnly={readOnly} />
  );
}

function EntryOfTask({
  org,
  contest,
  standing,
  readOnly,
}: {
  org: string;
  contest: string;
  standing: TaskStanding;
  readOnly: boolean;
}) {
  const manages = usePlaceMay({ kind: 'contest', org, contest }).manage;
  const settings = useContestSettings(org, contest);
  const titles = useTaskTitles(org, contest, [standing.task.name]);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  if (settings.state !== 'ready') return null;
  const values = settings.data?.values ?? null;
  const name = values === null || values.name.trim() === '' ? contest : values.name;
  const label = labelledTitle(standing, titles);
  const close = () => {
    setOpen(false);
    void queryClient.invalidateQueries({
      queryKey: $api.queryOptions('get', STANDINGS, {
        params: { path: { org, contest } },
      }).queryKey,
    });
  };
  return (
    <div className={classes.inContest}>
      <span>
        In {name}
        {standing.withdrawn && ', withdrawn'}:
      </span>
      <EntryLine
        sentence={entrySentence(standing, values)}
        label={label}
        onOpen={manages && !readOnly ? () => setOpen(true) : null}
      />
      <TaskEntryDialog
        org={org}
        contest={contest}
        standing={open ? standing : undefined}
        label={label}
        onClose={close}
        onTakenOut={(done) => {
          // A removed task is gone, so its page goes with it.
          if (done === 'remove') void navigate(contestPath(org, contest));
        }}
      />
    </div>
  );
}
