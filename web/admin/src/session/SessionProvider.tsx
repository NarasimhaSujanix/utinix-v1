import { useQuery } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { getMe, meKeys, signOut as postSignOut } from "../api/live/me";
import { mocksOn } from "../config/capabilities";
import { resolveSession, type Session } from "./session";

export interface SessionValue {
  session: Session;
  /** Ends the console session and the identity provider's, then lands on the sign-in screen. */
  signOut: () => void;
  signingOut: boolean;
  /** Why the last sign-out failed, for an aria-live message; empty when it did not. */
  signOutError: string;
  retry: () => void;
}

const Ctx = createContext<SessionValue>({
  session: { state: "loading" },
  signOut: () => undefined,
  signingOut: false,
  signOutError: "",
  retry: () => undefined,
});

export const useSession = () => useContext(Ctx);

/** Lets tests and the sign-in screens render a fixed session without fetching. */
export function SessionContext({ value, children }: { value: SessionValue; children: ReactNode }) {
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function SessionProvider({ children }: { children: ReactNode }) {
  // A missing session is an answer, not an outage: never retried. Kept in memory only (I-3).
  const query = useQuery({ queryKey: meKeys.me, queryFn: getMe, retry: false });
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState("");
  const { refetch } = query;

  const signOut = useCallback(() => {
    setSigningOut(true);
    setSignOutError("");
    postSignOut().then(
      (res) => {
        // The provider's end-session page comes back to this site's root, so the next screen is
        // the sign-in screen. Without it the cookies are still cleared: reload to show that.
        if (res.logout_url) window.location.assign(res.logout_url);
        else window.location.reload();
      },
      (e: unknown) => {
        setSigningOut(false);
        setSignOutError(e instanceof Error ? e.message : "Sign-out failed.");
      },
    );
  }, []);

  const { data, error, isPending } = query;
  const session = useMemo(() => resolveSession({ me: data, error, pending: isPending }, mocksOn), [data, error, isPending]);
  const value = useMemo(
    () => ({ session, signOut, signingOut, signOutError, retry: () => { void refetch(); } }),
    [session, signOut, signingOut, signOutError, refetch],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
