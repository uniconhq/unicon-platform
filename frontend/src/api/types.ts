import type { components } from './schema';

/** The backend's schemas under the names the app uses for them. */
type Schemas = components['schemas'];

export type Me = Schemas['Me'];
export type ScopeNames = Schemas['ScopeNames'];
export type SessionInfo = Schemas['SessionInfo'];

export type TaskState = Schemas['TaskState'];
export type Pictures = Schemas['Pictures'];
/** What the server says the caller may do at a contest or a task. */
export type PlaceMay = Schemas['PlaceMay'];
/** What the server says the caller may do at an org. */
export type OrgMay = Schemas['OrgMay'];
/** A task in its contest's list, and whether the caller manages it. */
export type ListedTask = Schemas['ListedTask'];
/** A task of a contest with its letter, its state and its timeline. */
export type TaskStanding = Schemas['TaskStanding'];
/** What taking a task out of its contest does: remove it, or withdraw it. */
export type TakeOut = Schemas['TakeOut'];
export type Publication = Schemas['Publication'];
/** One run of a check that refused its save, its outcomes each with its colour. */
export type CheckRun = Schemas['CheckRun'];
export type DefinitionError = Schemas['DefinitionError'];
export type TreeEntry = Schemas['TreeEntry'];
export type FileContent = Schemas['FileContent'];
export type WriteFile = Schemas['WriteFile'];
export type Settings = Schemas['Settings'];
export type WriteSettings = Schemas['WriteSettings'];
/** A task's request at its head, with the token it was read at. */
export type TaskRequest = Schemas['TaskRequest'];
/** One file a task's save writes or removes. */
export type SaveChange = Schemas['FileChange'];
/** What a file that is an upload holds: its size and SHA-256. */
export type UploadInfo = Schemas['UploadInfo'];
/** A save of several of a task's files at once, in one commit. */
export type SaveRequest = Schemas['SaveRequest'];
/** A task save's answer: published, or kept as a draft. */
export type SaveResult = Schemas['Published'] | Schemas['Draft'] | Schemas['Preparing'];
/**
 * What a save does, in words: whether anyone's result changes, and what runs
 * again, the scores and what entrants read. A running contest asks with it
 * before a save publishes, and a published save answers with it.
 */
export type SaveEffect = Schemas['SaveEffect'];

export type TaskRelease = Schemas['TaskRelease'];
/**
 * The caller's part in a contest: their entrant, if any, their invites into
 * other entrants, whether and how they may register, and the contest's sizes.
 */
export type MyEntry = Schemas['MyEntry'];
/** One or more people who enter a contest together, as its members read it. */
export type Entrant = Schemas['Entrant'];
export type EntrantMember = Schemas['Member'];
/** An entrant as its contest's organisers read it, its members with their email. */
export type OrganisedEntrant = Schemas['OrganisedEntrant'];
export type OrganisedMember = Schemas['OrganisedMember'];
/** One of the caller's own invites into an entrant of the contest. */
export type Invitation = Schemas['Invitation'];
export type EntrantStatus = Entrant['status'];
export type Holder = Schemas['Holder'];
export type RoleName = Holder['role'];
export type Invite = Schemas['Invite'];
/**
 * What an invite gives once accepted: a place in a contest, a member's place
 * in an entrant, or a role.
 */
export type Grant = Invite['grants'];
/** What an organiser's invite may give: a role, or a place in a contest. */
export type OfferedGrant = Schemas['InviteRequest']['grants'];
/** What accepting an invite did: the invite, and the entrant it put the person in. */
export type AcceptedInvite = Schemas['AcceptedInvite'];
export type Entered = Schemas['Entered'];
export type ContestSummary = Schemas['ContestSummary'];
/** A contest in its org's list, with its state and dates as its settings say. */
export type ListedContest = Schemas['ListedContest'];

