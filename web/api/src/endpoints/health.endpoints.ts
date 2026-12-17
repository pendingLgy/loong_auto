import {defineEndpoint} from "../core";

export const HEALTH_ENDPOINTS = {
  securityToken: defineEndpoint<void, void>(
    "GET",
    "/api/health/security_token",
  ),
} as const;
