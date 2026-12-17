import {defineEndpoint} from "../core";
import type {
  SupplierConfigApiKeyRequest,
  SupplierConfigDeleteRequest,
  SupplierConfigOptionsRequest,
  SupplierConfigRenameRequest,
  SupplierConfigResponse,
  SupplierConfigSaveRequest,
  SupplierModelOptionDeleteRequest,
  SupplierModelOptionResponse,
  SupplierModelOptionSaveRequest,
  SupplierProviderModelsResponse,
} from "../types";

export const SUPPLIER_CONFIG_ENDPOINTS = {
  list: defineEndpoint<void, SupplierConfigResponse[]>(
    "GET",
    "/api/supplier-configs",
  ),
  listConfigured: defineEndpoint<void, SupplierConfigResponse[]>(
    "GET",
    "/api/supplier-configs/configured",
  ),
  listModels: defineEndpoint<void, SupplierProviderModelsResponse[]>(
    "GET",
    "/api/supplier-configs/models",
  ),
  save: defineEndpoint<{ body: SupplierConfigSaveRequest }, SupplierConfigResponse>(
    "PUT",
    "/api/supplier-configs",
  ),
  updateApiKey: defineEndpoint<{ body: SupplierConfigApiKeyRequest }, SupplierConfigResponse>(
    "PUT",
    "/api/supplier-configs/api-key",
  ),
  rename: defineEndpoint<{ body: SupplierConfigRenameRequest }, SupplierConfigResponse>(
    "PUT",
    "/api/supplier-configs/alias",
  ),
  remove: defineEndpoint<{ body: SupplierConfigDeleteRequest }, void>(
    "DELETE",
    "/api/supplier-configs",
  ),
  listOptions: defineEndpoint<SupplierConfigOptionsRequest, SupplierModelOptionResponse[]>(
    "GET",
    "/api/supplier-configs/options",
  ),
  saveOption: defineEndpoint<{ body: SupplierModelOptionSaveRequest }, SupplierModelOptionResponse>(
    "PUT",
    "/api/supplier-configs/options",
  ),
  removeOption: defineEndpoint<SupplierModelOptionDeleteRequest, void>(
    "DELETE",
    "/api/supplier-configs/options",
  ),
} as const;

