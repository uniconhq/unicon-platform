import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { useSearchParams } from 'react-router';
import { CardGrid, HubCard } from '@/ui/HubCard';
import { LeaveGuard } from '@/ui/LeaveGuard';
import { Page, PageHeader } from '@/ui/Page';
import { useTaskParams } from '@/lib/route-params';
import { TASK_SECTIONS, taskSectionPath, type TaskSectionKey } from '@/lib/sections';
import { useQuery } from '@tanstack/react-query';
import { TaskStanding, TaskStateLine } from './TaskHeader';
import { whenDrawn } from '@/ui/anchor';
import { useOpenedField } from '../shared/opened-field';
import { taskRequestQuery } from '../shared/place';
import { textAt } from '../shared/values';
import { StatementEditor } from './statement/StatementEditor';
import { OrganisersLine } from '../people/OrganisersLine';
import { usePlaceMay } from '../shared/may';
import { BuildCard } from './BuildCard';
import { useTaskSave } from './use-task-save';
import { CARD_PARAM } from './places';
import { TaskEditor } from './editor/TaskEditor';
import {
  AnnouncementsCard,
  GradingsCard,
  PublicationsCard,
  MarkingCard,
} from './TaskCards';

type TaskPath = { org: string; contest: string; task: string };
type CardLine = (props: { path: TaskPath }) => ReactNode;

/** The line of each section's card in the grid, by its key in the list. */
const GRID_CARDS: Record<Exclude<TaskSectionKey, 'settings'>, CardLine> = {
  gradings: GradingsCard,
  marking: MarkingCard,
  publications: PublicationsCard,
  announcements: AnnouncementsCard,
  organisers: ({ path }) => <OrganisersLine place={{ kind: 'task', ...path }} />,
};

/** The task's title, as its request gives it, or its name until it is read. */
function TaskTitle({
  place,
}: {
  place: { kind: 'task'; org: string; contest: string; task: string };
}) {
  const request = useQuery({ ...taskRequestQuery(place), retry: false });
  const title = textAt(request.data?.request ?? {}, ['name']).trim();
  return <>{title === '' ? place.task : title}</>;
}

/**
 * The card a link opened (`?card=`), scrolled to, and the field it names
 * focused once the cards are there.
 */
function useOpenedCard() {
  const [search] = useSearchParams();
  const card = search.get(CARD_PARAM);
  useEffect(() => {
    if (card === null) return;
    return whenDrawn(
      () => document.getElementById(card),
      (found) => found.scrollIntoView({ block: 'start' }),
    );
  }, [card]);
  useOpenedField(card !== null);
}

/**
 * A task's page for its organisers: its name and where it stands; then the
 * cards that build it, in the order one decides the next (its workflow, its
 * inputs, its runs, scoring and checks, which share one save bar, and its
 * statement, which saves on its own); then a card for each section that runs
 * it. Saving is publishing: a save without problems publishes the task.
 */
export function TaskPage() {
  const { org, contest, task } = useTaskParams();
  const path = { org, contest, task };
  const place = { kind: 'task' as const, ...path };
  const may = usePlaceMay(place);
  const admin = may.edit_admin_settings;
  const manager = may.manage;
  const saving = useTaskSave(place);
  useOpenedCard();
  // The build cards and the statement save apart, and either's changes not
  // saved ask before the page is left.
  const [build, setBuild] = useState(false);
  const [statement, setStatement] = useState(false);
  const onBuild = useCallback((dirty: boolean) => setBuild(dirty), []);
  const onStatement = useCallback((dirty: boolean) => setStatement(dirty), []);

  return (
    <Page>
      <PageHeader
        title={<TaskTitle place={place} />}
        meta={<TaskStateLine place={place} />}
      />
      <TaskStanding place={place} saving={saving} manager={manager} />
      <TaskEditor
        place={place}
        saving={saving}
        admin={admin}
        manager={manager}
        onDirty={onBuild}
      />
      <BuildCard
        id="statement"
        title="Statement"
        line="What contestants read about the task, written beside a preview of how they see it. It is saved on its own."
      >
        <StatementEditor place={place} admin={admin} onDirty={onStatement} />
      </BuildCard>
      <CardGrid label="Running the task">
        {TASK_SECTIONS.filter(
          (section): section is Extract<typeof section, { card: 'grid' }> =>
            section.card === 'grid',
        ).map((section) => {
          const Line = GRID_CARDS[section.key];
          return (
            <HubCard
              key={section.key}
              title={section.label}
              to={taskSectionPath(org, contest, task, section.key)}
            >
              <p>{section.line}</p>
              <Line path={path} />
            </HubCard>
          );
        })}
      </CardGrid>
      <LeaveGuard
        dirty={build || statement}
        what={
          build && statement
            ? 'Your changes to the task and its statement'
            : statement
              ? 'Your changes to the statement'
              : 'Your changes to the task'
        }
      />
    </Page>
  );
}
