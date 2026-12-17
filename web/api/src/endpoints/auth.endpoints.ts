import {defineEndpoint} from "../core";
import type {
  LoginRequest,
  LoginResponse,
  RefreshTokenRequest,
  RegisterRequest,
  UserInfoResponse,
} from "../types";

export const AUTH_ENDPOINTS = {
  login: defineEndpoint<{ body: LoginRequest }, LoginResponse>(
    "POST",
    "/api/cloud/common/api/auth/login",
  ),
  register: defineEndpoint<{ body: RegisterRequest }, UserInfoResponse>(
    "POST",
    "/api/cloud/common/api/auth/register",
  ),
  refreshToken: defineEndpoint<{ body: RefreshTokenRequest }, string>(
    "POST",
    "/api/cloud/common/api/auth/refresh_token",
    {skipAuthRefresh: true},
  ),
  me: defineEndpoint<void, UserInfoResponse>(
    "GET",
    "/api/cloud/common/api/auth/me",
  ),
  logout: defineEndpoint<void, void>(
    "POST",
    "/api/cloud/common/api/auth/logout",
  ),
} as const;
