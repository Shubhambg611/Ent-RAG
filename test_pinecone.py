import os
from dotenv import load_dotenv
from openai import OpenAI
from pinecone import Pinecone

load_dotenv()
pc = Pinecone(api_key=os.environ["PINECONE_API_KEY"])
name = os.environ["PINECONE_INDEX"]
desc = pc.describe_index(name)
print(f"index: {name}  dimension: {desc.dimension}  metric: {desc.metric}  spec: {desc.spec}")
index = pc.Index(name)

ai = OpenAI(base_url=os.environ["AZURE_OPENAI_ENDPOINT"], api_key=os.environ["AZURE_OPENAI_API_KEY"])
vec = ai.embeddings.create(model=os.environ["AZURE_OPENAI_EMBED_DEPLOYMENT"],
                           input=["Employees get 20 days of paid leave per year."]).data[0].embedding

index.upsert(vectors=[{"id": "test-1", "values": vec, "metadata": {"text": "leave policy"}}], namespace="test")
import time; time.sleep(5)  # serverless indexes are eventually consistent
res = index.query(vector=vec, top_k=1, namespace="test", include_metadata=True)
print("query match:", [(m.id, round(m.score, 3), m.metadata) for m in res.matches])
index.delete(ids=["test-1"], namespace="test")
print("deleted test vector - pinecone OK")
