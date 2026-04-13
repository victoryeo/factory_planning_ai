from typing import Literal, TypedDict, List

from fastapi import APIRouter, HTTPException
from langgraph.graph import END, StateGraph
from pydantic import BaseModel
from langchain.schema import Document
from langchain_postgres.vectorstores import PGVector
from .task_handlers import TaskMessageRequest, _handle_task_message

def create_planning_router(
  qwen_client,
  qwen_model: str,
  dashscope_api_key: str,
  knowledge_store: PGVector | None,
) -> APIRouter:
  router = APIRouter()

  class PlanningRequest(BaseModel):
    assistant_type: Literal["manager", "worker"] | None = None
    message: str
    user_id: str | None = None

  class PlanningState(TypedDict):
    input: str
    route: Literal["planner", "assistant"]
    assistant_type: str
    response: str

  def _planning_classifier(state: PlanningState) -> dict:
    text = (state.get("input") or "").strip().lower()
    assistant_keywords = {
      "error", "fault", "alarm", "code", "troubleshoot", "troubleshooting",
      "maintenance", "repair", "fix", "issue", "problem", "diagnose",
      "safety", "compliance", "hygiene", "sanitation", "sop", "protocol",
      "checklist", "log", "inspection", "audit", "operator", "chat"
    }
    planner_keywords = {
      "plan", "schedule", "queue", "production", "batch", "batches",
      "throughput", "capacity", "sequence", "line", "line balance",
      "mixing", "mixer", "steamer", "drying", "dryer", "packaging",
      "inventory", "stock", "ingredient", "expiry", "expiration",
      "bottleneck", "downtime", "idle", "energy", "optimize", "what-if"
    }

    if any(keyword in text for keyword in assistant_keywords):
      return {"route": "assistant"}
    if any(keyword in text for keyword in planner_keywords):
      return {"route": "planner"}
    return {"route": "assistant"}

  def _format_documents(docs: List[Document]) -> str:
      """Format documents for prompt"""
      if not docs:
          return "No relevant documents found."
      
      formatted = []
      for i, doc in enumerate(docs, 1):
          formatted.append(f"Document {i}: {doc.page_content[:300]}...")
      
      return "\n\n".join(formatted)
    
  def _planning_planner_agent(state: PlanningState) -> dict:
    print("Invoking planner agent with input:", state["input"])
    relevant_docs = []
    if knowledge_store is not None:
      relevant_docs = knowledge_store.similarity_search(state["input"], k=3)
    formatted_docs = _format_documents(relevant_docs)
    prompt_content = (
      "You are an AI Planning Agent for a noodle factory. Provide a concise, "
      "actionable production plan that optimizes throughput and reduces waste. "
      "Include 3-6 steps covering batch setup, machine sequence, inventory checks, "
      "and any risks or bottlenecks. If key inputs are missing, ask 1-2 short clarifying questions.\n\n"
      "Retrieved Factory Content:\n"
      f"{formatted_docs}"
      "Treat Raw material types same as ingredients, and quantities as critical information for planning. If you see them, incorporate them into the plan and highlight any potential issues (e.g., insufficient quantity, missing ingredient)."
    )
    completion = qwen_client.chat.completions.create(
      model=qwen_model,
      messages=[
        {
          "role": "system",
          "content": prompt_content
        },
        {"role": "user", "content": state["input"]}
      ]
    )
    reply = completion.choices[0].message.content or ""
    return {"response": reply}

  def _planning_assistant_agent(state: PlanningState) -> dict:
    print("Invoking assistant agent with input:", state["input"])
    worker_keywords = {
      "operator", "worker", "line worker", "trainee", "shift",
      "line", "station", "how do i", "how to", "procedure"
    }
    assistant_type = (state.get("assistant_type") or "").strip().lower()
    payload = TaskMessageRequest(message=state.get("input") or "")
    result = _handle_task_message(
      assistant_type,
      payload,
      qwen_client=qwen_client,
      qwen_model=qwen_model,
      dashscope_api_key=dashscope_api_key,
    )
    return {"response": result.get("assistant_response", "")}

  def _planning_router(state: PlanningState) -> str:
    return "assistant_agent" if state.get("route") == "assistant" else "planner_agent"

  planning_graph = StateGraph(PlanningState)
  planning_graph.add_node("classifier", _planning_classifier)
  planning_graph.add_node("planner_agent", _planning_planner_agent)
  planning_graph.add_node("assistant_agent", _planning_assistant_agent)
  planning_graph.set_entry_point("classifier")
  planning_graph.add_conditional_edges("classifier", _planning_router, {
    "planner_agent": "planner_agent",
    "assistant_agent": "assistant_agent"
  })
  planning_graph.add_edge("planner_agent", END)
  planning_graph.add_edge("assistant_agent", END)
  planning_workflow = planning_graph.compile()

  @router.post("/planning")
  async def planning(payload: PlanningRequest):
    user_input = payload.message.strip() if payload.message else ""
    assistant_type = payload.assistant_type
    if not user_input:
      raise HTTPException(status_code=400, detail="input required")

    if not dashscope_api_key:
      raise HTTPException(status_code=500, detail="Missing DASHSCOPE_API_KEY")

    try:
      result = planning_workflow.invoke({"input": user_input, "assistant_type": assistant_type})
      return {"assistant_response": result.get("response", "")}
    except Exception as exc:
      raise HTTPException(status_code=500, detail=str(exc))

  return router
