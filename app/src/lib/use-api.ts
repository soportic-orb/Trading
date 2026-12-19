/** Hook per carregar dades de l'API amb estat de càrrega, error i refresc. */

import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';

import type { ApiClient } from '@/lib/api';
import { useSettings } from '@/lib/settings';

/**
 * `deps` són els valors dels quals depèn `fetcher` (p. ex. l'any o un filtre): quan canvien, es torna
 * a carregar. Recarrega també cada cop que la pantalla torna a tenir el focus.
 */
export function useApi<T>(fetcher: (c: ApiClient) => Promise<T>, deps: unknown[] = []) {
  const { client } = useSettings();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const key = JSON.stringify(deps);

  const reload = useCallback(async () => {
    if (!client) return;
    setLoading(true);
    try {
      setData(await fetcher(client));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
    // `fetcher` és una funció nova a cada render; la clau de dependències n'identifica el contingut.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, key]);

  useFocusEffect(
    useCallback(() => {
      reload();
    }, [reload]),
  );

  return { data, error, loading, reload, setData };
}
