import type { At } from '@/api/place';
import { $api, queryView } from '@/api/query';
import type { RoleName } from '@/api/types';

export const ROLE_LABEL: Record<RoleName, string> = {
  admin: 'Admin',
  manager: 'Manager',
  observer: 'Observer',
};

/**
 * Per kind of place: the role below it, whose abilities it has too, and what
 * it adds. It changes only with the server, so it is read once.
 */
export function useRoleAbilities() {
  return queryView(
    $api.useQuery('get', '/api/v1/roles/abilities', {}, { staleTime: Infinity }),
  );
}

export type RolePlace = At<'org' | 'contest' | 'task'>;