export type ContestHome = Schemas['ContestHome'];
export type PublicTask = Schemas['PublicTask'];
export type TaskPage = Schemas['TaskPage'];
/** One input a task's submit form takes, with a file per input or per part. */
export type InputField = Schemas['InputField'];
/** What the task form is built from: the inputs its workflow declares. */
export type WorkflowForm = Schemas['WorkflowForm'];
/** One input a workflow declares. Who gives it, and whether it repeats, are the task's. */
export type DeclaredInput = Schemas['DeclaredInput'];
/** One choice of an enum input: the `id` sent and the `name` shown. */
export type Option = Schemas['Option'];
export type TaskEntry = Schemas['TaskEntry'];

export type Upload = Schemas['Upload'];
export type SubmittedInput = Schemas['SubmittedInput'];
export type Submission = Schemas['Submission'];
export type GradingResult = Schemas['Result'];
/** A row's submission as organisers read it, with everything filled in. */
export type OrganisedSubmission = Schemas['OrganisedSubmission'];
/** A submission's grading as organisers read it, every value and run filled in. */
export type OrganisedResult = Schemas['OrganisedResult'];
export type RunShown = Schemas['RunShown'];
/** An outcome's word, with the colour the server shows it in. */
export type Outcome = Schemas['Outcome'];
/** The colours an outcome's word, and so a status, is shown in. */
export type Colour = Outcome['colour'];
/** A run whose inputs a task's page shows before any submission. */
export type TaskRun = Schemas['TaskRun'];
/** One file of an input a task or a result shows, by its address at the download door. */
export type ShownFile = Schemas['ShownFile'];
export type RunValue = Schemas['RunValue'];
export type OnceShown = Schemas['OnceShown'];
export type Grading = Schemas['Grading'];
export type Rejudged = Schemas['Rejudged'];
/** A task's latest regrade of many, summed up by what it did to each submission. */
export type RegradeSummary = Schemas['RegradeSummary'];
/** What a regrade did to one submission: regraded, new, failed, and so on. */
export type RegradeChangeKind = Schemas['ChangeKind'];
/** One attempt in a contest's gradings feed, with its task and who submitted. */
export type FeedEntry = Schemas['FeedEntry'];
/** What an entrant would be shown at a moment under a draft show, as staff preview it. */
export type ShowHidden = Schemas['ShowHidden'];
export type ShowHiddenRequest = Schemas['ShowHiddenRequest'];
export type ShowPreview = Schemas['ShowPreview'];
export type ShowPreviewRequest = Schemas['ShowPreviewRequest'];
export type Submitter = Schemas['Submitter'];
export type QueueDepth = Schemas['QueueDepth'];
export type Announcement = Schemas['Announcement'];
/** The announcement a public answer posted, which its message on the question names. */
export type AnnouncementLink = Schemas['AnnouncementLink'];
/** One change in a place's history, its author named. */
export type FileChange = Schemas['Change'];
export type Clarification = Schemas['Clarification'];
/** Where a grading stands, as organisers read it. */
export type GradingStatus = Schemas['GradingStatus'];
/** Where a submission stands, as its contestant is told. */
export type SubmissionState = GradingResult['status'];
/** The marks a row holds on a task, the most it may hold, and its close. */
export type Marks = Schemas['Marks'];

/** Why a run was not graded: skipped, or a system error. */
export type RunState = NonNullable<Schemas['RunShown']['state']>;

/** A primitive, with the ports of each of its forms. */
export type Primitive = Schemas['Primitive'];
export type PrimitivePort = Schemas['PrimitivePort'];
/** A workflow a person may read, and whether they may edit it. */
export type WorkflowItem = Schemas['WorkflowItem'];
/** A version's inputs and outputs, for drawing it as a box. */
export type WorkflowBox = Schemas['WorkflowBox'];
/** One output of a run workflow drawn as a box, and whether it is given once for every run. */
export type BoxOutput = Schemas['BoxOutput'];
/** A workflow's draft as values, or its text and why while it does not read. */
export type WorkflowDraft = Schemas['WorkflowDraft'];
/** One problem a version would be refused for, at its path in the values. */
export type DefinitionProblem = Schemas['DefinitionProblem'];
export type Pipe = Schemas['Pipe'];
