import type { HubView, SettingsView } from "./types";

/**
 * Whether the sign-in door stands in front of the app. It does *not* on a first run: the app
 * opens on the setup, where a key of one's own is the first way in and the account is offered
 * under it — the sign-in is a door inside the setup, never the opening screen. It can still
 * stand later, when this runtime asks for an account (`cloud.required`, the default), setup is
 * already done, none is signed in, no model of one's own is ready (`llm_ready`), and the person
 * has not stepped past it for a key of their own. With a model of one's own the console works
 * signed out: chat, hands, pictures, clips.
 */
export function signInDoorNeeded(hub: Pick<HubView, "account"> | null, settings: Pick<SettingsView, "llm_ready" | "onboarded"> | null, skipped: boolean): boolean {
  if (!hub || !hub.account.required || hub.account.signed_in) return false;
  // first run: the setup comes first, and a key of one's own is the first thing it offers
  if (!settings?.onboarded) return false;
  if (settings.llm_ready) return false;
  return !skipped;
}
