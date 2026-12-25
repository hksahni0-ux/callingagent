"""
Conversation engine — supports two LLM backends, switched via LLM_PROVIDER in .env:

  groq   → Groq API   (testing on Oracle free tier — free, no local model)
  ollama → local Ollama (production on Manchester server — no internet dependency)
"""

import logging
from typing import Optional

import config
import conversation_script as script

logger = logging.getLogger(__name__)


# ── LLM backend ───────────────────────────────────────────────────────────────

def _chat(messages: list[dict], max_tokens: int = 150) -> str:
    if config.LLM_PROVIDER == "groq":
        return _groq_chat(messages, max_tokens)
    return _ollama_chat(messages, max_tokens)


def _groq_chat(messages: list[dict], max_tokens: int) -> str:
    from groq import Groq  # type: ignore
    client = Groq(api_key=config.GROQ_API_KEY)
    resp = client.chat.completions.create(
        model=config.GROQ_MODEL,
        messages=messages,
        max_tokens=max_tokens,
        temperature=0.6,
    )
    return resp.choices[0].message.content.strip()


def _ollama_chat(messages: list[dict], max_tokens: int) -> str:
    import ollama  # type: ignore
    resp = ollama.chat(
        model=config.OLLAMA_MODEL,
        messages=messages,
        options={"temperature": 0.6, "num_predict": max_tokens},
    )
    return resp["message"]["content"].strip()


def check_llm_available() -> bool:
    if config.LLM_PROVIDER == "groq":
        if not config.GROQ_API_KEY:
            logger.error("GROQ_API_KEY not set in .env — get a free key at console.groq.com")
            return False
        try:
            _groq_chat([{"role": "user", "content": "ping"}], max_tokens=5)
            return True
        except Exception as e:
            logger.error("Groq API error: %s", e)
            return False
    else:
        try:
            import ollama  # type: ignore
            models = ollama.list()
            available = [m["name"] for m in models.get("models", [])]
            model_base = config.OLLAMA_MODEL.split(":")[0]
            if not any(model_base in m for m in available):
                logger.error("Run: ollama pull %s", config.OLLAMA_MODEL)
                return False
            return True
        except Exception as e:
            logger.error("Ollama not reachable: %s", e)
            return False


# ── Conversation session ──────────────────────────────────────────────────────

class ConversationSession:
    def __init__(self, contact: dict):
        self.contact = contact
        self.state = script.ConversationState.GREETING
        self.messages: list[dict] = []
        self.outcome: Optional[dict] = None
        self.interest_type: str = "None"
        self.transcript: list[str] = []
        self._system_prompt = script.build_system_prompt(contact)

    def get_opening(self) -> str:
        instruction = script.state_instruction(
            script.ConversationState.GREETING, self.contact
        )
        ai_text = self._llm_call(instruction)
        self.transcript.append(f"AI: {ai_text}")
        return ai_text

    def respond(self, prospect_text: str) -> Optional[str]:
        self.transcript.append(f"Prospect: {prospect_text}")

        intent = script.detect_intent(prospect_text)
        self.state = script.next_state(self.state, intent)

        if intent in ("exhibiting", "speaking", "both"):
            self.interest_type = intent.capitalize()

        instruction = script.state_instruction(self.state, self.contact)
        ai_text = self._llm_call(prospect_text, instruction)
        self.transcript.append(f"AI: {ai_text}")

        end = script.parse_call_end(ai_text)
        if end:
            self.outcome = end
            spoken = ai_text[: ai_text.index("CALL_END:")].strip()
            return spoken if spoken else None

        if self.state == script.ConversationState.DONE:
            self.outcome = {
                "status":   config.CALL_STATUSES["CALLED"],
                "interest": self.interest_type,
                "notes":    "Call completed",
            }
            return None

        return ai_text

    def get_transcript_summary(self) -> str:
        if not self.transcript:
            return ""
        full = "\n".join(self.transcript)
        prompt = (
            f"Summarise this sales call in one sentence (max 25 words). "
            f"Start with the decision or outcome first, then brief context. "
            f"Example format: 'Confirmed as panelist. Interested in Sales panel, VIP ticket link to be sent.'\n\n{full}"
        )
        try:
            return _chat([{"role": "user", "content": prompt}], max_tokens=60)
        except Exception as e:
            logger.warning("Summary failed: %s", e)
            return " | ".join(self.transcript[-2:])[:200]

    def _llm_call(self, user_text: str = "", state_instruction: str = "") -> str:
        if user_text:
            self.messages.append({"role": "user", "content": user_text})

        messages_with_hint = [
            {"role": "system", "content": self._system_prompt}
        ] + self.messages

        if state_instruction:
            messages_with_hint.append({
                "role": "system",
                "content": f"[Current task: {state_instruction}]",
            })

        try:
            ai_text = _chat(messages_with_hint)
        except Exception as e:
            logger.error("LLM call failed: %s", e)
            ai_text = "Thank you for your time. We'll be in touch. Goodbye!"
            self.outcome = {
                "status":   config.CALL_STATUSES["CALLED"],
                "interest": self.interest_type,
                "notes":    f"LLM error: {e}",
            }

        self.messages.append({"role": "assistant", "content": ai_text})
        return ai_text


# keep old name working in main.py
def check_ollama_available() -> bool:
    return check_llm_available()
