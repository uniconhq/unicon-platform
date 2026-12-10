import { useState } from 'react';
import { $api, queryView } from '@/api/query';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Card } from '@/ui/Card';
import { SectionTitle } from '@/ui/SectionTitle';
import { Loaded } from '@/ui/feedback/Loaded';
import { useTaskParams } from '@/lib/route-params';
import { TASK_SECTIONS, sectionOf } from '@/lib/sections';
import { formatDateTime } from '@/lib/time';
import { SavedFolder } from '../files/FilePreview';
import type { Place } from '../files/place';
import { PageLink } from '@/ui/PageLink';
import { Group } from '@/ui/layout';
import { taskPath } from '@/lib/organiser-paths';
import { savedBy } from './published';
import { RestoreVersion } from '../files/RestoreVersion';
import { TitleForm } from './TitleForm';
import { ResultsControls } from './ResultsControls';
import { TaskInContest } from '../contest/TaskEntry';
import { PeopleSection } from '../people/PeopleSection';
import { usePlaceMay } from '../may';
import { SectionPage } from '../SectionPage';
import { AnnouncementsSection } from '../threads/AnnouncementsSection';
import { GradingsSection } from './GradingsSection';
import classes from '../organise.module.css';

function useTaskPlace() {
  const { org, contest, task } = useTaskParams();
  const place = { kind: 'task' as const, org, contest, task };
  return { place, may: usePlaceMay(place) };
}

/**
 * The task's title, its timeline in the contest and whether its results are
 * released. Its workflow, inputs, runs, scoring and checks are set on the
 * task's own page.
 */
export function TaskSettingsPage() {
  const { place, may } = useTaskPlace();
  const { org, contest, task } = place;
  return (
    <SectionPage
      place={place}
      allowed={may.edit_admin_settings}
      section={sectionOf(TASK_SECTIONS, 'settings')}
      intro={
        <BodyText tone="secondary">
          The workflow, inputs, runs, scoring and checks are set on{' '}
          <PageLink to={taskPath(org, contest, task)}>the task’s page</PageLink>.
        </BodyText>
      }
    >
      <Card>
        <TitleForm place={place} />
      </Card>
      <Card>
        <div className={classes.stack}>
          <SectionTitle>Timeline</SectionTitle>
          <TaskInContest org={org} contest={contest} task={task} />
        </div>
      </Card>
      <Card>
        <div className={classes.stack}>
          <SectionTitle>Results</SectionTitle>
          <ResultsControls path={{ org, contest, task }} manager={may.manage} />
        </div>
      </Card>
      <AllFiles place={place} />
    </SectionPage>
  );
}

/**
 * Every file the task holds, for its organisers to read (M51): the files its
 * forms make, and anything else in it, as a tree, a file chosen shown below.
 * Nothing here changes a file: the task's forms do that.
 */
function AllFiles({ place }: { place: Extract<Place, { kind: 'task' }> }) {
  const [open, setOpen] = useState(false);
  return (
    <Card>
      <div className={classes.stack}>
        <SectionTitle>All files</SectionTitle>
        <BodyText tone="secondary">
          Every file the task holds, to read but not change. They are changed on the
          task&apos;s page: a run&apos;s file on the Runs card, pictures from the
          Statement card, and a setting&apos;s file in its box on the Inputs card.
        </BodyText>
        <Group gap="xs">
          <Button
            variant="secondary"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            {open ? 'Hide the files' : 'View all files'}
          </Button>
        </Group>
        {open && (
          <SavedFolder
            place={place}
            path=""
            title="The task's files"
            heading="The task's files"
          />
        )}
      </div>
    </Card>
  );
}

/** The task's gradings with their controls, and Rejudge for the whole task. */
export function TaskGradingsPage() {
  const { place, may } = useTaskPlace();
  const { org, contest, task } = place;
  return (
    <SectionPage
      place={place}
      allowed={may.manage}
      section={sectionOf(TASK_SECTIONS, 'gradings')}
    >
      <Card>
        <GradingsSection path={{ org, contest, task }} />
      </Card>
    </SectionPage>
  );
}

/**
 * Every publication of the task, newest first, with what each changed, and
 * each the task is not at now offered to restore as a new save.
 */
export function TaskPublicationsPage() {
  const { place, may } = useTaskPlace();
  const { org, contest, task } = place;
  const state = $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}',
    {
      params: { path: { org, contest, task } },
    },
  );
  const view = queryView(
    $api.useQuery(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/publications',
      { params: { path: { org, contest, task } } },
    ),
  );
  const history = $api.useQuery(
    'get',
    '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/history',
    { params: { path: { org, contest, task } } },
  );
  return (
    <SectionPage
      place={place}
      allowed={may.manage}
      section={sectionOf(TASK_SECTIONS, 'publications')}
    >
      <Card>
        <Loaded view={view} rows={2}>
          {(publications) =>
            publications.length === 0 ? (
              <BodyText>
                None yet. The first save without problems publishes the task.
              </BodyText>
            ) : (
              <ol className={classes.list} aria-label="Publications">
                {[...publications].reverse().map((publication) => (
                  <li key={publication.number}>
                    <BodyText>
                      <strong>Publication {publication.number}</strong> ·{' '}
                      {formatDateTime(new Date(publication.at))}
                      {savedBy(publication, history.data) === null
                        ? ''
                        : ` by ${savedBy(publication, history.data) ?? ''}`}{' '}
                      ·{' '}
                      {publication.grading_changed
                        ? 'changed how submissions are graded'
                        : 'grades the same as the one before'}
                    </BodyText>
                    {publication.changes.length > 0 && (
                      <ul className={classes.named}>
                        {publication.changes.map((change) => (
                          <li key={change}>{change}</li>
                        ))}
                      </ul>
                    )}
                    {state.data !== undefined &&
                      state.data.head !== publication.version && (
                        <RestoreVersion
                          place={place}
                          version={publication.version}
                          label={`Restore publication ${String(publication.number)}`}
                        />
                      )}
                  </li>
                ))}
              </ol>
            )
          }
        </Loaded>
      </Card>
    </SectionPage>
  );
}

/** Every announcement of the task, and for a manager the form that posts one. */
export function TaskAnnouncementsPage() {
  const { place, may } = useTaskPlace();
  return (
    <SectionPage
      place={place}
      allowed={may.manage}
      section={sectionOf(TASK_SECTIONS, 'announcements')}
    >
      <AnnouncementsSection place={place} />
    </SectionPage>
  );
}

/** Everyone who organises the task, and the invites to join them. */
export function TaskOrganisersPage() {
  const { place, may } = useTaskPlace();
  return (
    <SectionPage
      place={place}
      allowed={may.manage_people}
      section={sectionOf(TASK_SECTIONS, 'organisers')}
    >
      <PeopleSection place={place} />
    </SectionPage>
  );
}
