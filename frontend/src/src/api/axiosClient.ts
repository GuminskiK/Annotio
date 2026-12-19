// src/api/axiosClient.ts
import axios from 'axios';

export const api = axios.create({
  baseURL: '',
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
});

let csrfToken: string | null = null;
let csrfTokenLoaded = false;
let csrfTokenRequest: Promise<string | null> | null = null;

const resetCsrfToken = () => {
  csrfToken = null;
  csrfTokenLoaded = false;
};

const getCsrfToken = async (): Promise<string | null> => {
  if (csrfTokenLoaded) {
    return csrfToken;
  }

  if (!csrfTokenRequest) {
    csrfTokenRequest = api
      .get<{ csrf_token?: unknown }>('/api/auth/csrf')
      .then(({ data }) => {
        csrfToken =
          data &&
          typeof data === 'object' &&
          typeof data.csrf_token === 'string'
            ? data.csrf_token
            : null;
        csrfTokenLoaded = true;
        return csrfToken;
      })
      .finally(() => {
        csrfTokenRequest = null;
      });
  }

  return csrfTokenRequest;
};

api.interceptors.request.use(async (config) => {
  const method = config.method?.toLowerCase();
  if (!method || !['post', 'put', 'patch', 'delete'].includes(method)) {
    return config;
  }

  const token = await getCsrfToken();
  if (token) {
    config.headers.set('X-CSRF-Token', token);
  }
  return config;
});

api.interceptors.response.use(
  (response) => {
    if (/\/api\/auth\/(login(?:\/mfa)?|logout)$/.test(response.config.url ?? '')) {
      resetCsrfToken();
    }
    return response;
  },
  (error) => {
    const invalid2FACode =
      error.response?.status === 401 &&
      error.response?.data?.detail === 'Invalid 2FA code' &&
      /\/api\/2fa\/(enable|disable)$/.test(error.config?.url ?? '');
    if (
      (error.response?.status === 401 && !invalid2FACode) ||
      (error.response?.status === 403 &&
        error.response?.data?.detail === 'CSRF token missing or invalid')
    ) {
      resetCsrfToken();
    }
    if (error.response && error.response.status === 401 && !invalid2FACode) {
      // Zamiast window.location.href, wysyłamy sygnał do aplikacji
      window.dispatchEvent(new Event('auth:unauthorized'));
    }
    return Promise.reject(error);
  }
);