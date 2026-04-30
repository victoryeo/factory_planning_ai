# AI Engine Service (FastAPI)

## Setup

1. Copy `.env.example` to `.env` and set Supabase credentials (use anon key).
2. Set `DASHSCOPE_API_KEY`, `DASHSCOPE_BASE_URL` (use `https://dashscope-intl.aliyuncs.com`), and (optionally) `QWEN_MODEL` for the default chatbot.
3. Set `OPENAI_API_KEY` and (optionally) `OPENAI_MODEL` if you want the OpenAI endpoint.
4. (Optional) Set `ODOO_BASE_URL` and `ODOO_API_KEY` if you want the `call_odoo_api` tool to hit Odoo.
5. Install dependencies: `pip install -r requirements.txt`
6. Run: `uvicorn app.main:app --reload --port 8000`

## Endpoints

- `GET /health`
- `POST /askhr`
  curl -X POST "http://localhost:8000/askhr" \
  -H "Content-Type: application/json" \
  -d '{
  "message": "What is the leave entitlement?",
  "assistant_type": "employee",
  "user_id": "user123",
  "thread_id": "conv-001"
  }'
- `POST /hr/knowledge/reload` (multipart PDF upload; rebuilds vector DB from `data/HR_ChatBot.pdf`)
  curl -X POST "http://localhost:8000/hr/knowledge/reload" \
  -F "pdf=@./data/HR_ChatBot.pdf;type=application/pdf"
- `POST /hr/knowledge/add` (multipart PDF upload; appends to the same vector DB collection)
  curl -X POST "http://localhost:8000/hr/knowledge/add" \
  -F "pdf=@./data/Some_Other_Policy.pdf;type=application/pdf" \
  -F "category=policy" \
  -F "user_id=admin"

## Migration

python scripts/run-migrations.py
