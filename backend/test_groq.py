import os
from openai import OpenAI

client = OpenAI(api_key=os.environ["GROQ_API_KEY"], base_url="https://api.groq.com/openai/v1")
for m in sorted(client.models.list().data, key=lambda m: m.id):
    print(m.id)