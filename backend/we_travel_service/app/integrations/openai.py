from typing import List, Optional
from ..config import settings


class OpenAIClient:
    @staticmethod
    def _get_client():
        from openai import OpenAI
        return OpenAI(api_key=settings.OPENAI_API_KEY)

    @staticmethod
    def chat(message: str, history: Optional[List[dict]] = None) -> str:
        client = OpenAIClient._get_client()
        messages = history or []
        messages.append({"role": "user", "content": message})
        response = client.chat.completions.create(
            model=settings.OPENAI_MODEL,
            messages=messages,
        )
        return response.choices[0].message.content

    @staticmethod
    def embed(text: str) -> List[float]:
        client = OpenAIClient._get_client()
        response = client.embeddings.create(
            model="text-embedding-3-small",
            input=text,
        )
        return response.data[0].embedding
