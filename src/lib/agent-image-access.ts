export function resolveImageRecipientNames(
  teamSelected: boolean,
  roleRecipientNames: string[],
  teamRecipientNames: string[],
): string[] {
  return teamSelected ? teamRecipientNames : roleRecipientNames;
}
