import AsyncStorage from '@react-native-async-storage/async-storage';
import { fetchWithApiFallback } from '../constants/authConfig';

const LOCAL_SESSION_KEY = '@amour_user_session';
const EXPIRY_BUFFER_MS = 2 * 60 * 1000; // Refresh proactively 2 minutes before JWT expiry

type TokenPair = {
  accessToken?: string;
  refreshToken?: string;
};

type TokenUpdateListener = (tokens: TokenPair) => void;

let currentAccessToken: string | undefined;
let currentRefreshToken: string | undefined;
let inFlightRefresh: Promise<string | null> | null = null;
let updateListener: TokenUpdateListener | null = null;

function decodeBase64Url(input: string): string | null {
  try {
    const normalized = input.replace(/-/g, '+').replace(/_/g, '/');
    const padLen = (4 - (normalized.length % 4)) % 4;
    const padded = normalized + '='.repeat(padLen);
    const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=';
    let output = '';
    for (let i = 0; i < padded.length; ) {
      const enc1 = chars.indexOf(padded.charAt(i++));
      const enc2 = chars.indexOf(padded.charAt(i++));
      const enc3 = chars.indexOf(padded.charAt(i++));
      const enc4 = chars.indexOf(padded.charAt(i++));
      if (enc1 < 0 || enc2 < 0) return null;
      const chr1 = (enc1 << 2) | (enc2 >> 4);
      const chr2 = ((enc2 & 15) << 4) | (enc3 >> 2);
      const chr3 = ((enc3 & 3) << 6) | enc4;
      output += String.fromCharCode(chr1);
      if (enc3 !== 64 && enc3 >= 0) output += String.fromCharCode(chr2);
      if (enc4 !== 64 && enc4 >= 0) output += String.fromCharCode(chr3);
    }
    return output;
  } catch {
    return null;
  }
}

export function getJwtExpiryMs(token?: string): number | null {
  if (!token) return null;
  const parts = token.split('.');
  if (parts.length !== 3) return null;
  const decoded = decodeBase64Url(parts[1]);
  if (!decoded) return null;
  try {
    const payload = JSON.parse(decoded);
    if (typeof payload?.exp === 'number') {
      return payload.exp * 1000;
    }
  } catch {
    return null;
  }
  return null;
}

export function isJwtExpiredOrExpiringSoon(token?: string, bufferMs = EXPIRY_BUFFER_MS): boolean {
  const expMs = getJwtExpiryMs(token);
  if (expMs === null) return false;
  return Date.now() + bufferMs >= expMs;
}

export function setAuthTokens(tokens: TokenPair): void {
  currentAccessToken = tokens.accessToken || undefined;
  currentRefreshToken = tokens.refreshToken || undefined;
}

export function clearAuthTokens(): void {
  currentAccessToken = undefined;
  currentRefreshToken = undefined;
  inFlightRefresh = null;
}

export function registerTokenUpdateListener(listener: TokenUpdateListener | null): void {
  updateListener = listener;
}

async function persistRefreshedTokens(accessToken: string, refreshToken: string): Promise<void> {
  currentAccessToken = accessToken;
  currentRefreshToken = refreshToken;
  try {
    const raw = await AsyncStorage.getItem(LOCAL_SESSION_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object') {
        const next = {
          ...parsed,
          token: accessToken,
          refreshToken,
        };
        await AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(next));
      }
    }
  } catch {
    // non-fatal
  }
  if (updateListener) {
    try {
      updateListener({ accessToken, refreshToken });
    } catch {
      // non-fatal
    }
  }
}

/**
 * Deduplicated silent JWT refresh using the stored refresh token.
 * Never logs out or clears session on failure so older/offline users remain unaffected.
 */
export async function refreshAccessToken(): Promise<string | null> {
  if (!currentRefreshToken) {
    return null;
  }
  if (inFlightRefresh) {
    return inFlightRefresh;
  }

  const refreshToUse = currentRefreshToken;
  inFlightRefresh = (async () => {
    try {
      const res = await fetchWithApiFallback('/auth/refresh/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refreshToUse }),
      });
      if (!res.ok) {
        return null;
      }
      const data = await res.json().catch(() => ({}));
      const nextAccess = typeof data?.access_token === 'string' ? data.access_token : '';
      const nextRefresh =
        typeof data?.refresh_token === 'string' && data.refresh_token
          ? data.refresh_token
          : refreshToUse;
      if (!nextAccess) {
        return null;
      }
      await persistRefreshedTokens(nextAccess, nextRefresh);
      return nextAccess;
    } catch {
      return null;
    } finally {
      inFlightRefresh = null;
    }
  })();

  return inFlightRefresh;
}

/**
 * Returns a fresh access token when possible.
 * - If near-expired/expired AND refreshToken exists: silently refreshes once.
 * - If expired AND no refreshToken exists (legacy v29/v30 session): returns undefined so
 *   AllowAny endpoints succeed directly without a wasted 401 roundtrip.
 */
export async function getUsableAccessToken(explicitToken?: string): Promise<string | undefined> {
  const candidate = currentAccessToken || explicitToken;
  if (!candidate) {
    if (currentRefreshToken) {
      const refreshed = await refreshAccessToken();
      return refreshed || undefined;
    }
    return undefined;
  }

  if (isJwtExpiredOrExpiringSoon(candidate)) {
    if (currentRefreshToken) {
      const refreshed = await refreshAccessToken();
      if (refreshed) return refreshed;
    }
    // Avoid sending an already-expired token if we couldn't refresh it
    if (isJwtExpiredOrExpiringSoon(candidate, 0)) {
      return undefined;
    }
  }

  return candidate;
}

/**
 * Executes a request with proactive token refresh and a single 401 retry:
 * 1. Sends with the best usable Bearer token.
 * 2. On 401, refreshes once via /auth/refresh/ and retries.
 * 3. If refresh is unavailable (legacy session with no refreshToken), retries once without
 *    the stale Bearer header so AllowAny endpoints never break for upgraded users.
 */
export async function fetchWithAuthRetry(
  doFetch: (accessToken?: string) => Promise<Response>,
  explicitToken?: string
): Promise<Response> {
  const tokenToUse = await getUsableAccessToken(explicitToken);
  let res = await doFetch(tokenToUse);

  if (res.status === 401 && tokenToUse) {
    const refreshed = await refreshAccessToken();
    if (refreshed && refreshed !== tokenToUse) {
      res = await doFetch(refreshed);
    } else {
      res = await doFetch(undefined);
    }
  }

  return res;
}
