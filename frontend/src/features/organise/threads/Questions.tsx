import { useState, type SubmitEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useChange } from '@/api/change';
import { $api, queryView } from '@/api/query';
import { useSendKey } from '@/api/send-key';
import type { Question } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { Checkbox } from '@/ui/Checkbox';
import { ConfirmDialog } from '@/ui/ConfirmDialog';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { RadioGroup } from '@/ui/RadioGroup';
import { SectionTitle } from '@/ui/SectionTitle';
import { TextInput } from '@/ui/TextInput';
import { Textarea } from '@/ui/Textarea';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Loaded } from '@/ui/feedback/Loaded';
import { useOrgParam } from '@/lib/route-params';
import { ORG_SECTIONS, sectionOf } from '@/lib/sections';
import { SectionPage } from '../shared/SectionPage';
import { announcementAnchor } from '@/ui/threads/anchors';
import { QuestionThread } from '@/ui/threads/ThreadParts';
import { contestPath, taskPath } from '@/lib/organiser-paths';
import { useContestantName } from '../contestants/contestants';
import { useTaskTitles } from '../shared/task-titles';
import classes from '@/ui/threads/threads.module.css';
import { Group, Stack } from '@/ui/layout';
import { counted } from '@/lib/counted';

const INBOX = '/api/v1/orgs/{org}/questions';
const OF_CONTEST = '/api/v1/orgs/{org}/contests/{contest}/organise/questions';
const QUESTION =
  '/api/v1/orgs/{org}/contests/{contest}/organise/questions/{asker}/{number}';

/** The announcement lists are among them, since an answer made public joins them. */
function isThreadRead(path: unknown): boolean {
  return (
    typeof path === 'string' &&
    (path === INBOX || path === OF_CONTEST || path.includes('/announcements'))
  );
}

/** Who an answer is for: the asker alone, or every contestant. */
const READERS = [
  {
    value: 'asker',
    label: 'Only the asker',
    description:
      'A reply under the question, which only the asker and the organisers read.',
  },
  {
    value: 'everyone',
    label: 'Every contestant (posted as an announcement)',
    description:
      'The question stays private; a message on it links to the announcement.',
  },
];

function replied(question: Question): boolean {
  return question.messages.some((message) => !message.from_asker);
}

type Replying = { replying: boolean; onReplying: (replying: boolean) => void };

function keyOf({ contest, asker, number }: Question): string {
  return `${contest.contest ?? ''}/${asker}/${String(number)}`;
}

/**
 * The questions with a reply open, each as it was when the reply was begun: it
 * keeps its card where it is, with what is typed, though someone else answers
 * the question meanwhile.
 */
function useReplies() {
  const [begun, setBegun] = useState<ReadonlyMap<string, Question>>(new Map());
  return {
    begun,
    replyTo: (question: Question): Replying => ({
      replying: begun.has(keyOf(question)),
      onReplying: (replying) =>
        setBegun((before) => {
          const next = new Map(before);
          if (replying) next.set(keyOf(question), question);
          else next.delete(keyOf(question));
          return next;
        }),
    }),
  };
}

/**
 * One question for an organiser. An answer to every contestant is posted as an
 * announcement, the question itself staying private and a message on it
 * naming the announcement. Sending marks the question answered unless the
 * manager unticks that, so an answer takes it out of the open questions in
 * one step. Mark it answered asks first while nobody has replied, since the
 * contestant then reads no answer.
 */
