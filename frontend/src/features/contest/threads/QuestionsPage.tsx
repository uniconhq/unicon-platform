import { useState, type SubmitEvent } from 'react';
import { useSearchParams } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { $api, queryView } from '@/api/query';
import { useSendKey } from '@/api/send-key';
import type { AnnouncementLink, Question, ContestHome } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { Page, PageHeader } from '@/ui/Page';
import { BackToOrganising } from '../BackToOrganising';
import { PageLink } from '@/ui/PageLink';
import { SectionTitle } from '@/ui/SectionTitle';
import { Select } from '@/ui/Select';
import { TextInput } from '@/ui/TextInput';
import { Textarea } from '@/ui/Textarea';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { Loaded } from '@/ui/feedback/Loaded';
import { contestHomePath } from '@/lib/contest-paths';
import { inTeams } from '@/lib/contestants';
import { useContestParams } from '@/lib/route-params';
import { CONTEST_VIEW_SECTIONS, contestSectionPath, sectionOf } from '@/lib/sections';
import { announcementAnchor } from '@/ui/threads/anchors';
import { QuestionThread } from '@/ui/threads/ThreadParts';
import { BySession } from '../BySession';
import { ASK_WORDS, notIn, type NotIn } from '../entry/not-in';
import { labelOf } from '@/lib/task-names';
import { readWhile } from '@/lib/unfinished';
import { SignInPrompt } from '../SignInPrompt';
import { ASK_ABOUT, QUESTIONS, useMyQuestions } from './questions';
import classes from '@/ui/threads/threads.module.css';
import { Group, Stack } from '@/ui/layout';

function FollowUp({
  org,
  contest,
  question,
  onSent,
}: {
  org: string;
  contest: string;
  question: Question;
  onSent: () => Promise<void>;
}) {
  const followUp = $api.useMutation('post', `${QUESTIONS}/{number}/comments`, {
    onSuccess: () => onSent(),
  });
  const sendKey = useSendKey<string>();
  const [body, setBody] = useState('');
  const [open, setOpen] = useState(false);
  const [closed, setClosed] = useState<'sent' | 'cancelled' | null>(null);

  const close = (how: 'sent' | 'cancelled') => {
    setOpen(false);
    setClosed(how);
  };

  const send = (event: SubmitEvent) => {
    event.preventDefault();
    if (followUp.isPending) return;
    followUp.mutate(
      {
        params: { path: { org, contest, number: question.number } },
        body: { body, idempotency_key: sendKey.keyFor(body) },
      },
      {
        onSuccess: () => {
          sendKey.forget();
          setBody('');
          close('sent');
        },
      },
    );
  };

  return (
    <>
      {open ? (
        <form
          className={classes.form}
          onSubmit={send}
          aria-label={`Follow up ${question.title}`}
        >
          <Textarea
            label="Follow up"
            value={body}
            onChange={setBody}
            rows={3}
            required
            readOnly={followUp.isPending}
            autoFocus
          />
          {question.answered && (
            <BodyText tone="secondary">
              Sending this opens the question again for the organisers.
            </BodyText>
          )}
          {followUp.error !== null && (
            <ErrorBlock error={followUp.error} compact heading="Couldn’t send" />
          )}
          <Group gap={8}>
            <Button
              type="submit"
              size="xs"
              variant="secondary"
              loading={followUp.isPending}
            >
              Send
            </Button>
            <Button size="xs" variant="secondary" onClick={() => close('cancelled')}>
              Cancel
            </Button>
          </Group>
          <LeaveGuard dirty={body !== ''} what="The words of your follow-up" />
        </form>
      ) : (
        <Group gap={8}>
          <Button
            size="xs"
            variant="secondary"
            // The form it opened took the focus with it.
            autoFocus={closed !== null}
            label={`Follow up ${question.title}`}
            onClick={() => {
              followUp.reset();
              setOpen(true);
              setClosed(null);
            }}
          >
            Follow up
          </Button>
        </Group>
      )}
      <div role="status">
        {closed === 'sent' && (
          <BodyText tone="secondary">Your follow-up was sent.</BodyText>
        )}
      </div>
    </>
  );
}

function AskForm({
  org,
  contest,
  tasks,
  about,
  onAsked,
}: {
  org: string;
  contest: string;
  tasks: { name: string; title: string }[];
  about: string;
  onAsked: () => Promise<void>;
}) {
  const ask = $api.useMutation('post', QUESTIONS, { onSuccess: () => onAsked() });
  const sendKey = useSendKey<string>();
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [picked, setPicked] = useState(about);
  const task = tasks.some(({ name }) => name === picked) ? picked : '';

  const send = (event: SubmitEvent) => {
    event.preventDefault();
    if (ask.isPending) return;
    const question = { title, body, task: task === '' ? null : task };
    ask.mutate(
      {
        params: { path: { org, contest } },
        body: {
          ...question,
          idempotency_key: sendKey.keyFor(JSON.stringify(question)),
        },
      },
      {
        onSuccess: () => {
          sendKey.forget();
          setTitle('');
          setBody('');
          setPicked('');
        },
      },
    );
  };

  return (
    <form className={classes.form} onSubmit={send} aria-label="Ask">
      <TextInput
        label="Question"
        value={title}
        onChange={setTitle}
        required
        readOnly={ask.isPending}
      />
      <Textarea
        label="Details"
        value={body}
        onChange={setBody}
        rows={3}
        required
        readOnly={ask.isPending}
      />
      {tasks.length > 0 && (
        <Select
          label="About the task"
          value={task}
          placeholder="The contest as a whole"
          options={tasks.map((found) => ({ value: found.name, label: found.title }))}
          onChange={setPicked}
          disabled={ask.isPending}
        />
      )}
      {ask.error !== null && (
        <ErrorBlock error={ask.error} compact heading="Couldn’t send" />
      )}
      <Group gap={8}>
        <Button type="submit" size="xs" loading={ask.isPending}>
          Ask
        </Button>
      </Group>
      <LeaveGuard
        dirty={title !== '' || body !== ''}
        what="The words of your question"
      />
    </form>
  );
}

