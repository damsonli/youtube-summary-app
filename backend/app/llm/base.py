from abc import ABC, abstractmethod

from ..config import DEFAULT_INSTRUCTIONS, DEFAULT_SYSTEM_PROMPT, Settings


class LLMError(Exception):
    """Any failure to produce a summary. The message is safe to show to the user."""


class NotConfigured(LLMError):
    pass


def build_prompt(video: dict, instructions: str = DEFAULT_INSTRUCTIONS) -> str:
    """Video metadata + transcript, then `instructions` with {source} filled in."""
    transcript = (video.get("transcript") or "").strip()
    parts = [
        f"Title: {video.get('title', 'Unknown')}",
        f"Channel: {video.get('channel') or 'Unknown'}",
        f"Duration: {video.get('duration') or 'Unknown'}",
        f"Description:\n{video.get('description') or '(none)'}",
    ]
    if transcript:
        parts.append(f"Transcript:\n<transcript>\n{transcript}\n</transcript>")
    source = "the transcript (primary source) and metadata" if transcript else "the title and description only"
    # str.replace, not format(): user-written instructions may contain other braces
    return "\n\n".join(parts) + "\n\n" + instructions.replace("{source}", source)


class LLMProvider(ABC):
    name: str
    model: str
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    instructions: str = DEFAULT_INSTRUCTIONS

    def __init__(self, s: Settings):
        self.system_prompt, self.instructions = s.summary_system_prompt, s.summary_instructions

    @property
    @abstractmethod
    def configured(self) -> bool: ...

    @abstractmethod
    async def complete(self, system: str, prompt: str) -> str: ...

    @abstractmethod
    async def check(self) -> str | None:
        """Raise LLMError if unreachable or misconfigured; may return an informational note."""

    async def summarize(self, video: dict) -> str:
        if not self.configured:
            raise NotConfigured(f"{self.name} is not configured")
        text = (await self.complete(self.system_prompt, build_prompt(video, self.instructions))).strip()
        if not text:
            raise LLMError(f"{self.name} returned an empty response")
        return text
