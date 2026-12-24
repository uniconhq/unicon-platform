import { useState, type SubmitEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useChange } from '@/api/change';
import { toApiError } from '@/api/problem';
import { queryView } from '@/api/query';
import type { Announcement, AnnouncementText } from '@/api/schema';
import { useSendKey } from '@/api/send-key';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { SectionTitle } from '@/ui/SectionTitle';
import { TextInput } from '@/ui/TextInput';
import { Textarea } from '@/ui/Textarea';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { useContestantName } from '../contestants/contestants';
import { ChangedMeanwhile, SAVE_OVER } from '../shared/ChangedMeanwhile';
import { usePlaceMay } from '../shared/may';
import { nowOf } from '../shared/refusals';
import { announcementAnchor } from '@/ui/threads/anchors';
import { AnnouncementContent } from '@/ui/threads/ThreadParts';
import { itemClass } from '@/ui/threads/item-class';
import {
  announcementsQuery,
  useAnnouncementChanges,
  type AnnouncementPlace,
} from './announcements';
import classes from '@/ui/threads/threads.module.css';
import { Group, Stack } from '@/ui/layout';

const CHANGED = 'announcement_changed';
const BEHIND = new Set([CHANGED]);

/**
 * The one form for posting an announcement and for editing one. It sends
 * once at a time, until the list has been read again. An edit goes over what
 * was `seen`: what it said as the edit began, or as last shown since, not
 * what the page has read meanwhile.
 */
function Composer({
  label,
  initial,
  onSend,
  onChanged,
  onCancel,
}: {
  label: string;
  initial: AnnouncementText;
  onSend: (text: AnnouncementText, seen: AnnouncementText) => Promise<void>;
  onChanged: () => Promise<void>;
  onCancel?: () => void;
}) {
  const [title, setTitle] = useState(initial.title);
  const [body, setBody] = useState(initial.body);
  const [seen, setSeen] = useState(initial);
  const change = useChange({ reread: onChanged, behind: BEHIND });
  const sending = change.pending !== null;
  const now = nowOf<AnnouncementText>(change.error, CHANGED);

  const send = async (event: SubmitEvent) => {
    event.preventDefault();
    const outcome = await change.run('send', () => onSend({ title, body }, seen));
    if (outcome.ok) {
      setTitle(initial.title);
      setBody(initial.body);
    } else setSeen(nowOf<AnnouncementText>(outcome.error, CHANGED) ?? seen);
  };

  return (
    <form
      className={classes.form}
      onSubmit={(event) => void send(event)}
      aria-label={label}
    >
      <TextInput
        label="Title"
        value={title}
        onChange={setTitle}
        required
        readOnly={sending}
      />
      <Textarea
        label="Text"
        value={body}
        onChange={setBody}
        rows={4}
        required
        readOnly={sending}
      />
      {now !== null ? (
        <ChangedMeanwhile
          error={toApiError(change.error)}
          now={[
            { label: 'Title now', value: now.title },
            { label: 'Text now', value: now.body, rows: 4 },
          ]}
        />
      ) : (
        change.error !== null && (
          <ErrorBlock error={change.error} compact heading="Couldn’t save" />
        )
      )}
      <Group gap={8}>
        <Button type="submit" loading={sending}>
          {now === null ? label : SAVE_OVER}
        </Button>
        {onCancel !== undefined && (
          <Button variant="secondary" disabled={sending} onClick={onCancel}>
            Cancel
          </Button>
        )}
      </Group>
      <LeaveGuard
        dirty={title !== seen.title || body !== seen.body}
        what="Your changes to the announcement"
      />
    </form>
  );
}

/**
 * Close asks first, saying what contestants will then see, on the contest's
 * page or the task's (`where`), and, for a public answer, that its asker
 * loses the answer.
 */
