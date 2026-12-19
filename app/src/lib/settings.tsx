/** URL del servidor i token, desats a l'iOS Keychain amb expo-secure-store. */

import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

import { ApiClient } from '@/lib/api';

const URL_KEY = 'inversio.server_url';
const TOKEN_KEY = 'inversio.api_token';
const OPTS: SecureStore.SecureStoreOptions = { keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY };

// Al web (només desenvolupament) no hi ha Keychain: es fa servir localStorage.
const webDev = __DEV__ && Platform.OS === 'web';
const store = {
  get: (k: string) => (webDev ? Promise.resolve(globalThis.localStorage?.getItem(k) ?? null) : SecureStore.getItemAsync(k, OPTS)),
  set: (k: string, v: string) => (webDev ? Promise.resolve(globalThis.localStorage?.setItem(k, v)) : SecureStore.setItemAsync(k, v, OPTS)),
  del: (k: string) => (webDev ? Promise.resolve(globalThis.localStorage?.removeItem(k)) : SecureStore.deleteItemAsync(k, OPTS)),
};

interface SettingsValue {
  loaded: boolean;
  serverUrl: string;
  token: string;
  client: ApiClient | null;
  save: (serverUrl: string, token: string) => Promise<void>;
  clear: () => Promise<void>;
}

const SettingsContext = createContext<SettingsValue | null>(null);

export function normalizeUrl(url: string): string {
  return url.trim().replace(/\/+$/, '');
}

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [loaded, setLoaded] = useState(false);
  const [serverUrl, setServerUrl] = useState('');
  const [token, setToken] = useState('');

  useEffect(() => {
    (async () => {
      const [u, t] = await Promise.all([store.get(URL_KEY), store.get(TOKEN_KEY)]);
      setServerUrl(u ?? '');
      setToken(t ?? '');
      setLoaded(true);
    })();
  }, []);

  const save = useCallback(async (u: string, t: string) => {
    const url = normalizeUrl(u);
    await store.set(URL_KEY, url);
    await store.set(TOKEN_KEY, t.trim());
    setServerUrl(url);
    setToken(t.trim());
  }, []);

  const clear = useCallback(async () => {
    await store.del(URL_KEY);
    await store.del(TOKEN_KEY);
    setServerUrl('');
    setToken('');
  }, []);

  const client = useMemo(() => (serverUrl && token ? new ApiClient(serverUrl, token) : null), [serverUrl, token]);

  const value = useMemo(
    () => ({ loaded, serverUrl, token, client, save, clear }),
    [loaded, serverUrl, token, client, save, clear],
  );
  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>;
}

export function useSettings(): SettingsValue {
  const ctx = useContext(SettingsContext);
  if (!ctx) throw new Error('useSettings fora de SettingsProvider');
  return ctx;
}
