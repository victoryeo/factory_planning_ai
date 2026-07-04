import os
import json
from typing import Literal, List, Any

from fastapi import APIRouter, HTTPException, FastAPI, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt import ExpiredSignatureError, InvalidTokenError
from langgraph.graph import END, StateGraph
from pydantic import BaseModel
from langchain.schema import Document
from langchain_postgres.vectorstores import PGVector
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import MessagesState, START
from langchain_core.messages import AIMessage, HumanMessage, BaseMessage

def create_planning_router(
  qwen_client,
  qwen_model: str,
  dashscope_api_key: str,
  knowledge_store: PGVector | None,
  fastapi_app: FastAPI | None = None,
) -> APIRouter:
  router = APIRouter()
  bearer_scheme = HTTPBearer(auto_error=False)

  def _verify_jwt(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
  ) -> dict[str, Any]:
    """Verify Authorization: Bearer <jwt> and return decoded claims."""
    if credentials is None or not credentials.scheme or credentials.scheme.lower() != "bearer":
      raise HTTPException(status_code=401, detail="Missing bearer token")

    jwt_secret = os.getenv("JWT_SECRET", "")
    if not jwt_secret:
      raise HTTPException(status_code=500, detail="Missing JWT_SECRET")

    token_value = credentials.credentials
    try:
      return jwt.decode(token_value, jwt_secret, algorithms=["HS256"])
    except ExpiredSignatureError:
      raise HTTPException(status_code=401, detail="Token expired")
    except InvalidTokenError:
      raise HTTPException(status_code=401, detail="Invalid token")

  class PlanningRequest(BaseModel):
    assistant_type: Literal["manager", "worker"] | None = None
    message: str
    user_id: str | None = None
    thread_id: str | None = None

  class PlanningState(MessagesState):
    input: str
    route: Literal["planner", "task"]
    assistant_type: str | None
    response: str

  #_to_openai_chat_messages() extracts the last 12 messages for context
  def _to_openai_chat_messages(messages: list[BaseMessage], max_messages: int = 12) -> list[dict]:
    """Convert LangChain messages to OpenAI-compatible {role, content} dicts.

    Only includes human/ai messages (system is set per-agent).
    """
    filtered: list[BaseMessage] = [m for m in (messages or []) if m.type in ("human", "ai")]
    filtered = filtered[-max_messages:]
    out: list[dict] = []
    for m in filtered:
      if m.type == "human":
        out.append({"role": "user", "content": m.content})
      elif m.type == "ai":
        out.append({"role": "assistant", "content": m.content})
    return out

  def _latest_user_text(state: PlanningState) -> str:
    text = (state.get("input") or "").strip()
    if text:
      return text
    msgs = state.get("messages") or []
    if msgs and getattr(msgs[-1], "type", None) == "human":
      return (msgs[-1].content or "").strip()
    return ""

  def _ingest_input(state: PlanningState) -> dict:
    user_text = _latest_user_text(state)
    if not user_text:
      return {}
    return {"messages": [HumanMessage(content=user_text)], "input": user_text}

  def _planning_classifier(state: PlanningState) -> dict:
    text = _latest_user_text(state).lower()
    task_keywords = {
      "error", "fault", "alarm", "code", "troubleshoot", "troubleshooting",
      "maintenance", "repair", "fix", "issue", "problem", "diagnose",
      "safety", "compliance", "hygiene", "sanitation", "sop", "protocol",
      "checklist", "log", "inspection", "audit", "operator", "chat"
    }
    planner_keywords = {
      "plan", "schedule", "queue", "production", "batch", "batches",
      "throughput", "capacity", "sequence", "line", "line balance",
      "mixing", "mixer", "steamer", "drying", "dryer", "packaging",
      "inventory", "stock", "ingredient", "expiry", "expiration", "raw material",
      "bottleneck", "downtime", "idle", "energy", "optimize", "what-if",
      "simulate", "forecast", "predict", "suggest", "recommend",
      "bom", "bill of materials", "routing", "work center", "mrp", "erp",
      "production order", "manufacturing order", "mo", "mrp.production", "mrp.bom"
    }

    if any(keyword in text for keyword in task_keywords):
      return {"route": "task"}
    if any(keyword in text for keyword in planner_keywords):
      return {"route": "planner"}
    return {"route": "task"}

  def _format_documents(docs: List[Document]) -> str:
      """Format documents for prompt"""
      if not docs:
          return "No relevant documents found."
      
      formatted = []
      for i, doc in enumerate(docs, 1):
          formatted.append(f"Document {i}: {doc.page_content[:300]}...")
      
      return "\n\n".join(formatted)
    
  async def _planning_planner_agent(state: PlanningState) -> dict:
    user_text = _latest_user_text(state)
    print("Invoking planner agent with input:", user_text)
    relevant_docs = []
    tool_context = ""

    # check for keywords to decide if we need to call Odoo API tool call
    bom_keywords = {"bom", "bill of materials", "mrp", "production order", "boM"}
    manufacturing_keywords = {"manufacturing", "production", "batch", "manufacturing order", "mo"}
    status_keywords = {"status", "inventory", "stock", "ingredient", "raw material", "expiry", "expiration"}
    user_text_lower = user_text.lower()
    # Determine which endpoint to call
    if any(keyword in user_text_lower for keyword in bom_keywords):
        endpoint = "json/2/mrp.bom/search_read"
        query = "mrp.bom"
        request_body = {"query": query}
    elif any(keyword in user_text_lower for keyword in manufacturing_keywords):
        endpoint = "json/2/mrp.production/search_read"
        query = "mrp.production"
        request_body = {"query": query}
    elif any(keyword in user_text_lower for keyword in status_keywords):
        endpoint = "json/2/mrp.workorder/search_read"
        query = "mrp.workorder"
        request_body = {
            "query": query,
            "domain": ["company_id", "=", 3],  # Example domain filter, adjust as needed
            "fields": ["id", "display_name", "state", "workorder_ids", "product_id"],
            "limit": 20,
            "order": "id desc",
        }
    else:
        endpoint = None
        query = None
        request_body = None

    # Make tool call if needed
    if endpoint:
        print(f"Calling Odoo API for: {endpoint}")
        session = getattr(getattr(fastapi_app, "state", None), "mcp_session", None)
        if session is None:
            raise RuntimeError("MCP not ready (missing app.state.mcp_session)")
        
        result = await session.call_tool(
            "call_odoo_api",
            {"endpoint": endpoint, "data": request_body}
        )
        
        # Extract response
        reply_text = result.content[0].text if hasattr(result, 'content') and result.content else str(result)
        print("Received response from tool call") 
        print("Tool call result text:", reply_text)
        if query in "json/2/mrp.bom/search_read":
          tool_context = f"\n\nCurrent BOM List:\n{json.dumps(reply_text, indent=2)}\n"
        elif query in "json/2/mrp.production/search_read":
          tool_context = f"\n\nCurrent Production Orders:\n{json.dumps(reply_text, indent=2)}\n"
        elif query in "json/2/mrp.workorder/search_read":
          tool_context = f"\n\nCurrent Work Orders:\n{json.dumps(reply_text, indent=2)}\n"

    if knowledge_store is not None:
      relevant_docs = knowledge_store.similarity_search(user_text, k=3)
    formatted_docs = _format_documents(relevant_docs)
    prompt_content = (
      "You are an AI Planning Agent for a noodle factory. Provide a concise, "
      "actionable production plan that optimizes throughput and reduces waste. "
      "Include 3-6 steps covering batch setup, machine sequence, inventory checks, "
      "and any risks or bottlenecks. If key inputs are missing, ask 1-2 short clarifying questions.\n\n"
      "Retrieved Factory Content:\n"
      f"{formatted_docs}"
      f"{tool_context}"
      "Treat Raw material types same as ingredients, and quantities as critical information for planning. "
      "If you see them, incorporate them into the plan and highlight any potential issues (e.g., insufficient quantity, missing ingredient)."
    )
    history_messages = _to_openai_chat_messages(state.get("messages") or [])
    completion = qwen_client.chat.completions.create(
      model=qwen_model,
      messages=[
        {
          "role": "system",
          "content": prompt_content
        },
        *history_messages,
      ],
    )
    reply = completion.choices[0].message.content or ""
    return {"response": reply, "messages": [AIMessage(content=reply)]}

  def _planning_task_agent(state: PlanningState) -> dict:
    user_text = _latest_user_text(state)
    print("Invoking task agent with input:", user_text)

    assistant_type = (state.get("assistant_type") or "worker").strip().lower()
    system_prompt = (
      "You are an AI Floor Manager for a noodle factory. Provide concise, "
      "actionable guidance, prioritize safety and compliance, and output any "
      "tasks or next steps as a short bulleted list when appropriate."
      if assistant_type == "manager"
      else
      "You are an AI Worker Assistant for a noodle factory. Provide clear, "
      "step-by-step instructions, safety reminders, and confirm understanding. "
      "If a task is unsafe or requires approval, say so and suggest escalation."
    )
    history_messages = _to_openai_chat_messages(state.get("messages") or [])
    completion = qwen_client.chat.completions.create(
      model=qwen_model,
      messages=[
        {"role": "system", "content": system_prompt},
        *history_messages,
      ],
    )
    reply = completion.choices[0].message.content or ""
    return {"response": reply, "messages": [AIMessage(content=reply)]}

  def _planning_router(state: PlanningState) -> str:
    return "task_agent" if state.get("route") == "task" else "planner_agent"

  memory = MemorySaver()

  planning_graph = StateGraph(PlanningState)
  planning_graph.add_node("ingest", _ingest_input)
  planning_graph.add_node("classifier", _planning_classifier)
  planning_graph.add_node("planner_agent", _planning_planner_agent)
  planning_graph.add_node("task_agent", _planning_task_agent)
  planning_graph.add_edge(START, "ingest")
  planning_graph.add_edge("ingest", "classifier")
  planning_graph.add_conditional_edges("classifier", _planning_router, {
    "planner_agent": "planner_agent",
    "task_agent": "task_agent"
  })
  planning_graph.add_edge("planner_agent", END)
  planning_graph.add_edge("task_agent", END)
  try:
    planning_workflow = planning_graph.compile(checkpointer=memory)
  except TypeError:
    # Backwards-compat for older langgraph versions
    planning_workflow = planning_graph.compile(checkpoint=memory)

  @router.post("/planning")
  #async def planning(payload: PlanningRequest, _claims: dict = Depends(_verify_jwt)):
  async def planning(payload: PlanningRequest):  
    user_input = payload.message.strip() if payload.message else ""
    assistant_type = payload.assistant_type
    if not user_input:
      raise HTTPException(status_code=400, detail="input required")

    if not dashscope_api_key:
      raise HTTPException(status_code=500, detail="Missing DASHSCOPE_API_KEY")

    thread_id = (payload.thread_id or payload.user_id or "conversation-1").strip()
    config = {"configurable": {"thread_id": f"planning:{thread_id}:{assistant_type or 'auto'}"}}

    try:
      # assistant_type is manager or worker or None (auto)
      if hasattr(planning_workflow, "ainvoke"):
        result = await planning_workflow.ainvoke({"input": user_input, "assistant_type": assistant_type}, config=config)
      else:
        result = planning_workflow.invoke({"input": user_input, "assistant_type": assistant_type}, config=config)
      return {"assistant_response": result.get("response", "")}
    except Exception as exc:
      raise HTTPException(status_code=500, detail=str(exc))

  return router
