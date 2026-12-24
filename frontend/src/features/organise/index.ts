import type { ComponentType } from 'react';
import type { ContestSectionKey, OrgSectionKey, TaskSectionKey } from '@/lib/sections';
import {
  ContestAnnouncementsPage,
  ContestOrganisersPage,
  ContestQuestionsPage,
  ContestSettingsPage,
} from './contest/ContestSections';
import { GradingsFeedPage } from './gradings/GradingsFeedPage';
import { OrganisedLeaderboardsPage } from './contest/leaderboards/OrganisedLeaderboardsPage';
import { OrgMachinesPage, OrgOrganisersPage, OrgSettingsPage } from './org/OrgSections';
import {
  TaskAnnouncementsPage,
  TaskGradingsPage,
  TaskOrganisersPage,
  TaskPublicationsPage,
  TaskSettingsPage,
} from './task/TaskSections';
import { TaskMarkingPage } from './task/MarkingPage';
import { ContestEntryPage } from './contest/EntryPage';
import { ContestantsPage } from './contestants/ContestantsPage';
import { InboxPage } from './threads/Questions';

export { OrgsPage } from './org/OrgsPage';
export { NewOrgPage } from './org/NewOrgPage';
export { OrgPage } from './org/OrgPage';
export { ContestPage } from './contest/ContestPage';
export { TaskPage } from './task/TaskPage';
export { RegradePage } from './gradings/RegradePage';
export { WorkflowsPage } from './workflow/WorkflowsPage';
export { WorkflowPage } from './workflow/WorkflowPage';

/**
 * Each section's page, by its key in its level's list, so the route table
 * gives every section in the list a page and none outside it.
 */
export const ORG_SECTION_PAGES: Record<OrgSectionKey, ComponentType> = {
  organisers: OrgOrganisersPage,
  questions: InboxPage,
  settings: OrgSettingsPage,
  machines: OrgMachinesPage,
};

export const CONTEST_SECTION_PAGES: Record<ContestSectionKey, ComponentType> = {
  settings: ContestSettingsPage,
  entry: ContestEntryPage,
  contestants: ContestantsPage,
  gradings: GradingsFeedPage,
  leaderboards: OrganisedLeaderboardsPage,
  announcements: ContestAnnouncementsPage,
  questions: ContestQuestionsPage,
  organisers: ContestOrganisersPage,
};

export const TASK_SECTION_PAGES: Record<TaskSectionKey, ComponentType> = {
  gradings: TaskGradingsPage,
  marking: TaskMarkingPage,
  publications: TaskPublicationsPage,
  announcements: TaskAnnouncementsPage,
  organisers: TaskOrganisersPage,
  settings: TaskSettingsPage,
};
