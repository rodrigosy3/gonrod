import { apiRequest, isMockModeEnabled } from './httpClient';
import {
  mockCreateIngredient,
  mockCreateProduct,
  mockReplaceIngredientStandards,
  mockUpdateIngredient,
  mockUpdateProduct,
  mockUpdateVariant,
} from './mocks/mockOpsApi';
import { mockGetCatalog } from './mocks/mockPosApi';
import type {
  CatalogResponse,
  IngredientCreateRequest,
  IngredientResponse,
  IngredientStandardsUpdateRequest,
  IngredientUpdateRequest,
  ProductCreateRequest,
  ProductResponse,
  ProductUpdateRequest,
  VariantResponse,
  VariantUpdateRequest,
} from './types';

export const catalogApi = {
  async getCatalog(signal?: AbortSignal): Promise<CatalogResponse> {
    if (isMockModeEnabled()) {
      return mockGetCatalog();
    }
    return apiRequest<CatalogResponse>('/catalog', {
      method: 'GET',
      signal,
    });
  },

  async createProduct(payload: ProductCreateRequest): Promise<ProductResponse> {
    if (isMockModeEnabled()) {
      return mockCreateProduct(payload);
    }
    return apiRequest<ProductResponse>('/catalog/products', {
      method: 'POST',
      body: payload,
    });
  },

  async updateProduct(
    productId: string,
    payload: ProductUpdateRequest,
  ): Promise<ProductResponse> {
    if (isMockModeEnabled()) {
      return mockUpdateProduct(productId, payload);
    }
    return apiRequest<ProductResponse>(`/catalog/products/${encodeURIComponent(productId)}`, {
      method: 'PATCH',
      body: payload,
    });
  },

  async updateVariant(
    variantId: string,
    payload: VariantUpdateRequest,
  ): Promise<VariantResponse> {
    if (isMockModeEnabled()) {
      return mockUpdateVariant(variantId, payload);
    }
    return apiRequest<VariantResponse>(`/catalog/variants/${encodeURIComponent(variantId)}`, {
      method: 'PATCH',
      body: payload,
    });
  },

  async listIngredients(signal?: AbortSignal): Promise<IngredientResponse[]> {
    if (isMockModeEnabled()) {
      const cat = await mockGetCatalog();
      return cat.ingredients;
    }
    return apiRequest<IngredientResponse[]>('/catalog/ingredients', {
      method: 'GET',
      signal,
    });
  },

  async createIngredient(payload: IngredientCreateRequest): Promise<IngredientResponse> {
    if (isMockModeEnabled()) {
      return mockCreateIngredient(payload);
    }
    return apiRequest<IngredientResponse>('/catalog/ingredients', {
      method: 'POST',
      body: payload,
    });
  },

  async updateIngredient(
    ingredientId: string,
    payload: IngredientUpdateRequest,
  ): Promise<IngredientResponse> {
    if (isMockModeEnabled()) {
      return mockUpdateIngredient(ingredientId, payload);
    }
    return apiRequest<IngredientResponse>(
      `/catalog/ingredients/${encodeURIComponent(ingredientId)}`,
      {
        method: 'PATCH',
        body: payload,
      },
    );
  },

  async replaceIngredientStandards(
    ingredientId: string,
    payload: IngredientStandardsUpdateRequest,
  ): Promise<IngredientResponse> {
    if (isMockModeEnabled()) {
      return mockReplaceIngredientStandards(ingredientId, payload);
    }
    return apiRequest<IngredientResponse>(
      `/catalog/ingredients/${encodeURIComponent(ingredientId)}/standards`,
      {
        method: 'PUT',
        body: payload,
      },
    );
  },
};
