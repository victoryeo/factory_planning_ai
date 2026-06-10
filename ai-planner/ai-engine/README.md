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
- `GET /toolchat`
  curl "http://localhost:8000/toolchat?tool_name=add_numbers&a=5&b=3"
  curl "http://localhost:8000/toolchat?query=rich&tool_name=mock_call_odoo_api"
  curl "http://localhost:8000/toolchat?query=mrp.production&tool_name=call_odoo_api"
  curl "http://localhost:8000/toolchat?query=mrp.workorder&tool_name=call_odoo_api"
- `POST /planning`
  curl -X POST "http://localhost:8000/planning" \
   -H "Authorization: Bearer YOUR_ACCESS_TOKEN_HERE" \
   -H "Content-Type: application/json" \
   -d '{
  "assistant_type": "manager",
  "message": "user message",
  "user_id": "test_user"
  }'

## Migration

python scripts/run-migrations.py
