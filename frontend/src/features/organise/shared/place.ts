import { useQueryClient, type QueryKey } from '@tanstack/react-query';
import { byPlace, type At } from '@/api/place';
import { $api, widenQuery } from '@/api/query';

/**
 * A repo whose files an organiser edits: a contest's or a task's. The file
 * routes are the same under either prefix, so the file components take a
 * place and these choose the address.
 */
export type Place = At<'contest' | 'task'>;
export type ContestPlace = At<'contest'>;
export type TaskPlace = At<'task'>;

export type WorkflowPlace = At<'workflow'>;
export type FilePlace = Place | WorkflowPlace;
/** A workflow's version, whose files are listed and downloaded, never read here. */
export type VersionPlace = At<'version'>;
export type ListedPlace = FilePlace | VersionPlace;

/** What a task's routes take in their address. */
export function taskParams({ org, contest, task }: TaskPlace) {
  return { org, contest, task };
}

const CONTEST_TREE = '/api/v1/orgs/{org}/contests/{contest}/tree';
const TASK_TREE = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/tree';

/** The folder a file is in, empty at the top. */
export function folderOf(path: string): string {
  return path.slice(0, Math.max(0, path.lastIndexOf('/')));
}

export function treeQuery(place: ListedPlace, folder: string) {
  const query = { path: folder };
  return byPlace(place, {
    version: (path) =>
      widenQuery(
        $api.queryOptions(
          'get',
          '/api/v1/workflows/{owner}/{name}/versions/{version}/tree',
          { params: { path, query } },
        ),
      ),
    workflow: (path) =>
      widenQuery(
        $api.queryOptions('get', '/api/v1/workflows/{owner}/{name}/tree', {
          params: { path, query },
        }),
      ),
    contest: (path) =>
      widenQuery($api.queryOptions('get', CONTEST_TREE, { params: { path, query } })),
    task: (path) =>
      widenQuery($api.queryOptions('get', TASK_TREE, { params: { path, query } })),
  });
}

export function fileQuery(place: FilePlace, path: string, at?: string) {
  const query = at === undefined ? undefined : { at };
  return byPlace(place, {
    workflow: (where) =>
      widenQuery(
        $api.queryOptions('get', '/api/v1/workflows/{owner}/{name}/files/{path}', {
          params: { path: { ...where, path } },
        }),
      ),
    contest: (where) =>
      widenQuery(
        $api.queryOptions('get', '/api/v1/orgs/{org}/contests/{contest}/files/{path}', {
          params: { path: { ...where, path }, query },
        }),
      ),
    task: (where) =>
      widenQuery(
        $api.queryOptions(
          'get',
          '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/files/{path}',
          { params: { path: { ...where, path }, query } },
        ),
      ),
  });
}

export function settingsQuery({ org, contest }: ContestPlace) {
  return widenQuery(
    $api.queryOptions('get', '/api/v1/orgs/{org}/contests/{contest}/settings', {
      params: { path: { org, contest } },
    }),
  );
}

/** The contest's tasks that its settings do not list. */
export function unlistedTasksQuery({ org, contest }: ContestPlace) {
  return widenQuery(
    $api.queryOptions(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/organise/tasks/unlisted',
      { params: { path: { org, contest } } },
    ),
  );
}

export function taskRequestQuery({ org, contest, task }: TaskPlace) {
  return widenQuery(
    $api.queryOptions(
      'get',
      '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/request',
      {
        params: { path: { org, contest, task } },
      },
    ),
  );
}

/**
 * Any folder of the place may list a changed size; a key without the folder
 * matches every folder of this place and no other. A task's write is a save,
 * so its workflow's form, its state, its publications and the history of every
 * file move too, and its contest's list of tasks, whose points can move with it.
 */
function staleAfterWrite(place: Place): QueryKey[] {
  return byPlace(place, {
    // The contest's settings, read for its page, its home and its tasks'
    // timelines move with a write of its settings.
    contest: (path) => [
      $api.queryOptions('get', CONTEST_TREE, { params: { path } }).queryKey,
      fileQuery(place, 'contest.yaml').queryKey,
      $api.queryOptions('get', '/api/v1/orgs/{org}/contests/{contest}/history', {
        params: { path, query: { path: 'contest.yaml' } },
      }).queryKey,
      settingsQuery({ kind: 'contest', ...path }).queryKey,
      $api.queryOptions('get', '/api/v1/orgs/{org}/contests/{contest}/home', {
        params: { path },
      }).queryKey,
      $api.queryOptions('get', '/api/v1/orgs/{org}/contests/{contest}/organise/tasks', {
        params: { path },
      }).queryKey,
      unlistedTasksQuery({ kind: 'contest', ...path }).queryKey,
    ],
    task: (path) => [
      $api.queryOptions('get', TASK_TREE, { params: { path } }).queryKey,
      taskRequestQuery({ kind: 'task', ...path }).queryKey,
      $api.queryOptions(
        'get',
        '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/workflow-form',
        { params: { path } },
      ).queryKey,
      $api.queryOptions('get', '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}', {
        params: { path },
      }).queryKey,
      $api.queryOptions(
        'get',
        '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/publications',
        { params: { path } },
      ).queryKey,
      $api.queryOptions(
        'get',
        '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/history',
        { params: { path } },
      ).queryKey,
      $api.queryOptions('get', '/api/v1/orgs/{org}/contests/{contest}/organise/tasks', {
        params: { path: { org: path.org, contest: path.contest } },
      }).queryKey,
    ],
  });
}

/** Reads again what a write to the place changes, and `also`. */
export function useReadAfterWrite(place: Place) {
  const queryClient = useQueryClient();
  return async (also: QueryKey[] = []) => {
    await Promise.all(
      [...staleAfterWrite(place), ...also].map((queryKey) =>
        queryClient.invalidateQueries({ queryKey }),
      ),
    );
  };
}