/**
 * Commenting again on an answered question is how they follow up; it reopens
 * the question rather than starting a new one. In a contest entered in teams,
 * a question is the team's, and everyone in it reads it.
 */
function Questions({
  org,
  contest,
  home,
}: {
  org: string;
  contest: string;
  home: ContestHome;
}) {
  const queryClient = useQueryClient();
  const [search] = useSearchParams();
  const team = inTeams(home.registration);
  // Named as the contest's page names them: its letter, then its title.
  const tasks = home.tasks.map((task) => {
    const label = labelOf(task);
    return {
      name: task.name,
      title: label === null ? task.title : `${label} · ${task.title}`,
    };
  });
  const about = search.get(ASK_ABOUT) ?? '';
  const view = queryView(useMyQuestions(org, contest));
  const openAnnouncement = useOpenAnnouncements(org, contest);
  // A withdrawn task's announcements are off the contest's page with it.
  const withdrawn = (task: string | null) =>
    home.tasks.some(
      (found) => found.name === task && found.release.closed === 'withdrawn',
    );
  const readAgain = () =>
    queryClient.invalidateQueries({
      queryKey: $api.queryOptions('get', QUESTIONS, {
        params: { path: { org, contest } },
      }).queryKey,
    });

  return (
    <>
      <Card>
        <Stack gap="sm">
          <SectionTitle>Ask a question</SectionTitle>
          <BodyText tone="secondary">
            {team
              ? 'Only your team and the organisers see what any of you asks.'
              : 'Only you and the organisers see what you ask.'}
          </BodyText>
          <AskForm
            key={about}
            org={org}
            contest={contest}
            tasks={tasks}
            about={about}
            onAsked={readAgain}
          />
        </Stack>
      </Card>
      <Card>
        <Stack gap="sm">
          <SectionTitle>
            {team ? 'Your team’s questions' : 'Your questions'}
          </SectionTitle>
          <Loaded view={view} rows={2}>
            {(asked) =>
              asked.length === 0 ? (
                <BodyText tone="secondary">No questions asked yet.</BodyText>
              ) : (
                <ol className={classes.questions} aria-label="Your questions">
                  {[...asked].reverse().map((question) => (
                    <li key={question.number}>
                      <QuestionThread
                        question={question}
                        asker={team ? 'Your team' : 'You'}
                        taskTitle={
                          tasks.find((task) => task.name === question.task)?.title
                        }
                        announcementAt={(link) =>
                          openAnnouncement(link)
                            ? {
                                href: `${contestHomePath(org, contest)}#${announcementAnchor(link)}`,
                              }
                            : { gone: withdrawn(link.task) ? 'withdrawn' : 'closed' }
                        }
                      >
                        <FollowUp
                          org={org}
                          contest={contest}
                          question={question}
                          onSent={readAgain}
                        />
                      </QuestionThread>
                    </li>
                  ))}
                </ol>
              )
            }
          </Loaded>
        </Stack>
      </Card>
    </>
  );
}

/**
 * The contest's page lists only open announcements: one the organisers closed
 * or whose task was withdrawn is false, so its message on the question says
 * why rather than link to nothing. The list is the one the contest's page
 * reads, so it is read once for both.
 */
function useOpenAnnouncements(
  org: string,
  contest: string,
): (link: AnnouncementLink) => boolean {
  const open = $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/home/announcements',
    { params: { path: { org, contest } } },
  );
  return (link) =>
    open.data === undefined ||
    open.data.some(
      (announcement) =>
        announcement.number === link.number && announcement.where.task === link.task,
    );
}

const TITLE = sectionOf(CONTEST_VIEW_SECTIONS, 'questions').label;

function Back({ org, contest }: { org: string; contest: string }) {
  return <PageLink to={contestHomePath(org, contest)}>Back to the contest</PageLink>;
}

function SignedInQuestions({ org, contest }: { org: string; contest: string }) {
  const view = queryView(
    $api.useQuery(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/home',
      { params: { path: { org, contest } } },
      {
        refetchInterval: ({ state: { data } }) =>
          readWhile(data?.registration.contestant?.status === 'pending'),
      },
    ),
  );
  return (
    <Page>
      <PageHeader
        title={TITLE}
        links={
          <>
            <Back org={org} contest={contest} />
            <BackToOrganising org={org} contest={contest} />
          </>
        }
      />
      <Loaded view={view} rows={4}>
        {(home) =>
          home.registration.contestant?.status === 'approved' ? (
            <Questions org={org} contest={contest} home={home} />
          ) : (
            <Card>
              {home.organises ? (
                <BodyText>
                  You organise this contest. Its contestants&apos; questions are
                  answered on its{' '}
                  <PageLink to={contestSectionPath(org, contest, 'questions')}>
                    Questions
                  </PageLink>{' '}
                  page.
                </BodyText>
              ) : (
                <BodyText>
                  {ASK_WORDS[notIn(home) as Exclude<NotIn, 'organises'>]}
                </BodyText>
              )}
            </Card>
          )
        }
      </Loaded>
    </Page>
  );
}

export function QuestionsPage() {
  const { org, contest } = useContestParams();
  return (
    <BySession
      signedIn={<SignedInQuestions org={org} contest={contest} />}
      visitor={
        <SignInPrompt
          title="Sign in to ask the organisers a question"
          back={<Back org={org} contest={contest} />}
        />
      }
    />
  );
}