function QuestionCard({
  question,
  showContest,
  replying,
  onReplying,
}: {
  question: Question;
  showContest: boolean;
} & Replying) {
  const manages = question.may_answer;
  const queryClient = useQueryClient();
  const reply = $api.useMutation('post', `${QUESTION}/replies`);
  const mark = $api.useMutation('put', `${QUESTION}/answered`);
  const unmark = $api.useMutation('delete', `${QUESTION}/answered`);
  const publish = $api.useMutation('post', `${QUESTION}/announcement`);
  const sendKey = useSendKey<string>();
  const [body, setBody] = useState('');
  const [markToo, setMarkToo] = useState(true);
  const [asking, setAsking] = useState(false);
  const [readers, setReaders] = useState<'asker' | 'everyone'>('asker');
  const [title, setTitle] = useState(question.title);
  const change = useChange({
    reread: () =>
      queryClient.invalidateQueries({
        predicate: (query) => isThreadRead(query.queryKey[1]),
      }),
  });
  const busy = change.pending;
  const sending = busy === 'reply';
  const { org } = question.contest;
  // A question is always asked in a contest, though a place may be an org's.
  const contest = question.contest.contest ?? '';
  const path = {
    org,
    contest,
    asker: question.asker,
    number: question.number,
  };
  const name = question.title;
  const asker = useContestantName(org, contest, question.asker);
  const about = question.task;
  const taskTitle = useTaskTitles(org, contest, about === null ? [] : [about]).get(
    about ?? '',
  );
  const open = !question.answered;

  const sendReply = async (event: SubmitEvent) => {
    event.preventDefault();
    const answering = open && markToo;
    const outcome =
      readers === 'everyone'
        ? await change.run('reply', () =>
            publish.mutateAsync({
              params: { path },
              body: { title, body, mark: answering },
            }),
          )
        : await change.run('reply', () =>
            reply.mutateAsync({
              params: { path },
              body: { body, mark: answering, idempotency_key: sendKey.keyFor(body) },
            }),
          );
    if (outcome.ok) {
      sendKey.forget();
      setBody('');
      setReaders('asker');
      onReplying(false);
    }
  };

  const markAnswered = async () => {
    const outcome = await change.run('mark', () =>
      mark.mutateAsync({ params: { path } }),
    );
    if (outcome.ok) setAsking(false);
  };

  const markOrReopen = open ? (
    <Button
      size="xs"
      variant="secondary"
      label={`Mark ${name} answered`}
      loading={busy === 'mark'}
      onClick={() => {
        if (replied(question)) void markAnswered();
        else setAsking(true);
      }}
    >
      Mark it answered
    </Button>
  ) : (
    <Button
      size="xs"
      variant="secondary"
      label={`Reopen ${name}`}
      loading={busy === 'unmark'}
      onClick={() =>
        void change.run('unmark', () => unmark.mutateAsync({ params: { path } }))
      }
    >
      Reopen
    </Button>
  );

  return (
    <li>
      <QuestionThread
        question={question}
        asker={asker}
        organisers
        where={showContest ? `${org}/${contest}` : undefined}
        taskTitle={taskTitle}
        announcementAt={(link) => ({
          href: `${link.task === null ? contestPath(org, contest) : taskPath(org, contest, link.task)}/announcements#${announcementAnchor(link)}`,
        })}
      >
        {manages && (
          <>
            {!replying ? (
              <Group gap={8}>
                <Button
                  size="xs"
                  label={`Reply to ${name}`}
                  onClick={() => {
                    change.dismiss();
                    onReplying(true);
                  }}
                >
                  Reply
                </Button>
                {markOrReopen}
              </Group>
            ) : (
              <form
                className={classes.form}
                onSubmit={(event) => void sendReply(event)}
                aria-label={`Reply to ${name}`}
              >
                <Textarea
                  label="Answer"
                  value={body}
                  onChange={setBody}
                  rows={3}
                  required
                  readOnly={sending}
                  autoFocus
                />
                <RadioGroup
                  label="Who reads the answer"
                  value={readers}
                  options={READERS}
                  onChange={(next) =>
                    setReaders(next === 'everyone' ? 'everyone' : 'asker')
                  }
                  disabled={sending}
                />
                {readers === 'everyone' && (
                  <TextInput
                    label="Announcement title"
                    value={title}
                    onChange={setTitle}
                    required
                    readOnly={sending}
                  />
                )}
                {open && (
                  <Checkbox
                    label="Mark it answered"
                    checked={markToo}
                    onChange={setMarkToo}
                    disabled={sending}
                    description={
                      markToo
                        ? 'It leaves the open questions as the answer is sent.'
                        : 'It stays open after the answer, for a fuller one later.'
                    }
                  />
                )}
                <Group gap={8}>
                  <Button type="submit" size="xs" loading={sending}>
                    {readers === 'everyone' ? 'Post the announcement' : 'Send reply'}
                  </Button>
                  <Button
                    size="xs"
                    variant="secondary"
                    onClick={() => {
                      onReplying(false);
                      setReaders('asker');
                    }}
                  >
                    Cancel
                  </Button>
                </Group>
                <LeaveGuard dirty={body !== ''} what="The words of your reply" />
              </form>
            )}
            <ConfirmDialog
              opened={asking}
              onClose={() => setAsking(false)}
              title="Mark it answered without a reply?"
              confirm="Mark it answered"
              cancel="Not now"
              loading={busy === 'mark'}
              onConfirm={() => void markAnswered()}
            >
              <BodyText>
                Nobody has replied to &ldquo;{name}&rdquo;. The contestant sees it
                answered with no answer from you, and it leaves the open questions.
              </BodyText>
              <BodyText tone="secondary">
                You can reopen it later. To answer it, write a reply instead.
              </BodyText>
              {change.error !== null && (
                <ErrorBlock
                  error={change.error}
                  compact
                  heading="Couldn’t mark it answered"
                />
              )}
            </ConfirmDialog>
          </>
        )}
        {change.error !== null && !asking && (
          <ErrorBlock error={change.error} compact heading="Couldn’t send" />
        )}
      </QuestionThread>
    </li>
  );
}

