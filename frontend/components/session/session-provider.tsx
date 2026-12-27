"use client";

import {
  createContext, Fragment, useCallback, useContext, useEffect, useMemo, useRef, useState,
} from "react";
import type { ExpenseDraft } from "@/components/expenses/expense-provider";
import { sessionApi, type SessionApi } from "@/lib/api";
import type { Me, Organization } from "@/lib/types";
import { ChooseOrganization, ServerUnavailable, SignIn } from "./session-screens";

const CHANNEL = "ledgerpulse.session";

/** Every tab shares one session, so the others must look it up again. */
export function tellOtherTabs() {
  const channel = new BroadcastChannel(CHANNEL);
  channel.postMessage("changed");
  channel.close();
}

interface Session {
  organization: Organization;
  organizations: Organization[];
  chooseOrganization: (id: string) => Promise<void>;
  /** Only an owner may. */
  renameOrganization: (name: string) => Promise<void>;
  signOut: () => Promise<void>;
  /** Half-typed entries by workspace, so a session that ends in the middle of one does not lose it. */
  drafts: Map<string, ExpenseDraft>;
  userId: string;
  /** This person in this organization. */
  workspace: string;
}

type State =
  | { status: "loading" }
  | { status: "unavailable"; message: string }
  | { status: "signed-out"; ended: boolean }
  | { status: "signed-in"; me: Me };

const SessionContext = createContext<Session | null>(null);

/** Null on sample data, which has no sign-in. */
export const useSession = () => useContext(SessionContext);

interface SessionProviderProps {
  /** Shown while the session is being looked up. */
  fallback: React.ReactNode;
  children: React.ReactNode;
}

/**
 * Someone who was added after signing in, or removed from another organization, has nothing to choose either. Whoever has
 * none left gets one of their own. A sign-in does the same on the server, so this is only for a session that goes on.
 */
async function intoTheOnlyOne(client: SessionApi, me: Me | null): Promise<Me | null> {
  if (me?.organizations.length === 0) return client.openOrganization();
  if (me?.organizations.length !== 1 || me.active_organization_id === me.organizations[0].id) return me;
  return client.chooseOrganization(me.organizations[0].id);
}

/** Shows the pages only to someone who is signed in and works in one organization. */
export function SessionProvider(props: SessionProviderProps) {
  return sessionApi ? <LiveSession client={sessionApi} {...props} /> : props.children;
}

function LiveSession({ client, fallback, children }: SessionProviderProps & { client: SessionApi }) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [drafts] = useState(() => new Map<string, ExpenseDraft>());
  const otherTabs = useRef<BroadcastChannel | null>(null);
  const lookups = useRef(0);

  const lookUp = useCallback(async () => {
    const lookup = ++lookups.current;
    const next = await client.me().then((me) => intoTheOnlyOne(client, me)).then(
      (me): State => (me ? { status: "signed-in", me } : { status: "signed-out", ended: false }),
      (cause): State => ({ status: "unavailable", message: cause instanceof Error ? cause.message : "" }),
    );
    if (lookup !== lookups.current) return;
    if (next.status === "signed-out") drafts.clear();
    setState(next);
  }, [client, drafts]);

  useEffect(() => {
    void lookUp();
    const stop = client.onSessionEnded(() => setState({ status: "signed-out", ended: true }));
    // Every tab shares one session. Without this, a tab could show one organization and save into another.
    const channel = new BroadcastChannel(CHANNEL);
    channel.onmessage = () => {
      setState({ status: "loading" });
      void lookUp();
    };
    otherTabs.current = channel;
    return () => {
      stop();
      channel.close();
    };
  }, [client, lookUp]);

  const enter = useCallback((me: Me) => {
    lookups.current++;
    otherTabs.current?.postMessage("changed");
    setState({ status: "signed-in", me });
  }, []);
  const chooseOrganization = useCallback(
    async (id: string) => enter(await client.chooseOrganization(id)),
    [client, enter],
  );
  const renameOrganization = useCallback(
    async (name: string) => {
      await client.renameOrganization(name);
      const me = await client.me();
      if (me) setState({ status: "signed-in", me });
    },
    [client],
  );
  const signOut = useCallback(async () => {
    await client.signOut();
    lookups.current++;
    drafts.clear();
    otherTabs.current?.postMessage("changed");
    setState({ status: "signed-out", ended: false });
  }, [client, drafts]);

  const me = state.status === "signed-in" ? state.me : null;
  const organization = me?.organizations.find(({ id }) => id === me.active_organization_id);
  const workspace = `${me?.user.id}:${organization?.id}`;
  const session = useMemo<Session | null>(
    () =>
      me && organization
        ? { organization, organizations: me.organizations, chooseOrganization, renameOrganization, signOut, drafts, workspace, userId: me.user.id }
        : null,
    [me, organization, chooseOrganization, renameOrganization, signOut, drafts, workspace],
  );

  if (state.status === "loading") return fallback;
  if (state.status === "unavailable") return <ServerUnavailable message={state.message} onRetry={lookUp} />;
  if (state.status === "signed-out")
    return (
      <SignIn
        ended={state.ended} onSignIn={async (email, password) => enter(await client.signIn(email, password))}
        onForgot={client.requestPasswordLink}
      />
    );
  if (!organization)
    return (
      <ChooseOrganization organizations={state.me.organizations} onChoose={chooseOrganization} onSignOut={signOut} />
    );
  return (
    <SessionContext value={session}>
      {/* A new key drops everything that was loaded for another person or organization. */}
      <Fragment key={workspace}>{children}</Fragment>
    </SessionContext>
  );
}
