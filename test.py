import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
client = OpenAI(base_url=os.environ["AZURE_OPENAI_ENDPOINT"],
                api_key=os.environ["AZURE_OPENAI_API_KEY"])

emb = client.embeddings.create(model=os.environ["AZURE_OPENAI_EMBED_DEPLOYMENT"], input=["hello"])
print("embedding dim:", len(emb.data[0].embedding))   # expect 1536

chat = client.chat.completions.create(model=os.environ["AZURE_OPENAI_CHAT_DEPLOYMENT"],
                                      messages=[{"role": "user", "content": "Say hi"}])
print(chat.choices[0].message.content)