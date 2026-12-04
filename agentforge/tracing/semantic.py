"""OpenTelemetry GenAI Semantic Conventions & agentforge trace attribute keys."""

# OpenTelemetry GenAI Semantic Conventions (v1.27.0+)
GEN_AI_SYSTEM = "gen_ai.system"
GEN_AI_REQUEST_MODEL = "gen_ai.request.model"
GEN_AI_REQUEST_TEMPERATURE = "gen_ai.request.temperature"
GEN_AI_REQUEST_MAX_TOKENS = "gen_ai.request.max_tokens"
GEN_AI_REQUEST_TOP_P = "gen_ai.request.top_p"

GEN_AI_RESPONSE_MODEL = "gen_ai.response.model"
GEN_AI_RESPONSE_FINISH_REASONS = "gen_ai.response.finish_reasons"
GEN_AI_RESPONSE_ID = "gen_ai.response.id"

# Content (only recorded when content capture is enabled; see agentforge.tracing.content)
GEN_AI_PROMPT = "gen_ai.prompt"  # list of {role, content, tool_calls, ...} sent to the model
GEN_AI_COMPLETION = "gen_ai.completion"  # the assistant message the model returned

GEN_AI_USAGE_PROMPT_TOKENS = "gen_ai.usage.prompt_tokens"
GEN_AI_USAGE_COMPLETION_TOKENS = "gen_ai.usage.completion_tokens"
GEN_AI_USAGE_TOTAL_TOKENS = "gen_ai.usage.total_tokens"
GEN_AI_USAGE_COST_USD = "gen_ai.usage.cost_usd"

# agentforge Framework Specific Conventions
agentforge_SESSION_ID = "agentforge.session_id"
agentforge_USER_ID = "agentforge.user_id"
agentforge_AGENT_NAME = "agentforge.agent.name"
agentforge_AGENT_INSTRUCTION = "agentforge.agent.instruction"
agentforge_TURN_STEP = "agentforge.turn.step"
agentforge_MAX_STEPS = "agentforge.max_steps"

agentforge_TOOL_NAME = "agentforge.tool.name"
agentforge_TOOL_CALL_ID = "agentforge.tool.call_id"
agentforge_TOOL_ARGUMENTS = "agentforge.tool.arguments"
agentforge_TOOL_RESULT = "agentforge.tool.result"
agentforge_TOOL_ERROR = "agentforge.tool.error"
agentforge_TOOL_RETRIES = "agentforge.tool.retries"

agentforge_WORKFLOW_TYPE = "agentforge.workflow.type"
agentforge_WORKFLOW_STEP = "agentforge.workflow.step"
agentforge_WORKFLOW_AGENT = "agentforge.workflow.agent"

agentforge_HITL_CHECKPOINT = "agentforge.hitl.checkpoint"
agentforge_HITL_DECISION = "agentforge.hitl.decision"
agentforge_HITL_DECIDED_BY = "agentforge.hitl.decided_by"

# Evaluation runs
agentforge_EVAL_CASE_ID = "agentforge.eval.case_id"
agentforge_EVAL_TRIAL = "agentforge.eval.trial"
