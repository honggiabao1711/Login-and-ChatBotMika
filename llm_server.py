# llm_server.py
from fastapi import FastAPI
from pydantic import BaseModel
from ollama import Client

app = FastAPI()
client = Client()  # dùng ollama local
@app.get("/")
def read_root():
    return {"message": "LLM server is running!"}

class Req(BaseModel):
    origin: str
    destination: str
    dates: str
    interests: str
    pace: str

@app.post("/generate")
def generate(req: Req):
    prompt = f"""
You are a helpful travel planner.
Plan a {req.pace} trip from {req.origin} to {req.destination} on {req.dates}.
User interests: {req.interests}.
Return JSON only, format:
{{
  "days": [
    {{"day": 1, "morning": "...", "afternoon": "...", "evening": "..."}},
    ...
  ]
}}
Keep descriptions short.
"""
    res = client.generate(model="llama3", prompt=prompt, stream=False)
    text = res["response"]
    return {"raw": text}
