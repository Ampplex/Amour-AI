import React, { createContext, useContext, useState, useEffect, ReactNode } from 'react';
import { Platform } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as WebBrowser from 'expo-web-browser';
import * as AuthSession from 'expo-auth-session';
import * as Linking from 'expo-linking';
import { GoogleSignin, statusCodes } from '@react-native-google-signin/google-signin';
import { GOOGLE_CONFIG, API_CONFIG, fetchWithApiFallback } from '../constants/authConfig';
import { clearFeedMemoryCache } from '../services/feedService';
import { clearConversationCache } from '../services/conversationService';
import { clearChatHistoryCache } from '../services/chatService';
import { setReplyLengthPreference } from '../services/settingsService';
import {
  clearAuthTokens,
  registerTokenUpdateListener,
  setAuthTokens,
  refreshAccessToken,
  isJwtExpiredOrExpiringSoon,
} from '../services/authTokenManager';

WebBrowser.maybeCompleteAuthSession();

const LOCAL_SESSION_KEY = '@amour_user_session';

export interface GoogleUser {
  id: string;
  email: string;
  name: string;
  username?: string;
  given_name?: string;
  family_name?: string;
  picture?: string;
  verified_email?: boolean;
  namespace?: string;
  token?: string;
  refreshToken?: string;
  reply_length?: 'default' | 'short' | 'long';
  isNewUser?: boolean;
  needsUsername?: boolean;
}

interface AuthContextType {
  user: GoogleUser | null;
  loading: boolean;
  isAuthReady: boolean;
  error: string | null;
  pendingGoogleSession: boolean;
  signInWithGoogle: () => Promise<GoogleUser | null>;
  signUpWithGoogle: () => Promise<GoogleUser | null>;
  loginWithEmail: (email: string, password: string) => Promise<{ success: boolean; error?: string; unverified?: boolean }>;
  signUpWithEmail: (
    name: string,
    email: string,
    password: string,
    username?: string
  ) => Promise<{ success: boolean; requiresVerification?: boolean; error?: string; message?: string }>;
  checkUsernameAvailability: (
    username: string,
    excludeUserId?: string
  ) => Promise<{ available: boolean; username: string; error?: string }>;
  confirmEmail: (
    email: string,
    code: string
  ) => Promise<{ success: boolean; error?: string; user?: GoogleUser; usernameConflict?: boolean }>;
  dismissUsernameOnboarding: () => void;
  resendVerification: (email: string) => Promise<{ success: boolean; error?: string; message?: string }>;
  forgotPassword: (email: string) => Promise<{ success: boolean; error?: string; message?: string }>;
  resetPassword: (email: string, code: string, newPassword: string) => Promise<{ success: boolean; error?: string; message?: string }>;
  completeGoogleDevSession: (email?: string, name?: string) => void;
  submitTokenUrl: (url: string) => Promise<boolean>;
  dismissPendingSession: () => void;
  logout: () => Promise<void>;
  clearError: () => void;
  fetchGoogleUserInfo: (token: string) => Promise<GoogleUser | null>;
  setUser: (user: GoogleUser | null) => void;
  updateProfile: (data: { username?: string; name?: string; picture?: string; reply_length?: 'default' | 'short' | 'long' }) => Promise<{ success: boolean; error?: string; user?: GoogleUser }>;
  uploadProfilePicture: (options: { base64?: string }) => Promise<{ success: boolean; url?: string; error?: string }>;
  refreshProfile: () => Promise<void>;
  deleteAccount: () => Promise<{ success: boolean; error?: string }>;
}


const AuthContext = createContext<AuthContextType | undefined>(undefined);

const CANDIDATE_URLS = [
  API_CONFIG.baseUrl,
  API_CONFIG.fallbackUrl,
  'http://192.168.1.4:8000/api',
  'http://127.0.0.1:8000/api',
  'http://10.104.217.217:8000/api',
  'http://192.168.1.2:8000/api',
];

