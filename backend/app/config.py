"""Runtime configuration: environment first, then values saved from the Settings page."""

import os
from datetime import time
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Provider = Literal["ollama", "openai", "claude"]

# Fields the Settings page may change (stored in the database, overriding the environment).
EDITABLE = frozenset({
    "llm_service", "ollama_host", "ollama_model", "ollama_num_ctx",
    "openai_base_url", "openai_model", "openai_max_tokens",
    "anthropic_base_url", "claude_model", "claude_effort", "claude_max_tokens",
    "summary_system_prompt", "summary_instructions",
    "transcript_max_chars", "max_ai_summaries_per_channel",
    "smtp_server", "smtp_port", "smtp_security", "email_user", "from_email", "app_url",
    "timezone", "schedule_times", "cookies_source",
})
# Never editable from the UI and never returned by the API; only whether they are set.
SECRETS = ("openai_api_key", "anthropic_api_key", "email_password")

# Default summary prompt. Leaving SUMMARY_SYSTEM_PROMPT / SUMMARY_INSTRUCTIONS empty restores these.
DEFAULT_SYSTEM_PROMPT = (
    "You summarize YouTube videos for a busy reader. Write in clear, plain English "
    "using GitHub-flavored markdown. Be concrete: name the actual claims, numbers, tools "
    "and steps from the video rather than describing it in general terms. If only the "
    "title and description are available, say so briefly and keep the summary short. "
    "Never invent details that are not in the provided material."
)
# Sent after the video's title, channel, duration, description and transcript.
# {source} becomes "the transcript (primary source) and metadata" or "the title and description only".
DEFAULT_INSTRUCTIONS = (
    "Summarize this video from {source}. Use exactly these sections:\n\n"
    "## Summary\nTwo or three sentences on what the video covers and its main conclusion.\n\n"
    "## Key points\n3–7 bullets with the substantive points, in the order they appear.\n\n"
    "## Takeaways\n1–4 bullets: what a viewer should remember or do.\n\n"
    "## Worth watching if\nOne sentence on who would get the most out of it.\n\n"
    "Stay under 400 words."
)
PROMPT_MAX_CHARS = 20_000


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False,
                                      populate_by_name=True)

    # LLM
    llm_service: Provider = "ollama"
    ollama_host: str = "http://host.docker.internal:11434"
    ollama_model: str = "llama3.2"
    ollama_num_ctx: int = Field(default=16384, ge=2048, le=1_048_576)
    openai_api_key: str | None = None
    openai_base_url: str | None = None  # any OpenAI-compatible server, e.g. http://host:1234/v1
    openai_model: str = "gpt-4o-mini"
    openai_max_tokens: int = Field(default=4096, ge=256, le=200_000)  # max_completion_tokens per summary
    anthropic_api_key: str | None = Field(
        default=None, validation_alias=AliasChoices("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")
    )
    anthropic_base_url: str | None = None  # any Anthropic-compatible server or proxy
    claude_model: str = "claude-haiku-5-5"
    claude_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"
    claude_max_tokens: int = Field(default=8000, ge=256, le=200_000)  # max_tokens per summary, incl. thinking
    llm_timeout_seconds: float = 300
    summary_system_prompt: str = Field(default=DEFAULT_SYSTEM_PROMPT, max_length=PROMPT_MAX_CHARS)
    summary_instructions: str = Field(default=DEFAULT_INSTRUCTIONS, max_length=PROMPT_MAX_CHARS)

    # YouTube
    transcript_max_chars: int = Field(default=20000, ge=1000, le=200_000)
    channel_scan_limit: int = 30  # flat entries scanned per subscription check
    max_ai_summaries_per_channel: int = Field(default=3, ge=0, le=10)
    # Netscape cookies.txt for members-only / age-gated videos. Default: $DATA_DIR/cookies.txt
    cookies_file: Path | None = None
    # Where sign-in cookies come from: "upload" (the cookies.txt above) or "firefox" (read live from the
    # Firefox folder mounted at firefox_mount; falls back to cookies.txt when no profile is found there).
    cookies_source: Literal["upload", "firefox"] = "upload"
    firefox_mount: Path = Path("/firefox")  # path inside the container; FIREFOX_PROFILES picks the host folder

    # Downloader
    max_concurrent_downloads: int = Field(default=2, ge=1, le=8)

    # Email
    smtp_server: str = "smtp.gmail.com"
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    email_user: str | None = None
    email_password: str | None = None
    from_email: str | None = None
    app_url: str = "http://localhost:8090"

    # Schedule
    timezone: str = "UTC"
    schedule_times: str = Field(
        default="09:00", validation_alias=AliasChoices("SCHEDULE_TIMES", "SCHEDULE_TIME")
    )
    scheduler_enabled: bool = True

    # Storage / serving
    data_dir: Path = Path("data")
    static_dir: Path = Path("static")

    @field_validator("openai_base_url", "anthropic_base_url", "email_user", "from_email", "cookies_file",
                     mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @field_validator("summary_system_prompt", "summary_instructions", mode="before")
    @classmethod
    def _blank_prompt_is_default(cls, v, info):
        if isinstance(v, str) and not v.strip():
            return DEFAULT_SYSTEM_PROMPT if info.field_name == "summary_system_prompt" else DEFAULT_INSTRUCTIONS
        return v

    @field_validator("openai_base_url", "anthropic_base_url", "ollama_host", "app_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        if v is not None and not v.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return v.rstrip("/") if v else v

    @field_validator("timezone")
    @classmethod
    def _valid_tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise ValueError(f"Unknown timezone {v!r}") from e
        return v

    @field_validator("schedule_times", mode="before")
    @classmethod
    def _empty_times(cls, v):
        # SCHEDULE_TIMES wins, but an empty SCHEDULE_TIMES= line must not hide SCHEDULE_TIME
        return v or os.environ.get("SCHEDULE_TIME") or "09:00"

    @field_validator("schedule_times")
    @classmethod
    def _normalize_times(cls, v: str) -> str:
        return ",".join(f"{t:%H:%M}" for t in parse_times(v))

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def parsed_schedule_times(self) -> list[time]:
        return parse_times(self.schedule_times)

    @property
    def sender(self) -> str | None:
        return self.from_email or self.email_user

    @property
    def email_configured(self) -> bool:
        return bool(self.email_user and self.email_password and self.sender)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def cookie_path(self) -> Path:
        return self.cookies_file or self.data_dir / "cookies.txt"

    @property
    def firefox_snapshot_dir(self) -> Path:
        """Private copy of Firefox's cookie database; yt-dlp reads this, never the live file."""
        return self.data_dir / ".firefox-cookies"

    @property
    def downloads_dir(self) -> Path:
        """Downloads kept on the server. Temporary files live in its .tmp subfolder."""
        return self.data_dir / "downloads"


def parse_times(raw: str) -> list[time]:
    """Parse '9:00, 18:30' into sorted unique times. Raises ValueError on bad input."""
    out: set[time] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        hh, sep, mm = part.partition(":")
        if not sep or not hh.isdigit() or not mm.isdigit() or len(mm) != 2:
            raise ValueError(f"Invalid schedule time {part!r}; expected HH:MM")
        out.add(time(int(hh), int(mm)))  # time() validates ranges
    if not out:
        raise ValueError("No schedule times given")
    return sorted(out)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    _ = s.parsed_schedule_times  # fail fast on bad SCHEDULE_TIMES
    return s
