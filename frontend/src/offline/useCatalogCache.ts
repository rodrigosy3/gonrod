import { useCallback, useEffect, useRef, useState } from 'react';
import { catalogApi } from '../api/catalogApi';
import { ApiError } from '../api/httpClient';
import type { CatalogResponse } from '../api/types';
import { indexedDbStore } from './indexedDbStore';

export interface UseCatalogCacheResult {
  catalog: CatalogResponse | null;
  loading: boolean;
  error: string | null;
  isStaleCache: boolean;
  cachedAt: string | null;
  refresh: () => Promise<void>;
}

export function useCatalogCache(): UseCatalogCacheResult {
  const [catalog, setCatalog] = useState<CatalogResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isStaleCache, setIsStaleCache] = useState(false);
  const [cachedAt, setCachedAt] = useState<string | null>(null);
  const hasCachedDataRef = useRef(false);

  const fetchFreshCatalog = useCallback(async (signal?: AbortSignal) => {
    setError(null);
    if (!hasCachedDataRef.current) {
      setLoading(true);
    }
    try {
      const fresh = await catalogApi.getCatalog(signal);
      if (signal?.aborted) {
        return;
      }
      hasCachedDataRef.current = true;
      setCatalog(fresh);
      setIsStaleCache(false);
      const saved = await indexedDbStore.saveCachedCatalog(fresh);
      if (!signal?.aborted) {
        setCachedAt(saved.cachedAt);
      }
    } catch (err) {
      if (signal?.aborted) {
        return;
      }
      console.error('[useCatalogCache] Failed to fetch catalog:', err);
      const message =
        err instanceof ApiError
          ? err.message
          : 'No se pudo cargar la carta desde el servidor.';
      setError(message);
      if (hasCachedDataRef.current) {
        setIsStaleCache(true);
      }
    } finally {
      if (!signal?.aborted) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();

    const bootstrap = async () => {
      // Hydrate immediately from IndexedDB cache before network completes
      const cached = await indexedDbStore.getCachedCatalog();
      if (!controller.signal.aborted && cached) {
        hasCachedDataRef.current = true;
        setCatalog(cached.catalog);
        setCachedAt(cached.cachedAt);
        setIsStaleCache(true);
        setLoading(false);
      }
      await fetchFreshCatalog(controller.signal);
    };

    void bootstrap();
    return () => controller.abort();
  }, [fetchFreshCatalog]);

  const refresh = useCallback(async () => {
    await fetchFreshCatalog();
  }, [fetchFreshCatalog]);

  return {
    catalog,
    loading,
    error,
    isStaleCache,
    cachedAt,
    refresh,
  };
}