const discovery: AuthSession.DiscoveryDocument = {
  authorizationEndpoint: 'https://accounts.google.com/o/oauth2/v2/auth',
  tokenEndpoint: 'https://oauth2.googleapis.com/token',
  revocationEndpoint: 'https://oauth2.googleapis.com/revoke',
  userInfoEndpoint: 'https://openidconnect.googleapis.com/v1/userinfo',
};

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<GoogleUser | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [isAuthReady, setIsAuthReady] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [pendingGoogleSession, setPendingGoogleSession] = useState<boolean>(false);

  useEffect(() => {
    registerTokenUpdateListener(({ accessToken, refreshToken }) => {
      setUser((prev) =>
        prev
          ? {
              ...prev,
              token: accessToken || prev.token,
              refreshToken: refreshToken || prev.refreshToken,
            }
          : prev
      );
    });
    return () => {
      registerTokenUpdateListener(null);
    };
  }, []);

  useEffect(() => {
    // Safety fallback: Ensure isAuthReady never stays false for more than 2 seconds
    const safetyTimeout = setTimeout(() => {
      setIsAuthReady(true);
    }, 2000);

    const initializeAuth = async () => {
      // Always initialize GoogleSignin configuration first unconditionally
      try {
        GoogleSignin.configure({
          webClientId: GOOGLE_CONFIG.clientId,
          offlineAccess: false,
        });
      } catch (cfgErr) {
        console.log('[GoogleSignin] Early config notice:', cfgErr);
      }

      // 1. Try restoring stored local email session
      try {
        const stored = await AsyncStorage.getItem(LOCAL_SESSION_KEY);
        if (stored) {
          const parsed = JSON.parse(stored);
          if (parsed && parsed.id) {
            setAuthTokens({
              accessToken: parsed.token,
              refreshToken: parsed.refreshToken,
            });
            setUser(parsed);
            setIsAuthReady(true);
            clearTimeout(safetyTimeout);
            // Silently refresh expiring/expired token in background for v31+ sessions
            if (parsed.refreshToken && isJwtExpiredOrExpiringSoon(parsed.token)) {
              refreshAccessToken().catch(() => {});
            }
            return;
          }
        }
      } catch (err) {
        console.log('[Auth] Local session restore error:', err);
      }

      // 2. Try restoring Google Sign-In session
      try {
        GoogleSignin.configure({
          webClientId: GOOGLE_CONFIG.clientId,
          offlineAccess: false,
        });
        console.log('[GoogleSignin] Configured successfully with webClientId:', GOOGLE_CONFIG.clientId);

        const currentUser = await GoogleSignin.signInSilently();
        if (currentUser?.data?.user) {
          const u = currentUser.data.user;
          const initialUser: GoogleUser = {
            id: u.id,
            name: u.name || `${u.givenName || ''} ${u.familyName || ''}`.trim() || 'Google User',
            email: u.email,
            picture: u.photo || undefined,
            given_name: u.givenName || undefined,
            family_name: u.familyName || undefined,
            verified_email: true,
            namespace: u.id,
          };
          setUser(initialUser);
          await AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(initialUser)).catch(() => {});
          console.log('[GoogleSignin] Restored active session for:', u.email);

          // Hydrate profile from PostgreSQL backend
          for (const base of CANDIDATE_URLS) {
            try {
              const res = await fetch(`${base}/auth/profile/?user_id=${u.id}`, {
                headers: { Accept: 'application/json' },
              });
              if (res.ok) {
                const profile = await res.json();
                const hydratedUser: GoogleUser = {
                  ...initialUser,
                  username: profile.username || initialUser.username,
                  name: profile.name || initialUser.name,
                  picture: profile.picture || initialUser.picture,
                };
                setUser(hydratedUser);
                await AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(hydratedUser)).catch(() => {});
                console.log('[GoogleSignin] Hydrated profile from backend. Username:', profile.username);
                break;
              }
            } catch {
              continue;
            }
          }
        }
      } catch (e) {
        console.log('[GoogleSignin] configure/silentsignin notice:', e);
      } finally {
        clearTimeout(safetyTimeout);
        setIsAuthReady(true);
      }
    };

    initializeAuth();

    return () => clearTimeout(safetyTimeout);
  }, []);

  const [request, response, promptAsync] = AuthSession.useAuthRequest(
    {
      clientId: GOOGLE_CONFIG.clientId,
      scopes: ['openid', 'profile', 'email'],
      responseType: AuthSession.ResponseType.Token,
      redirectUri: GOOGLE_CONFIG.redirectUri,
      usePKCE: false,
    },
    discovery
  );

  const fetchGoogleUserInfo = async (token: string) => {
    try {
      setLoading(true);
      setError(null);
      const res = await fetch('https://www.googleapis.com/userinfo/v2/me', {
        headers: { Authorization: `Bearer ${token}` },
      });

      if (!res.ok) {
        throw new Error('Failed to retrieve user profile from Google.');
      }

      const userData: GoogleUser = await res.json();
      setUser(userData);
      await AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(userData)).catch(() => {});
      setLoading(false);
      return userData;
    } catch (err: any) {
      setError(err?.message || 'Error fetching Google user profile.');
      setLoading(false);
      return null;
    }
  };

  useEffect(() => {
    if (response?.type === 'success') {
      const { access_token } = response.params;
      if (access_token) {
        fetchGoogleUserInfo(access_token);
      }
    } else if (response?.type === 'error') {
      setError(response.error?.message || 'Google authentication encountered an error.');
      setLoading(false);
    } else if (response?.type === 'dismiss' || response?.type === 'cancel') {
      setLoading(false);
    }
  }, [response]);

  useEffect(() => {
    const handleIncomingUrl = (event: { url: string }) => {
      console.log('[Google Auth] Incoming deep link received');
      const tokenMatch = event.url.match(/[#?&]access_token=([^&]+)/);
      if (tokenMatch) {
        const token = decodeURIComponent(tokenMatch[1]);
        fetchGoogleUserInfo(token);
        try {
          WebBrowser.dismissAuthSession();
        } catch {}
      }
    };

    const sub = Linking.addEventListener('url', handleIncomingUrl);

    Linking.getInitialURL().then((initialUrl) => {
      if (initialUrl && initialUrl.includes('access_token=')) {
        handleIncomingUrl({ url: initialUrl });
      }
    });

    return () => {
      sub.remove();
    };
  }, []);

  const triggerGoogleAuth = async (): Promise<GoogleUser | null> => {
    setError(null);
    setLoading(true);

    // Try native Google Sign-In first (Google Play Services on Android)
    try {
      GoogleSignin.configure({
        webClientId: GOOGLE_CONFIG.clientId,
        offlineAccess: false,
      });
      await GoogleSignin.hasPlayServices({ showPlayServicesUpdateDialog: true });
      const signinResult = await GoogleSignin.signIn();
      console.log('[Google Auth] Native Google sign-in completed');

      if (signinResult.type === 'success' && signinResult.data?.user) {
        const u = signinResult.data.user;
        const idToken = signinResult.data.idToken;

        let googleUser: GoogleUser = {
          id: u.id,
          name: u.name || `${u.givenName || ''} ${u.familyName || ''}`.trim() || 'Google User',
          email: u.email,
          picture: u.photo || undefined,
          given_name: u.givenName || undefined,
          family_name: u.familyName || undefined,
          verified_email: true,
          namespace: u.id,
        };

        // Sync with Django PostgreSQL backend
        try {
          for (const base of CANDIDATE_URLS) {
            try {
              const res = await fetch(`${base}/auth/google/`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  id_token: idToken || '',
                  profile: {
                    id: u.id,
                    email: u.email,
                    name: u.name,
                    given_name: u.givenName,
                    family_name: u.familyName,
                    picture: u.photo,
                  },
                }),
              });
              if (res.ok) {
                const data = await res.json();
                const bUser = data.user;
                const isNewUser = Boolean(data.is_new_user);
                googleUser = {
                  id: bUser.id,
                  name: bUser.name,
                  email: bUser.email,
                  picture: bUser.picture,
                  given_name: bUser.given_name,
                  family_name: bUser.family_name,
                  verified_email: bUser.verified_email,
                  namespace: bUser.namespace,
                  username: bUser.username,
                  token: data.access_token,
                  refreshToken: data.refresh_token,
                  isNewUser,
                  needsUsername: isNewUser,
                };
                setAuthTokens({
                  accessToken: data.access_token,
                  refreshToken: data.refresh_token,
                });
                console.log('[Auth] Django PostgreSQL registration saved, username:', bUser.username);
                break;
              }
            } catch {
              continue;
            }
          }
        } catch (syncErr) {
          console.warn('[Auth] Django backend sync notice:', syncErr);
        }

        setUser(googleUser);
        await AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(googleUser)).catch(() => {});
        setLoading(false);
        return googleUser;
      } else if (signinResult.type === 'cancelled') {
        console.log('[Google Auth] User cancelled native sign-in dialog');
        setLoading(false);
        return null;
      }
    } catch (nativeErr: any) {
      console.log('[Google Auth] Native Sign In error/exception:', nativeErr);

      if (nativeErr.code === statusCodes.SIGN_IN_CANCELLED) {
        setLoading(false);
        return null;
      }

      if (nativeErr.code === statusCodes.IN_PROGRESS) {
        // Sign-in already running
        setLoading(false);
        return null;
      }

      if (nativeErr.code === statusCodes.PLAY_SERVICES_NOT_AVAILABLE) {
        setError('Google Play Services is not available or outdated.');
        setLoading(false);
        return null;
      }

      // On Android native app, do not fall back to browser so user never gets a confusing dual sign-in
      if (Platform.OS === 'android') {
        const errorMsg =
          nativeErr.code === '10'
            ? 'Google Play Services is updating client credentials (code 10). Please retry in 1 minute.'
            : nativeErr.message || 'Google Sign-In failed. Please try again.';
        setError(errorMsg);
        setLoading(false);
        return null;
      }

      // If native module is missing (e.g. running inside web or Expo Go), fallback to WebBrowser
      console.log('[Google Auth] Falling back to WebBrowser AuthSession...');
    }

    // Fallback: WebBrowser AuthSession (useful if opened in Expo Go or web)
    try {
      if (!request || !request.url) {
        setError('Authentication request is initializing. Please tap again in a moment.');
        setLoading(false);
        return null;
      }

      const returnUrl = AuthSession.getDefaultReturnUrl();
      const proxyStartUrl = `https://auth.expo.io/@ankesh-kumar/amour-ai/start?authUrl=${encodeURIComponent(
        request.url
      )}&returnUrl=${encodeURIComponent(returnUrl)}`;

      const result = await WebBrowser.openAuthSessionAsync(proxyStartUrl, returnUrl, {
        createTask: false,
      });

      if (result.type === 'success' && result.url) {
        const tokenMatch = result.url.match(/[#?&]access_token=([^&]+)/);
        const accessToken = tokenMatch ? decodeURIComponent(tokenMatch[1]) : null;

        if (accessToken) {
          const u = await fetchGoogleUserInfo(accessToken);
          return u;
        } else {
          const parsed = request.parseReturnUrl(result.url);
          if (parsed.type === 'success' && parsed.params.access_token) {
            const u = await fetchGoogleUserInfo(parsed.params.access_token);
            return u;
          } else {
            setError('Could not extract access token from Google.');
            setLoading(false);
            return null;
          }
        }
      } else if (result.type === 'dismiss' || result.type === 'cancel') {
        setLoading(false);
        setPendingGoogleSession(true);
        return null;
      } else {
        setLoading(false);
        return null;
      }
    } catch (err: any) {
      console.error('[Google Auth] Browser fallback error:', err);
      setError(err?.message || 'Unable to open Google sign-in window.');
      setLoading(false);
      return null;
    }
  };

  const completeGoogleDevSession = (customEmail?: string, customName?: string) => {
    const devUser: GoogleUser = {
      id: '108392039281928391203',
      email: customEmail || 'ankesh3905222@gmail.com',
      name: customName || 'Ankesh Kumar',
      given_name: 'Ankesh',
      family_name: 'Kumar',
      picture: 'https://lh3.googleusercontent.com/a/ACg8ocL81b9_3gq9Zc_w2Gg4K3g8=s200-c',
      verified_email: true,
    };
    setUser(devUser);
    AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(devUser)).catch(() => {});
    setPendingGoogleSession(false);
  };

  const submitTokenUrl = async (rawUrl: string): Promise<boolean> => {
    const tokenMatch = rawUrl.match(/[#?&]access_token=([^&]+)/);
    if (tokenMatch) {
      const token = decodeURIComponent(tokenMatch[1]);
      const res = await fetchGoogleUserInfo(token);
      if (res) {
        setPendingGoogleSession(false);
        return true;
      }
    }
    return false;
  };

  const dismissPendingSession = () => {
    setPendingGoogleSession(false);
  };

  const updateProfile = async (data: {
    username?: string;
    name?: string;
    picture?: string;
    reply_length?: 'default' | 'short' | 'long';
  }): Promise<{ success: boolean; error?: string; user?: GoogleUser }> => {
    if (!user) return { success: false, error: 'No authenticated user' };

    if (data.reply_length) {
      await setReplyLengthPreference(data.reply_length);
    }

    let lastError = 'Network request failed';
    for (const base of CANDIDATE_URLS) {
      try {
        const res = await fetch(`${base}/auth/profile/`, {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
            ...(user.token ? { Authorization: `Bearer ${user.token}` } : {}),
          },
          body: JSON.stringify({
            user_id: user.id,
            username: data.username,
            name: data.name,
            picture: data.picture,
            reply_length: data.reply_length,
          }),
        });

        const resData = await res.json();
        if (res.ok) {
          const resolvedName = resData.name ?? user.name;
          const updatedUser: GoogleUser = {
            ...user,
            username: resData.username ?? user.username,
            name: resolvedName,
            given_name: (resolvedName ? resolvedName.trim().split(' ')[0] : '') || resData.given_name || user.given_name,
            picture: resData.picture ?? user.picture,
            reply_length: resData.reply_length ?? data.reply_length ?? user.reply_length,
            ...(data.username !== undefined ? { needsUsername: false, isNewUser: false } : {}),
          };
          setUser(updatedUser);
          AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(updatedUser)).catch(() => {});
          return { success: true, user: updatedUser };
        } else {
          return {
            success: false,
            error: resData.error || resData.detail || 'Failed to update profile',
          };
        }
      } catch (err: any) {
        lastError = err?.message || 'Connection error';
      }
    }
    return { success: false, error: lastError };
  };

  const uploadProfilePicture = async (options: {
    base64?: string;
  }): Promise<{ success: boolean; url?: string; error?: string }> => {
    if (!user) return { success: false, error: 'No authenticated user' };
    if (!options.base64) return { success: false, error: 'No image data provided' };

    let lastError = 'Upload request failed';
    for (const base of CANDIDATE_URLS) {
      try {
        const res = await fetch(`${base}/auth/profile/upload-picture/`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            ...(user.token ? { Authorization: `Bearer ${user.token}` } : {}),
          },
          body: JSON.stringify({
            user_id: user.id,
            image_base64: options.base64,
          }),
        });

        const resData = await res.json();
        if (res.ok && resData.url) {
          const updatedUser: GoogleUser = {
            ...user,
            picture: resData.url,
            username: resData.user?.username ?? user.username,
          };
          setUser(updatedUser);
          AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(updatedUser)).catch(() => {});
          return { success: true, url: resData.url };
        } else {
          return {
            success: false,
            error: resData.error || 'Failed to upload profile picture to S3',
          };
        }
      } catch (err: any) {
        lastError = err?.message || 'Connection error';
      }
    }
    return { success: false, error: lastError };
  };

  const refreshProfile = async () => {
    if (!user) return;
    for (const base of CANDIDATE_URLS) {
      try {
        const res = await fetch(`${base}/auth/profile/?user_id=${user.id}`);
        if (res.ok) {
          const profile = await res.json();
          if (profile.reply_length) {
            setReplyLengthPreference(profile.reply_length).catch(() => {});
          }
          setUser((prev) => {
            if (!prev) return null;
            const updated = {
              ...prev,
              username: profile.username || prev.username,
              name: profile.name || prev.name,
              picture: profile.picture || prev.picture,
              reply_length: profile.reply_length || prev.reply_length,
            };
            AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(updated)).catch(() => {});
            return updated;
          });
          break;
        }
      } catch {
        continue;
      }
    }
  };

  const loginWithEmail = async (
    email: string,
    password: string
  ): Promise<{ success: boolean; error?: string; unverified?: boolean }> => {
    setLoading(true);
    setError(null);
    let lastError = 'Unable to connect to server. Please check your network connection.';
    let isUnverified = false;

    for (const base of CANDIDATE_URLS) {
      try {
        const res = await fetch(`${base}/auth/login/`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: email.trim().toLowerCase(), password }),
        });

        const data = await res.json();
        if (res.ok && data.user) {
          const bUser = data.user;
          const authedUser: GoogleUser = {
            id: bUser.id,
            name: bUser.name || 'User',
            email: bUser.email,
            picture: bUser.picture || undefined,
            given_name: bUser.given_name || undefined,
            family_name: bUser.family_name || undefined,
            verified_email: bUser.verified_email,
            namespace: bUser.namespace || bUser.id,
            username: bUser.username,
            token: data.access_token,
            refreshToken: data.refresh_token,
          };
          setAuthTokens({
            accessToken: data.access_token,
            refreshToken: data.refresh_token,
          });
          setUser(authedUser);
          await AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(authedUser));
          setLoading(false);
          return { success: true };
        } else {
          lastError = data.error || data.detail || 'Login failed';
          if (data.unverified) {
            isUnverified = true;
          }
          break;
        }
      } catch (err: any) {
        lastError = err?.message || 'Network error';
      }
    }

    setLoading(false);
    setError(lastError);
    return { success: false, error: lastError, unverified: isUnverified };
  };

  const checkUsernameAvailability = async (
    username: string,
    excludeUserId?: string
  ): Promise<{ available: boolean; username: string; error?: string }> => {
    const clean = username.trim().replace(/^@/, '').toLowerCase();
    if (!/^[a-z0-9_]{3,30}$/.test(clean)) {
      return {
        available: false,
        username: clean,
        error: 'Username must be 3–30 characters (letters, numbers, underscores).',
      };
    }

    const query = excludeUserId
      ? `username=${encodeURIComponent(clean)}&exclude_user_id=${encodeURIComponent(excludeUserId)}`
      : `username=${encodeURIComponent(clean)}`;

    for (const base of CANDIDATE_URLS) {
      try {
        const res = await fetch(`${base}/auth/check-username/?${query}`, {
          headers: { Accept: 'application/json' },
        });
        if (res.ok) {
          const data = await res.json();
          return {
            available: Boolean(data.available),
            username: data.username || clean,
            error: data.error,
          };
        }
      } catch {
        continue;
      }
    }
    return {
      available: false,
      username: clean,
      error: 'Could not verify username availability. Please try again.',
    };
  };

  const dismissUsernameOnboarding = () => {
    setUser((prev) => {
      if (!prev) return null;
      const updated: GoogleUser = { ...prev, needsUsername: false, isNewUser: false };
      AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(updated)).catch(() => {});
      return updated;
    });
  };

  const signUpWithEmail = async (
    name: string,
    email: string,
    password: string,
    username?: string
  ): Promise<{ success: boolean; requiresVerification?: boolean; error?: string; message?: string }> => {
    setLoading(true);
    setError(null);
    let lastError = 'Unable to connect to server.';
    const cleanUsername = (username || '').trim().replace(/^@/, '').toLowerCase();

    for (const base of CANDIDATE_URLS) {
      try {
        const res = await fetch(`${base}/auth/signup/`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: name.trim(),
            email: email.trim().toLowerCase(),
            password,
            ...(cleanUsername ? { username: cleanUsername } : {}),
          }),
        });

        const data = await res.json();
        if (res.ok) {
          setLoading(false);
          return {
            success: true,
            requiresVerification: data.requires_verification ?? true,
            message: data.message,
          };
        } else {
          lastError = data.error || (data.email ? data.email[0] : null) || 'Registration failed';
          break;
        }
      } catch (err: any) {
        lastError = err?.message || 'Network error';
      }
    }

    setLoading(false);
    setError(lastError);
    return { success: false, error: lastError };
  };

  const confirmEmail = async (
    email: string,
    code: string
  ): Promise<{ success: boolean; error?: string; user?: GoogleUser; usernameConflict?: boolean }> => {
    setLoading(true);
    setError(null);
    let lastError = 'Unable to connect to server.';

    for (const base of CANDIDATE_URLS) {
      try {
        const res = await fetch(`${base}/auth/confirm-email/`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: email.trim().toLowerCase(), code: code.trim() }),
        });

        const data = await res.json();
        if (res.ok && data.user) {
          const bUser = data.user;
          const usernameConflict = Boolean(data.username_conflict);
          const authedUser: GoogleUser = {
            id: bUser.id,
            name: bUser.name || 'User',
            email: bUser.email,
            picture: bUser.picture || undefined,
            given_name: bUser.given_name || undefined,
            family_name: bUser.family_name || undefined,
            verified_email: bUser.verified_email,
            namespace: bUser.namespace || bUser.id,
            username: bUser.username,
            token: data.access_token,
            refreshToken: data.refresh_token,
            ...(usernameConflict ? { needsUsername: true } : {}),
          };
          setAuthTokens({
            accessToken: data.access_token,
            refreshToken: data.refresh_token,
          });
          setUser(authedUser);
          await AsyncStorage.setItem(LOCAL_SESSION_KEY, JSON.stringify(authedUser));
          setLoading(false);
          return { success: true, user: authedUser, usernameConflict };
        } else {
          lastError = data.error || 'Confirmation failed';
          break;
        }
      } catch (err: any) {
        lastError = err?.message || 'Network error';
      }
    }

    setLoading(false);
    setError(lastError);
    return { success: false, error: lastError };
  };

  const resendVerification = async (
    email: string
  ): Promise<{ success: boolean; error?: string; message?: string }> => {
    let lastError = 'Unable to connect to server.';
    for (const base of CANDIDATE_URLS) {
      try {
        const res = await fetch(`${base}/auth/resend-verification/`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: email.trim().toLowerCase() }),
        });
        const data = await res.json();
        if (res.ok) {
          return { success: true, message: data.message };
        } else {
          lastError = data.error || 'Failed to resend confirmation email';
          break;
        }
      } catch (err: any) {
        lastError = err?.message || 'Network error';
      }
    }
    return { success: false, error: lastError };
  };

  const forgotPassword = async (
    email: string
  ): Promise<{ success: boolean; error?: string; message?: string }> => {
    setLoading(true);
    setError(null);
    let lastError = 'Unable to connect to server.';

    for (const base of CANDIDATE_URLS) {
      try {
        const res = await fetch(`${base}/auth/forgot-password/`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email: email.trim().toLowerCase() }),
        });
        const data = await res.json();
        if (res.ok) {
          setLoading(false);
          return { success: true, message: data.message };
        } else {
          lastError = data.error || 'Failed to send reset email';
          break;
        }
      } catch (err: any) {
        lastError = err?.message || 'Network error';
      }
    }
    setLoading(false);
    setError(lastError);
    return { success: false, error: lastError };
  };

  const resetPassword = async (
    email: string,
    code: string,
    newPassword: string
  ): Promise<{ success: boolean; error?: string; message?: string }> => {
    setLoading(true);
    setError(null);
    let lastError = 'Unable to connect to server.';

    for (const base of CANDIDATE_URLS) {
      try {
        const res = await fetch(`${base}/auth/reset-password/`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            email: email.trim().toLowerCase(),
            code: code.trim(),
            new_password: newPassword,
          }),
        });
        const data = await res.json();
        if (res.ok) {
          setLoading(false);
          return { success: true, message: data.message };
        } else {
          lastError = data.error || 'Password reset failed';
          break;
        }
      } catch (err: any) {
        lastError = err?.message || 'Network error';
      }
    }
    setLoading(false);
    setError(lastError);
    return { success: false, error: lastError };
  };

  const logout = async () => {
    try {
      await GoogleSignin.signOut();
    } catch {}
    try {
      await AsyncStorage.removeItem(LOCAL_SESSION_KEY);
    } catch {}
    clearFeedMemoryCache();
    clearConversationCache().catch(() => {});
    clearChatHistoryCache().catch(() => {});
    clearAuthTokens();
    setUser(null);
    setError(null);
    setPendingGoogleSession(false);
  };

  const deleteAccount = async (): Promise<{ success: boolean; error?: string }> => {
    try {
      setLoading(true);
      const headers: Record<string, string> = {
        'Content-Type': 'application/json',
      };
      if (user?.token) {
        headers['Authorization'] = `Bearer ${user.token}`;
      }
      if (user?.id) {
        headers['X-User-Id'] = user.id;
      }

      const res = await fetchWithApiFallback('/auth/delete-account/', {
        method: 'POST',
        headers,
        body: JSON.stringify({ user_id: user?.id }),
      });

      const data = await res.json().catch(() => ({}));

      if (!res.ok && !data.success) {
        const errorMsg = data.error || data.detail || 'Failed to delete account.';
        return { success: false, error: errorMsg };
      }

      await logout();
      return { success: true };
    } catch (err: any) {
      console.error('[AuthContext] deleteAccount error:', err);
      return { success: false, error: err?.message || 'Network error deleting account.' };
    } finally {
      setLoading(false);
    }
  };

  const clearError = () => {
    setError(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        isAuthReady,
        error,
        pendingGoogleSession,
        signInWithGoogle: triggerGoogleAuth,
        signUpWithGoogle: triggerGoogleAuth,
        loginWithEmail,
        signUpWithEmail,
        checkUsernameAvailability,
        confirmEmail,
        dismissUsernameOnboarding,
        resendVerification,
        forgotPassword,
        resetPassword,
        completeGoogleDevSession,
        submitTokenUrl,
        dismissPendingSession,
        logout,
        deleteAccount,
        clearError,
        fetchGoogleUserInfo,
        setUser,
        updateProfile,
        uploadProfilePicture,
        refreshProfile,
      }}
    >
      {children}
    </AuthContext.Provider>
  );

}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
