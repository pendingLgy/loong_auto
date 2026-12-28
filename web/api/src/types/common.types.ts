export type ToolApprovalStatus = "pending" | "approved" | "rejected";
export type ToolRunStatus = "pending" | "running" | "success" | "failed";

export enum ToolApprovalStatusEnum {
  PENDING = "pending",
  APPROVED = "approved",
  REJECTED = "rejected",
}

export enum ToolRunStatusEnum {
  PENDING = "pending",
  RUNNING = "running",
  SUCCESS = "success",
  FAILED = "failed",
}
