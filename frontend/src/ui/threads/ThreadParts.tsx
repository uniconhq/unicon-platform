import { Group } from '@mantine/core';
import { useEffect, useState, type ReactNode } from 'react';
import type { Announcement, AnnouncementLink, Question } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Chip } from '@/ui/Chip';
import { Markdown } from '@/ui/Markdown';
import { PageLink } from '@/ui/PageLink';
import { formatDateTime, serverNow } from '@/lib/time';
import { waitedWords, waitingSince } from './waiting';
import classes from './threads.module.css';

/**
 * Where the announcement a public answer posted is read, or why a reader
 * can no longer read it there: the organisers closed it, or its task was
 * withdrawn from the contest, which takes its announcements off.
 */
export type AnnouncementAt = { href: string } | { gone: 'closed' | 'withdrawn' };

const GONE: Record<'closed' | 'withdrawn', string> = {
  closed: 'which the organisers have since closed',
  withdrawn: 'whose task has since been withdrawn from the contest',
};

/**
 * The message a public answer leaves on its question, "Answered publicly in
 * the announcement ‘On n’", with the announcement's title, as the server
 * reads it from the message, a link to it; the whole message the link
 * where the message was edited and names no title. Where the reader can no
 * longer open the announcement, the message says why in place of the link.
 */
function AnsweredPublicly({
  body,
  title,
  at,
}: {
  body: string;
  title: string | null;
  at: AnnouncementAt;
}) {
  if ('gone' in at) {
    return (
      <p className={classes.publicAnswer}>
        {body.trimEnd()}, {GONE[at.gone]}.
      </p>
    );
  }
  if (title === null) {
    return (
      <p className={classes.publicAnswer}>
        <PageLink to={at.href}>{body}</PageLink>
      </p>
    );
  }
  return (
    <p className={classes.publicAnswer}>
      Answered publicly in the announcement <PageLink to={at.href}>‘{title}’</PageLink>
    </p>
  );
}

/**
 * One announcement, as the contestant's lists and the organisers' section
 * both show it.
 */
export function AnnouncementContent({
  announcement,
  showPlace = false,
}: {
  announcement: Announcement;
  showPlace?: boolean;
}) {
  const place = showPlace ? announcement.where.task : null;
  const { org, contest, task } = announcement.where;
  const owner = contest !== null && task !== null ? { org, contest, task } : undefined;
  return (
    <>
      <strong>{announcement.title}</strong>
      <BodyText tone="meta">
        {formatDateTime(announcement.posted_at)}
        {place !== null && ` · task ${place}`}
        {announcement.closed && ' · closed'}
        {announcement.answers_question && ' · answers a question'}
      </BodyText>
      <Markdown task={owner}>{announcement.body}</Markdown>
    </>
  );
}

/** How often a wait is read again, which it says to the minute. */
const WAIT_TICK_MS = 30_000;

/** Draws again every `ms` while `on`, so a time since something counts on. */
function useTicking(on: boolean, ms: number): void {
  const [, setTicks] = useState(0);
  useEffect(() => {
    if (!on) return;
    const tick = setInterval(() => setTicks((ticks) => ticks + 1), ms);
    return () => clearInterval(tick);
  }, [on, ms]);
}

function QuestionBadge({
  question,
  organisers,
}: {
  question: Question;
  organisers: boolean;
}) {
  const since = organisers && !question.answered ? waitingSince(question) : null;
  useTicking(since !== null, WAIT_TICK_MS);
  if (question.answered)
    return <Chip tone={organisers ? 'quiet' : 'live'}>Answered</Chip>;
  return (
    <Chip tone={organisers ? 'warn' : 'quiet'}>
      {since === null
        ? 'Open'
        : `Open, waiting ${waitedWords(serverNow().getTime() - Date.parse(since))}`}
    </Chip>
  );
}

/**
 * One question in its own box, as its asker or an organiser reads it. `asker`
 * is the name the asker's messages go under ("You", "Your team", or the
 * contestant's name for the organisers); `organisers` says the box is read by
 * them, whose badge says how long an open question has waited.
 */
export function QuestionThread({
  question,
  asker,
  organisers = false,
  where,
  taskTitle,
  announcementAt,
  children,
}: {
  question: Question;
  asker: string;
  organisers?: boolean;
  announcementAt?: (link: AnnouncementLink) => AnnouncementAt;
  /** Which contest it was asked in, where questions of several are listed. */
  where?: string;
  /** What the reader calls the task it is about; its name while unknown. */
  taskTitle?: string;
  children?: ReactNode;
}) {
  const { title } = question;
  const said = [
    {
      from_asker: true,
      body: question.body,
      at: question.asked_at,
      announcement: null,
    },
    ...question.messages,
  ];
  return (
    <article className={classes.question} aria-label={title}>
      <Group gap="8px 12px" align="flex-start" justify="space-between" wrap="nowrap">
        <div className={classes.questionTitle}>
          <h3 className={classes.title}>{title}</h3>
          {(where !== undefined || question.task !== null) && (
            <BodyText tone="meta">
              {[
                where === undefined ? null : `In ${where}`,
                question.task === null
                  ? null
                  : `About task ${taskTitle ?? question.task}`,
              ]
                .filter((part) => part !== null)
                .join(' · ')}
            </BodyText>
          )}
        </div>
        <QuestionBadge question={question} organisers={organisers} />
      </Group>
      <ol className={classes.conversation} aria-label={`Messages on ${title}`}>
        {said.map((message, index) => (
          <li
            key={index}
            className={message.from_asker ? classes.fromAsker : classes.fromOrganisers}
          >
            <p className={classes.who}>
              <strong>{message.from_asker ? asker : 'Organisers'}</strong>
              <span className={classes.when}>{formatDateTime(message.at)}</span>
            </p>
            {message.announcement !== null && announcementAt !== undefined ? (
              <AnsweredPublicly
                body={message.body}
                title={message.announcement.title}
                at={announcementAt(message.announcement)}
              />
            ) : (
              <Markdown>{message.body}</Markdown>
            )}
          </li>
        ))}
      </ol>
      {children}
    </article>
  );
}
