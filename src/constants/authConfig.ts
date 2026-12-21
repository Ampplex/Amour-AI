export const GOOGLE_CONFIG = {
  clientId: '665738151857-0f765nnvu4no6qhbdbua132vfv2iu10k.apps.googleusercontent.com',
  redirectUri: 'https://auth.expo.io/@ankesh-kumar/amour-ai',
};

export const API_CONFIG = {
  baseUrl: 'https://api.closi.online/api',
  fallbackUrl: 'https://amour-ai-v3e4.onrender.com/api',
};

/**
 * Fetches an API path against the primary domain with automatic fallback to the
 * legacy Render backend on network failure or gateway errors during DNS cutover.
 */
export async function fetchWithApiFallback(
  path: string,
  init?: RequestInit
): Promise<Response> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const urls = [API_CONFIG.baseUrl, API_CONFIG.fallbackUrl];
  let lastError: unknown;

  for (let i = 0; i < urls.length; i++) {
    try {
      const res = await fetch(`${urls[i]}${normalizedPath}`, init);
      if (i < urls.length - 1 && res.status >= 502) {
        continue;
      }
      return res;
    } catch (err) {
      lastError = err;
    }
  }

  throw lastError;
}
