import { apiClient } from '@/api/client';
import { $api, queryView } from '@/api/query';
import type { InputField } from '@/api/schema';
import { Loaded } from '@/ui/feedback/Loaded';
import { BodyText } from '@/ui/BodyText';
import { PageLink } from '@/ui/PageLink';
import { OutLink } from '@/ui/OutLink';
import { SectionTitle } from '@/ui/SectionTitle';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { PageSkeleton } from '@/ui/feedback/PageSkeleton';
import { Grading } from '@/ui/scored/Grading';
import type { TextAsk } from '@/ui/scored/ScoredResult';
import { Group } from '@/ui/layout';
import { formatDateTime } from '@/lib/time';
import { readShownFiles } from './download';
import { nameOf, submittedItems } from '@/lib/submitted';
import { readAgainIn } from './grading';
import shared from '../contest.module.css';
import classes from './submit.module.css';

type Where = { org: string; contest: string; task: string; number: number };

function readText(where: Where, ask: TextAsk): Promise<string> {
  return apiClient
    .GET(
      '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/submissions/{number}/text',
      {
        params: {
          path: where,
          query: {
            name: ask.name,
            group: ask.group ?? undefined,
            place: ask.place ?? undefined,
          },
        },
        parseAs: 'text',
      },
    )
    .then((found) => found.data ?? '');
}

/**
 * Each file is named with its input as the form names it (its label; its key
 * only for an input the task no longer has).
 */
function Files({ where, inputs: fields }: { where: Where; inputs: InputField[] }) {
  const view = queryView(
    $api.useQuery(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/submissions/{number}/files',
      { params: { path: where } },
    ),
  );
  if (view.state === 'loading') return <PageSkeleton rows={1} />;
  if (view.state === 'error')
    return <ErrorBlock error={view.error} compact onRetry={view.retry} />;
  const { files, values } = submittedItems(view.data.inputs, fields);
  return (
    <>
      {files.length > 0 && (
        <ul className={classes.files} aria-label="Files">
          {files.map(({ key, label, path, href }) => (
            <li key={key}>
              {label}: <OutLink href={href}>{nameOf(path)}</OutLink>
            </li>
          ))}
        </ul>
      )}
      {values.length > 0 && (
        <ul className={classes.files} aria-label="Values given">
          {values.map(({ key, label, value }) => (
            <li key={key}>
              {label}: {value}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function SubmissionDetail({
  org,
  contest,
  task,
  number,
  closeTo,
  inputs,
}: Where & {
  /** Where closing it goes: the task page without the submission open. */
  closeTo: string;
  /** The task's inputs as its form names them. */
  inputs: InputField[];
}) {
  const view = queryView(
    $api.useQuery(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/submissions/{number}',
      { params: { path: { org, contest, task, number } } },
      {
        refetchInterval: (query) => readAgainIn(query.state.data),
      },
    ),
  );
  const where = { org, contest, task, number };

  return (
    <section className={shared.stack} aria-label={`Submission ${number}`}>
      <Group gap="sm" align="baseline" justify="space-between">
        <SectionTitle>Submission #{number}</SectionTitle>
        <PageLink to={closeTo}>Close</PageLink>
      </Group>
      <Loaded view={view}>
        {(submission) => (
          <>
            <BodyText tone="secondary">
              Submitted {formatDateTime(submission.submitted_at)}
            </BodyText>
            <Files where={where} inputs={inputs} />
            {submission.grading === null ? (
              <BodyText tone="secondary">Not graded</BodyText>
            ) : (
              <Grading
                grading={submission.grading}
                readText={(ask) => readText(where, ask)}
                readFiles={(ask) => readShownFiles(where, ask)}
              />
            )}
          </>
        )}
      </Loaded>
    </section>
  );
}
