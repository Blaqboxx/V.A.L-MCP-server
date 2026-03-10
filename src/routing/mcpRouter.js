import { checkPolicy } from "../security/sentinelBridge.js";

export async function routeMCPRequest(req) {
  const policy = await checkPolicy(req);

  if (!policy.allowed) {
    return {
      id: req.id,
      success: false,
      error: policy.reason
    };
  }

  return {
    id: req.id,
    success: true,
    type: req.type,
    result: {
      snippet: "VAL handled request successfully"
    }
  };
}