/** Every question still open across the org, oldest first, so the one waiting longest is on top. */
export function InboxPage() {
  const org = useOrgParam();
  const view = queryView($api.useQuery('get', INBOX, { params: { path: { org } } }));
  const { begun, replyTo } = useReplies();
  /** With those answered since a reply to them was begun, which it lists no more. */
  const shown = (waiting: Question[]) => {
    const listed = new Set(waiting.map(keyOf));
    const since = [...begun].flatMap(([key, question]) =>
      listed.has(key) ? [] : [{ ...question, answered: true }],
    );
    return [...waiting, ...since].sort(
      (a, b) => Date.parse(a.asked_at) - Date.parse(b.asked_at),
    );
  };

  return (
    <SectionPage
      section={sectionOf(ORG_SECTIONS, 'questions')}
      intro={
        <BodyText tone="secondary">
          Every question still open across the org, the one waiting longest first.
          Replying marks a question answered and takes it off this list, unless you
          untick Mark it answered.
        </BodyText>
      }
    >
      <Card>
        <Loaded view={view} rows={3}>
          {(waiting) =>
            shown(waiting).length === 0 ? (
              <BodyText>No questions are waiting for an answer.</BodyText>
            ) : (
              <ol className={classes.questions} aria-label="Open questions">
                {shown(waiting).map((question) => (
                  <QuestionCard
                    key={keyOf(question)}
                    question={question}
                    showContest
                    {...replyTo(question)}
                  />
                ))}
              </ol>
            )
          }
        </Loaded>
      </Card>
    </SectionPage>
  );
}

/**
 * The open ones first, the one waiting longest on top, and the answered ones
 * under them, folded away until asked for, newest first.
 */
export function ContestQuestions({ org, contest }: { org: string; contest: string }) {
  const [showAnswered, setShowAnswered] = useState(false);
  const view = queryView(
    $api.useQuery('get', OF_CONTEST, { params: { path: { org, contest } } }),
  );

  const { begun, replyTo } = useReplies();
  const isAnswered = (question: Question) =>
    (begun.get(keyOf(question)) ?? question).answered;

  const card = (question: Question) => (
    <QuestionCard
      key={keyOf(question)}
      question={question}
      showContest={false}
      {...replyTo(question)}
    />
  );

  return (
    <Loaded view={view} rows={2}>
      {(asked) => {
        if (asked.length === 0) {
          return <BodyText tone="secondary">Nobody has asked anything yet.</BodyText>;
        }
        const open = asked
          .filter((found) => !isAnswered(found))
          .sort((a, b) => Date.parse(a.asked_at) - Date.parse(b.asked_at));
        const answered = asked
          .filter(isAnswered)
          .sort((a, b) => Date.parse(b.asked_at) - Date.parse(a.asked_at));
        return (
          <Stack gap="sm">
            <SectionTitle>Open</SectionTitle>
            {open.length === 0 ? (
              <BodyText tone="secondary">Every question is answered.</BodyText>
            ) : (
              <ol className={classes.questions} aria-label="Open questions">
                {open.map(card)}
              </ol>
            )}
            {answered.length > 0 && (
              <>
                <Group gap={8}>
                  <Button
                    variant="secondary"
                    onClick={() => setShowAnswered(!showAnswered)}
                  >
                    {showAnswered
                      ? 'Hide the answered questions'
                      : `Show ${counted(answered.length, 'answered question')}`}
                  </Button>
                </Group>
                {showAnswered && (
                  <ol className={classes.questions} aria-label="Answered questions">
                    {answered.map(card)}
                  </ol>
                )}
              </>
            )}
          </Stack>
        );
      }}
    </Loaded>
  );
}
