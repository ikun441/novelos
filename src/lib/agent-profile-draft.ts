const writableProfileFields = new Set([
  "novel_id", "name", "role", "description", "system_prompt",
  "work_goal", "behavior_constraints", "output_format", "session_memory_enabled",
  "model", "provider_id", "model_params", "capabilities", "failure_policy",
]);

export function agentProfileUpdate(profile: { enabled: boolean; revision: number }, enabled = profile.enabled) {
  return {
    ...Object.fromEntries(Object.entries(profile).filter(([field]) => writableProfileFields.has(field))),
    enabled,
    revision: profile.revision,
  };
}
