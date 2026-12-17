/** Whether the path is a project's setup page, `/projects/<project>/onboarding`. */
export function isOnboardingPath(pathname: string): boolean {
  return /^\/projects\/[^/]+\/onboarding\/?$/.test(pathname);
}
