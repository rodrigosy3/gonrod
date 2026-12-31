import type { CatalogResponse, MoneyString, OrderCreateRequest } from '../api/types';

export const OFFLINE_DB_NAME = 'gonrod_pos_offline';
export const OFFLINE_DB_VERSION = 1;
export const CATALOG_STORE_NAME = 'catalog_cache';
export const ORDER_DRAFTS_STORE_NAME = 'order_drafts';

const CATALOG_CACHE_KEY = 'latest';

export interface CachedCatalogRecord {
  key: string;
  catalog: CatalogResponse;
  cachedAt: string;
}

export interface StoredOrderDraft {
  client_operation_id: string;
  payload: OrderCreateRequest;
  summaryLabel: string;
  estimatedTotal: MoneyString;
  createdAt: string;
  lastError: string | null;
  retryCount: number;
}

// Memory fallback strictly for headless test runtimes lacking window.indexedDB
const fallbackCatalogStore = new Map<string, CachedCatalogRecord>();
const fallbackDraftStore = new Map<string, StoredOrderDraft>();

let openDbPromise: Promise<IDBDatabase> | null = null;

function isIndexedDbAvailable(): boolean {
  return typeof window !== 'undefined' && typeof window.indexedDB !== 'undefined' && window.indexedDB !== null;
}

export function resetIndexedDbConnection(): void {
  if (openDbPromise) {
    void openDbPromise
      .then((db) => {
        try {
          db.close();
        } catch {
          // ignore close errors during teardown
        }
      })
      .catch(() => undefined);
  }
  openDbPromise = null;
  fallbackCatalogStore.clear();
  fallbackDraftStore.clear();
}

function openDatabase(): Promise<IDBDatabase> {
  if (openDbPromise) {
    return openDbPromise;
  }

  openDbPromise = new Promise<IDBDatabase>((resolve, reject) => {
    try {
      const request = window.indexedDB.open(OFFLINE_DB_NAME, OFFLINE_DB_VERSION);

      request.onupgradeneeded = () => {
        const db = request.result;
        if (!db.objectStoreNames.contains(CATALOG_STORE_NAME)) {
          db.createObjectStore(CATALOG_STORE_NAME, { keyPath: 'key' });
        }
        if (!db.objectStoreNames.contains(ORDER_DRAFTS_STORE_NAME)) {
          db.createObjectStore(ORDER_DRAFTS_STORE_NAME, { keyPath: 'client_operation_id' });
        }
      };

      request.onsuccess = () => {
        const db = request.result;
        db.onversionchange = () => {
          db.close();
          openDbPromise = null;
        };
        resolve(db);
      };

      request.onerror = () => {
        openDbPromise = null;
        reject(request.error ?? new Error('No se pudo abrir IndexedDB.'));
      };

      request.onblocked = () => {
        openDbPromise = null;
        reject(new Error('El acceso a IndexedDB se encuentra bloqueado.'));
      };
    } catch (err) {
      openDbPromise = null;
      reject(err);
    }
  });

  return openDbPromise;
}

function wrapRequest<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error('Operación IndexedDB fallida.'));
  });
}

async function runTransaction<T>(
  storeName: string,
  mode: IDBTransactionMode,
  executor: (store: IDBObjectStore) => Promise<T>,
): Promise<T> {
  const db = await openDatabase();
  const tx = db.transaction(storeName, mode);
  const store = tx.objectStore(storeName);

  const txComplete = new Promise<void>((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error ?? new Error('Transacción IndexedDB fallida.'));
    tx.onabort = () => reject(tx.error ?? new Error('Transacción IndexedDB abortada.'));
  });

  const result = await executor(store);
  await txComplete;
  return result;
}