function Managed({
  announcement,
  manages,
  where,
  changes,
  onChanged,
}: {
  announcement: Announcement;
  manages: boolean;
  where: string;
  changes: ReturnType<typeof useAnnouncementChanges>;
  onChanged: () => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [closing, setClosing] = useState(false);
  const change = useChange({ reread: onChanged });
  const name = announcement.title;
  const answers = announcement.answers;
  const asker = useContestantName(
    announcement.where.org,
    answers === null ? null : announcement.where.contest,
    answers?.asker ?? '',
  );

  const close = async () => {
    const outcome = await change.run('close', () => changes.close(announcement.number));
    if (outcome.ok) setClosing(false);
  };

  if (editing) {
    return (
      <li className={classes.item}>
        <Composer
          label={`Save ${name}`}
          initial={{ title: announcement.title, body: announcement.body }}
          onSend={async (text, seen) => {
            await changes.edit(announcement.number, { ...text, seen });
            setEditing(false);
          }}
          onChanged={onChanged}
          onCancel={() => setEditing(false)}
        />
      </li>
    );
  }
  return (
    <li
      className={itemClass(announcement)}
      id={announcementAnchor({
        task: announcement.where.task,
        number: announcement.number,
      })}
    >
      <AnnouncementContent announcement={announcement} />
      {manages && !announcement.closed && (
        <Group gap={8}>
          <Button
            size="xs"
            variant="secondary"
            label={`Edit ${name}`}
            onClick={() => setEditing(true)}
          >
            Edit
          </Button>
          <Button
            size="xs"
            variant="secondary"
            label={`Close ${name}`}
            onClick={() => {
              change.dismiss();
              setClosing(true);
            }}
          >
            Close
          </Button>
        </Group>
      )}
      {manages && announcement.closed && (
        <Group gap={8}>
          <Button
            size="xs"
            variant="secondary"
            label={`Reopen ${name}`}
            loading={change.pending === 'reopen'}
            onClick={() =>
              void change.run('reopen', () => changes.reopen(announcement.number))
            }
          >
            Reopen
          </Button>
        </Group>
      )}
      {change.error !== null && !closing && (
        <ErrorBlock error={change.error} compact heading="Couldn’t save" />
      )}
      <ConfirmDialog
        opened={closing}
        onClose={() => setClosing(false)}
        title="Close this announcement?"
        confirm="Close it"
        cancel="Not now"
        loading={change.pending === 'close'}
        onConfirm={() => void close()}
      >
        <BodyText>
          Contestants will no longer see &ldquo;{name}&rdquo; on {where}. Those who have
          read it are not told it was closed.
        </BodyText>
        {announcement.answers_question && (
          <BodyText>
            {answers === null
              ? 'It answers a question, which will then say the answer was closed.'
              : `It answers a question from ${asker}, whose question will then say the answer was closed.`}
          </BodyText>
        )}
        <BodyText tone="secondary">
          It stays here for the organisers, marked closed, and you can reopen it.
        </BodyText>
        {change.error !== null && (
          <ErrorBlock error={change.error} compact heading="Couldn’t close" />
        )}
      </ConfirmDialog>
    </li>
  );
}

/**
 * The announcements of a contest or a task for its organisers, closed ones
 * kept and marked so. There is no delete anywhere, since a message people
 * have already read should not vanish.
 */
export function AnnouncementsSection({ place }: { place: AnnouncementPlace }) {
  const queryClient = useQueryClient();
  const manages = usePlaceMay(place).manage;
  const view = queryView(useQuery<Announcement[]>(announcementsQuery(place)));
  const changes = useAnnouncementChanges(place);
  const sendKey = useSendKey<string>();
  const readAgain = () =>
    queryClient.invalidateQueries({ queryKey: announcementsQuery(place).queryKey });

  return (
    <>
      {manages && (
        <Card>
          <Stack gap="sm">
            <SectionTitle>Post an announcement</SectionTitle>
            <Composer
              label="Post announcement"
              initial={{ title: '', body: '' }}
              onSend={async (text) => {
                const idempotency_key = sendKey.keyFor(JSON.stringify(text));
                await changes.post({ ...text, idempotency_key });
                sendKey.forget();
              }}
              onChanged={readAgain}
            />
          </Stack>
        </Card>
      )}
      <Card>
        <Loaded view={view} rows={2}>
          {(posted) =>
            posted.length === 0 ? (
              <BodyText tone="secondary">No announcements yet.</BodyText>
            ) : (
              <ol className={classes.list} aria-label="Announcements">
                {[...posted].reverse().map((announcement) => (
                  <Managed
                    key={announcement.number}
                    announcement={announcement}
                    manages={manages}
                    where={
                      place.kind === 'contest'
                        ? 'the contest’s page'
                        : 'the task’s page or the contest’s'
                    }
                    changes={changes}
                    onChanged={readAgain}
                  />
                ))}
              </ol>
            )
          }
        </Loaded>
      </Card>
    </>
  );
}
