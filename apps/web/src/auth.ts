import { UserManager, WebStorageStateStore } from "oidc-client-ts";

interface RuntimeConfig {
  apiBaseUrl?: string;
  oidcAuthority?: string;
  oidcClientId?: string;
  oidcScope?: string;
}

declare global {
  interface Window {
    __PROMOTION_CONFIG__?: RuntimeConfig;
  }
}

const runtime = window.__PROMOTION_CONFIG__ ?? {};
const authority = runtime.oidcAuthority ?? import.meta.env.VITE_OIDC_AUTHORITY as string | undefined;
const clientId = runtime.oidcClientId ?? import.meta.env.VITE_OIDC_CLIENT_ID as string | undefined;
const scope = runtime.oidcScope ?? import.meta.env.VITE_OIDC_SCOPE as string | undefined;

const manager = authority && clientId
  ? new UserManager({
      authority,
      client_id: clientId,
      redirect_uri: `${window.location.origin}/auth/callback`,
      post_logout_redirect_uri: window.location.origin,
      response_type: "code",
      scope: scope ?? "openid profile promotion-api",
      loadUserInfo: false,
      userStore: new WebStorageStateStore({ store: window.sessionStorage }),
    })
  : null;

export const productionAuthEnabled = () => manager !== null;

export const getApiBaseUrl = () => runtime.apiBaseUrl
  ?? import.meta.env.VITE_API_BASE_URL as string | undefined
  ?? "http://127.0.0.1:8000/api/v1";

export async function initializeAuthentication(): Promise<void> {
  if (!manager || window.location.pathname !== "/auth/callback") return;
  await manager.signinRedirectCallback();
  window.history.replaceState({}, document.title, "/#packets");
}

export async function beginOidcSignIn(): Promise<void> {
  if (!manager) throw new Error("Production identity is not configured.");
  await manager.signinRedirect({ state: { returnTo: window.location.href } });
}

export async function getAccessToken(): Promise<string | null> {
  if (!manager) return null;
  const user = await manager.getUser();
  if (!user || user.expired) return null;
  return user.access_token;
}
