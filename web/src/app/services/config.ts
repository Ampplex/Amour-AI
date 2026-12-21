export const GOOGLE_CONFIG = {
  clientId: '665738151857-0f765nnvu4no6qhbdbua132vfv2iu10k.apps.googleusercontent.com',
  redirectUri: typeof window !== 'undefined' ? `${window.location.origin}/login` : 'https://closi.online/login',
};

export const API_CONFIG = {
  baseUrl: 'https://api.closi.online/api',
  candidateUrls: [
    'https://api.closi.online/api',
    'https://amour-ai-v3e4.onrender.com/api',
  ]
};

export async function fetchWithApiFallback(
  path: string,
  init?: RequestInit
): Promise<Response> {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  let lastError: unknown;

  for (let i = 0; i < API_CONFIG.candidateUrls.length; i++) {
    try {
      const res = await fetch(`${API_CONFIG.candidateUrls[i]}${normalizedPath}`, init);
      if (i < API_CONFIG.candidateUrls.length - 1 && res.status >= 502) {
        continue;
      }
      return res;
    } catch (err) {
      lastError = err;
    }
  }

  throw lastError;
}