export const indexedDbStore = {
  async getCachedCatalog(): Promise<CachedCatalogRecord | null> {
    if (!isIndexedDbAvailable()) {
      const hit = fallbackCatalogStore.get(CATALOG_CACHE_KEY);
      return hit ? structuredClone(hit) : null;
    }
    try {
      return await runTransaction(CATALOG_STORE_NAME, 'readonly', async (store) => {
        const record = await wrapRequest<CachedCatalogRecord | undefined>(
          store.get(CATALOG_CACHE_KEY) as IDBRequest<CachedCatalogRecord | undefined>,
        );
        return record ?? null;
      });
    } catch (err) {
      console.error('[indexedDbStore] Failed to read cached catalog:', err);
      return null;
    }
  },

  async saveCachedCatalog(catalog: CatalogResponse): Promise<CachedCatalogRecord> {
    const record: CachedCatalogRecord = {
      key: CATALOG_CACHE_KEY,
      catalog,
      cachedAt: new Date().toISOString(),
    };
    if (!isIndexedDbAvailable()) {
      fallbackCatalogStore.set(CATALOG_CACHE_KEY, structuredClone(record));
      return record;
    }
    try {
      await runTransaction(CATALOG_STORE_NAME, 'readwrite', async (store) => {
        await wrapRequest(store.put(record));
      });
    } catch (err) {
      console.error('[indexedDbStore] Failed to save cached catalog:', err);
    }
    return record;
  },

  async listOrderDrafts(): Promise<StoredOrderDraft[]> {
    if (!isIndexedDbAvailable()) {
      return Array.from(fallbackDraftStore.values())
        .map((d) => structuredClone(d))
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt));
    }
    try {
      const rows = await runTransaction(ORDER_DRAFTS_STORE_NAME, 'readonly', async (store) => {
        return wrapRequest<StoredOrderDraft[]>(
          store.getAll() as IDBRequest<StoredOrderDraft[]>,
        );
      });
      return [...rows].sort((a, b) => b.createdAt.localeCompare(a.createdAt));
    } catch (err) {
      console.error('[indexedDbStore] Failed to list order drafts:', err);
      return [];
    }
  },

  async getOrderDraft(clientOperationId: string): Promise<StoredOrderDraft | null> {
    if (!isIndexedDbAvailable()) {
      const hit = fallbackDraftStore.get(clientOperationId);
      return hit ? structuredClone(hit) : null;
    }
    try {
      return await runTransaction(ORDER_DRAFTS_STORE_NAME, 'readonly', async (store) => {
        const record = await wrapRequest<StoredOrderDraft | undefined>(
          store.get(clientOperationId) as IDBRequest<StoredOrderDraft | undefined>,
        );
        return record ?? null;
      });
    } catch (err) {
      console.error('[indexedDbStore] Failed to get order draft:', err);
      return null;
    }
  },

  async saveOrderDraft(draft: StoredOrderDraft): Promise<void> {
    if (!isIndexedDbAvailable()) {
      fallbackDraftStore.set(draft.client_operation_id, structuredClone(draft));
      return;
    }
    await runTransaction(ORDER_DRAFTS_STORE_NAME, 'readwrite', async (store) => {
      await wrapRequest(store.put(draft));
    });
  },

  async deleteOrderDraft(clientOperationId: string): Promise<void> {
    if (!isIndexedDbAvailable()) {
      fallbackDraftStore.delete(clientOperationId);
      return;
    }
    await runTransaction(ORDER_DRAFTS_STORE_NAME, 'readwrite', async (store) => {
      await wrapRequest(store.delete(clientOperationId));
    });
  },

  async clearAll(): Promise<void> {
    if (!isIndexedDbAvailable()) {
      fallbackCatalogStore.clear();
      fallbackDraftStore.clear();
      return;
    }
    await runTransaction(CATALOG_STORE_NAME, 'readwrite', async (store) => {
      await wrapRequest(store.clear());
    });
    await runTransaction(ORDER_DRAFTS_STORE_NAME, 'readwrite', async (store) => {
      await wrapRequest(store.clear());
    });
  },
};
