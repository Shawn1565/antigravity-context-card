export type SuggestionStatus =
  | 'idle'
  | 'working'
  | 'generating'
  | 'ready'
  | 'error'
  | 'needs_key'
  | 'disabled';

export type AuthMode = 'agy' | 'gemini' | 'openai' | 'none';

export type AgyOnboardingStatus = 'idle' | 'installing' | 'signing_in' | 'done' | 'error';

export interface SuggestRenderDecisionInput {
  suggestionStatus: SuggestionStatus;
  autoSuggest: boolean;
  authMode: AuthMode;
  onboardingStatus: AgyOnboardingStatus;
  isSent: boolean;
  hasDraftText: boolean;
}

export type SuggestBodyMode =
  | 'onboarding_active'
  | 'sent'
  | 'working'
  | 'needs_auth_setup'
  | 'idle'
  | 'disabled'
  | 'error'
  | 'skeleton'
  | 'ready';

export interface SuggestRenderDecision {
  bodyMode: SuggestBodyMode;
  showStandaloneOnboardingError: boolean;
}

/**
 * Resolve which Suggested Reply body block to render and whether an async
 * `agy` onboarding error banner must be displayed above it.
 *
 * Invariants:
 * 1. An active install/sign-in flow takes top priority.
 * 2. An unconfigured idle state (`authMode === 'none'` with `autoSuggest`)
 *    routes to `needs_auth_setup` instead of being shadowed by generic `idle`.
 * 3. An `agy` onboarding error is never swallowed: it renders inline inside
 *    `needs_auth_setup`, or as a standalone error banner above every other state.
 */
export function decideSuggestRender(input: SuggestRenderDecisionInput): SuggestRenderDecision {
  const isOnboardingActive =
    input.onboardingStatus === 'installing' || input.onboardingStatus === 'signing_in';
  const isOnboardingError = input.onboardingStatus === 'error';

  if (isOnboardingActive) {
    return { bodyMode: 'onboarding_active', showStandaloneOnboardingError: false };
  }

  const needsAuthSetup =
    input.suggestionStatus === 'needs_key' ||
    (input.suggestionStatus === 'idle' && input.authMode === 'none' && input.autoSuggest);

  let bodyMode: SuggestBodyMode;
  if (input.isSent) {
    bodyMode = 'sent';
  } else if (input.suggestionStatus === 'working') {
    bodyMode = 'working';
  } else if (needsAuthSetup) {
    bodyMode = 'needs_auth_setup';
  } else if (input.suggestionStatus === 'idle') {
    bodyMode = 'idle';
  } else if (input.suggestionStatus === 'disabled') {
    bodyMode = 'disabled';
  } else if (input.suggestionStatus === 'error') {
    bodyMode = 'error';
  } else if (input.suggestionStatus === 'generating' && !input.hasDraftText) {
    bodyMode = 'skeleton';
  } else {
    bodyMode = 'ready';
  }

  return {
    bodyMode,
    showStandaloneOnboardingError: isOnboardingError && bodyMode !== 'needs_auth_setup',
  };
}
