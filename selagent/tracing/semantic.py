"""OpenTelemetry GenAI Semantic Conventions & SelAgent trace attribute keys."""

# OpenTelemetry GenAI Semantic Conventions (v1.27.0+)
GEN_AI_SYSTEM = "gen_ai.system"
GEN_AI_REQUEST_MODEL = "gen_ai.request.model"
GEN_AI_REQUEST_TEMPERATURE = "gen_ai.request.temperature"
GEN_AI_REQUEST_MAX_TOKENS = "gen_ai.request.max_tokens"
GEN_AI_REQUEST_TOP_P = "gen_ai.request.top_p"

GEN_AI_RESPONSE_MODEL = "gen_ai.response.model"
GEN_AI_RESPONSE_FINISH_REASONS = "gen_ai.response.finish_reasons"
GEN_AI_RESPONSE_ID = "gen_ai.response.id"

GEN_AI_USAGE_PROMPT_TOKENS = "gen_ai.usage.prompt_tokens"
GEN_AI_USAGE_COMPLETION_TOKENS = "gen_ai.usage.completion_tokens"
GEN_AI_USAGE_TOTAL_TOKENS = "gen_ai.usage.total_tokens"
GEN_AI_USAGE_COST_USD = "gen_ai.usage.cost_usd"

# SelAgent Framework Specific Conventions
SELAGENT_SESSION_ID = "selagent.session_id"
SELAGENT_USER_ID = "selagent.user_id"
SELAGENT_AGENT_NAME = "selagent.agent.name"
SELAGENT_AGENT_INSTRUCTION = "selagent.agent.instruction"
SELAGENT_TURN_STEP = "selagent.turn.step"
SELAGENT_MAX_STEPS = "selagent.max_steps"

SELAGENT_TOOL_NAME = "selagent.tool.name"
SELAGENT_TOOL_CALL_ID = "selagent.tool.call_id"
SELAGENT_TOOL_ARGUMENTS = "selagent.tool.arguments"
SELAGENT_TOOL_RESULT = "selagent.tool.result"
SELAGENT_TOOL_ERROR = "selagent.tool.error"
SELAGENT_TOOL_RETRIES = "selagent.tool.retries"

SELAGENT_WORKFLOW_TYPE = "selagent.workflow.type"
SELAGENT_WORKFLOW_STEP = "selagent.workflow.step"
SELAGENT_WORKFLOW_AGENT = "selagent.workflow.agent"

SELAGENT_HITL_CHECKPOINT = "selagent.hitl.checkpoint"
SELAGENT_HITL_DECISION = "selagent.hitl.decision"
SELAGENT_HITL_DECIDED_BY = "selagent.hitl.decided_by"
