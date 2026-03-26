import os
from langchain_postgres.vectorstores import PGVector
from langchain_huggingface import HuggingFaceEmbeddings

def build_knowledge_store(knowledge_collection_name: str, db_connection_string: str):
  knowledge_store = None

  def _build_embeddings(device: str):
    return HuggingFaceEmbeddings(
      model_name="sentence-transformers/all-MiniLM-L6-v2",
      model_kwargs={"device": device},
      encode_kwargs={"device": device},
    )
    
  def setup_pgvector_store():
    """Setup vector store for this agent"""
    nonlocal knowledge_store
    print("Setup vector store for this agent")
    # Setup embeddings
    print("Setting up embeddings")
    embeddings_device = os.getenv("EMBEDDINGS_DEVICE", "cpu") or "cpu"
    embeddings = _build_embeddings(embeddings_device)
    if embeddings is None:
      print(f"⚠️ Embeddings unavailable; skipping vector store setup")
      return
    try:
      print(f"Setting up PGVector knowledge store with '{knowledge_collection_name}'")
      knowledge_store = PGVector(
        collection_name=knowledge_collection_name,
        connection=db_connection_string,
        embeddings=embeddings,
        distance_strategy="cosine",
        use_jsonb=True
      )
    except Exception as e:
      print(f"❌ Knowledge store setup failed for {knowledge_collection_name}: {e}")

  setup_pgvector_store()
  return knowledge_store
