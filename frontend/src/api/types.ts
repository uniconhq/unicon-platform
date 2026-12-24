import type { components } from './schema';

/** The backend's schemas the app names otherwise, or reads a part of. */
type Schemas = components['schemas'];

/** One file a task's save writes or removes. */
export type SaveChange = Schemas['FileChange'];
/** A task save's answer: published, or kept as a draft. */
export type SaveResult = Schemas['Published'] | Schemas['Draft'] | Schemas['Preparing'];

export type ContestantMember = Schemas['Member'];
export type ContestantStatus = Schemas['Contestant']['status'];
export type RoleName = Schemas['Holder']['role'];
/**
 * What an invite gives once accepted: a place in a contest, a member's place
 * in a contestant, or a role.
 */
export type Grant = Schemas['Invite']['grants'];
/** What an organiser's invite may give: a role, or a place in a contest. */
export type OfferedGrant = Schemas['InviteRequest']['grants'];

export type GradingResult = Schemas['Result'];
/** The colours an outcome's word, and so a status, is shown in. */
export type Colour = Schemas['Outcome']['colour'];
/** What a regrade did to one submission: regraded, new, failed, and so on. */
export type RegradeChangeKind = Schemas['ChangeKind'];
/** One change in a place's history, its author named. */
export type FileChange = Schemas['Change'];
/** Where a submission stands, as its contestant is told. */
export type SubmissionState = GradingResult['status'];

/** Why a run was not graded: skipped, or a system error. */
export type RunState = NonNullable<Schemas['RunShown']['state']>;
