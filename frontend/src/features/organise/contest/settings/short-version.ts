/** A version is a commit; its first seven characters are how git shows one. */
export function shortVersion(version: string): string {
  return version.slice(0, 7);
}
