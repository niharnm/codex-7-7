from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Protocol, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .types import TeleopConfig


DEFAULT_BRIGHT_DATA_ENDPOINT = "https://api.brightdata.com/request"
DEFAULT_SERP_ZONE = "serp_api1"
DEFAULT_COUNTRY = "us"


class BrightDataError(RuntimeError):
    """Raised when Bright Data cannot provide usable search context."""


@dataclass(frozen=True)
class BrightDataSettings:
    api_key: str
    zone: str = DEFAULT_SERP_ZONE
    endpoint: str = DEFAULT_BRIGHT_DATA_ENDPOINT
    country: str = DEFAULT_COUNTRY
    timeout_sec: float = 15.0

    @classmethod
    def from_env(cls) -> Optional["BrightDataSettings"]:
        api_key = os.environ.get("BRIGHT_DATA_API_KEY")
        if not api_key:
            return None
        timeout_raw = os.environ.get("BRIGHT_DATA_TIMEOUT_SEC", "15")
        try:
            timeout_sec = float(timeout_raw)
        except ValueError as exc:
            raise BrightDataError("BRIGHT_DATA_TIMEOUT_SEC must be a number") from exc
        if timeout_sec <= 0:
            raise BrightDataError("BRIGHT_DATA_TIMEOUT_SEC must be positive")
        return cls(
            api_key=api_key,
            zone=os.environ.get("BRIGHT_DATA_SERP_ZONE", DEFAULT_SERP_ZONE),
            endpoint=os.environ.get("BRIGHT_DATA_ENDPOINT", DEFAULT_BRIGHT_DATA_ENDPOINT),
            country=os.environ.get("BRIGHT_DATA_COUNTRY", DEFAULT_COUNTRY).lower(),
            timeout_sec=timeout_sec,
        )


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    description: str


@dataclass(frozen=True)
class PlannedCommand:
    key: str
    pause_sec: float = 0.15


@dataclass(frozen=True)
class NaturalCommandPlan:
    user_request: str
    matched_motion: str
    rationale: str
    commands: tuple[PlannedCommand, ...]
    sources: tuple[SearchResult, ...]
    used_bright_data: bool

    @property
    def key_names(self) -> tuple[str, ...]:
        return tuple(command.key for command in self.commands)


class SearchClient(Protocol):
    def search(self, query: str) -> tuple[SearchResult, ...]:
        ...


class BrightDataSERPClient:
    def __init__(self, settings: BrightDataSettings) -> None:
        self.settings = settings

    def search(self, query: str) -> tuple[SearchResult, ...]:
        payload = {
            "zone": self.settings.zone,
            "url": self._google_search_url(query),
            "format": "json",
            "method": "GET",
            "country": self.settings.country,
        }
        request = Request(
            self.settings.endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.settings.timeout_sec) as response:
                raw = response.read().decode("utf-8")
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            message = body[:400].strip() or exc.reason
            raise BrightDataError(f"Bright Data SERP request failed with HTTP {exc.code}: {message}") from exc
        except URLError as exc:
            raise BrightDataError(f"Bright Data SERP request failed: {exc.reason}") from exc
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise BrightDataError("Bright Data returned non-JSON data for a JSON SERP request") from exc
        return _extract_search_results(data)

    def _google_search_url(self, query: str) -> str:
        params = urlencode({"q": query, "hl": "en", "gl": self.settings.country})
        return f"https://www.google.com/search?{params}"


@dataclass(frozen=True)
class MotionStep:
    joint: Optional[str] = None
    direction: int = 0
    key: Optional[str] = None
    repeat: int = 1
    pause_sec: float = 0.15


@dataclass(frozen=True)
class MotionPrimitive:
    name: str
    aliases: tuple[str, ...]
    keywords: tuple[str, ...]
    rationale: str
    steps: tuple[MotionStep, ...]


class NaturalMotionPlanner:
    def __init__(
        self,
        config: TeleopConfig,
        search_client: Optional[SearchClient] = None,
        allow_offline: bool = False,
    ) -> None:
        self.config = config
        self.search_client = search_client
        self.allow_offline = allow_offline

    @classmethod
    def from_env(cls, config: TeleopConfig, allow_offline: bool = False) -> "NaturalMotionPlanner":
        settings = BrightDataSettings.from_env()
        client = BrightDataSERPClient(settings) if settings is not None else None
        if client is None and not allow_offline:
            raise BrightDataError(
                "BRIGHT_DATA_API_KEY is required for --natural-command. "
                "Set BRIGHT_DATA_API_KEY and optionally BRIGHT_DATA_SERP_ZONE."
            )
        return cls(config=config, search_client=client, allow_offline=allow_offline)

    def plan(self, user_request: str) -> NaturalCommandPlan:
        cleaned_request = " ".join(user_request.strip().split())
        if not cleaned_request:
            raise ValueError("Natural command cannot be empty")
        sources: tuple[SearchResult, ...] = ()
        used_bright_data = False
        if self.search_client is not None:
            query = f"{cleaned_request} robot arm gesture simple servo movement"
            sources = self.search_client.search(query)
            used_bright_data = True
        elif not self.allow_offline:
            raise BrightDataError("Bright Data search client is not configured")

        primitive = self._select_motion(cleaned_request, sources)
        commands = self._compile_steps(primitive.steps)
        if not commands:
            raise ValueError(f"Motion {primitive.name!r} cannot be executed with the configured keybindings")
        return NaturalCommandPlan(
            user_request=cleaned_request,
            matched_motion=primitive.name,
            rationale=primitive.rationale,
            commands=commands,
            sources=sources,
            used_bright_data=used_bright_data,
        )

    def _select_motion(self, user_request: str, sources: Sequence[SearchResult]) -> MotionPrimitive:
        request_text = _normalize(user_request)
        source_text = _normalize(
            " ".join(f"{source.title} {source.description}" for source in sources)
        )
        combined_text = f"{request_text} {source_text}"
        scored = []
        for primitive in _motion_primitives():
            score = 0
            for alias in primitive.aliases:
                alias_text = _normalize(alias)
                if alias_text and alias_text in request_text:
                    score += 12
                if alias_text and alias_text in source_text:
                    score += 3
            for keyword in primitive.keywords:
                keyword_text = _normalize(keyword)
                score += min(combined_text.count(keyword_text), 4)
            scored.append((score, primitive))
        scored.sort(key=lambda item: item[0], reverse=True)
        best_score, best = scored[0]
        if best_score <= 0:
            supported = ", ".join(primitive.name for primitive in _motion_primitives())
            raise ValueError(
                f"Could not safely map {user_request!r} to a supported simple command. "
                f"Supported motions: {supported}."
            )
        return best

    def _compile_steps(self, steps: Sequence[MotionStep]) -> tuple[PlannedCommand, ...]:
        commands: list[PlannedCommand] = []
        for step in steps:
            key = step.key
            if key is None:
                if step.joint is None or step.direction not in (-1, 1):
                    raise ValueError("Motion step must define either a key or a joint direction")
                key = self._key_for_joint_direction(step.joint, step.direction)
            if key is None:
                continue
            self._validate_command_key(key)
            for _ in range(step.repeat):
                commands.append(PlannedCommand(key=key, pause_sec=step.pause_sec))
        return tuple(commands)

    def _key_for_joint_direction(self, joint: str, direction: int) -> Optional[str]:
        for key in self.config.keybindings:
            binding = self.config.keybindings[key]
            if binding.joint == joint and binding.direction == direction:
                return key
        return None

    def _validate_command_key(self, key: str) -> None:
        if key in {"esc", "ctrl_c"}:
            raise ValueError("Natural command plans may not include emergency-stop keys")
        if key == "space":
            return
        if key not in self.config.keybindings and key != "h":
            raise ValueError(f"Natural command generated unsupported key {key!r}")


def _motion_primitives() -> tuple[MotionPrimitive, ...]:
    return (
        MotionPrimitive(
            name="wave",
            aliases=("wave", "waving", "say hello", "hello", "greet", "hi"),
            keywords=("wave", "waving", "hello", "greeting", "gesture", "side to side", "back and forth"),
            rationale="Raises the arm slightly and alternates wrist roll for a small waving gesture.",
            steps=(
                MotionStep(joint="shoulder_lift", direction=1, repeat=2, pause_sec=0.18),
                MotionStep(joint="elbow_flex", direction=1, repeat=1, pause_sec=0.18),
                MotionStep(joint="wrist_roll", direction=1, repeat=2, pause_sec=0.18),
                MotionStep(joint="wrist_roll", direction=-1, repeat=2, pause_sec=0.18),
                MotionStep(joint="wrist_roll", direction=1, repeat=2, pause_sec=0.18),
                MotionStep(joint="wrist_roll", direction=-1, repeat=2, pause_sec=0.18),
                MotionStep(key="space", pause_sec=0.2),
            ),
        ),
        MotionPrimitive(
            name="nod",
            aliases=("nod", "yes", "nodding"),
            keywords=("nod", "nodding", "yes", "up and down", "wrist flex"),
            rationale="Alternates wrist flexion up and down to approximate a nod.",
            steps=(
                MotionStep(joint="wrist_flex", direction=1, repeat=2, pause_sec=0.18),
                MotionStep(joint="wrist_flex", direction=-1, repeat=2, pause_sec=0.18),
                MotionStep(joint="wrist_flex", direction=1, repeat=1, pause_sec=0.18),
                MotionStep(joint="wrist_flex", direction=-1, repeat=1, pause_sec=0.18),
                MotionStep(key="space", pause_sec=0.2),
            ),
        ),
        MotionPrimitive(
            name="shake",
            aliases=("shake", "no", "shake head", "wiggle"),
            keywords=("shake", "no", "left right", "side to side", "pan", "wiggle"),
            rationale="Alternates shoulder pan left and right for a small side-to-side shake.",
            steps=(
                MotionStep(joint="shoulder_pan", direction=-1, repeat=2, pause_sec=0.18),
                MotionStep(joint="shoulder_pan", direction=1, repeat=2, pause_sec=0.18),
                MotionStep(joint="shoulder_pan", direction=-1, repeat=1, pause_sec=0.18),
                MotionStep(joint="shoulder_pan", direction=1, repeat=1, pause_sec=0.18),
                MotionStep(key="space", pause_sec=0.2),
            ),
        ),
        MotionPrimitive(
            name="open_gripper",
            aliases=("open gripper", "open hand", "release", "let go"),
            keywords=("open", "release", "let go", "gripper", "hand"),
            rationale="Opens the gripper with repeated small gripper-open nudges.",
            steps=(
                MotionStep(joint="gripper", direction=1, repeat=5, pause_sec=0.12),
                MotionStep(key="space", pause_sec=0.2),
            ),
        ),
        MotionPrimitive(
            name="close_gripper",
            aliases=("close gripper", "close hand", "grab", "grip", "pick up"),
            keywords=("close", "grab", "grip", "pick", "pinch", "gripper", "hand"),
            rationale="Closes the gripper with repeated small gripper-close nudges.",
            steps=(
                MotionStep(joint="gripper", direction=-1, repeat=5, pause_sec=0.12),
                MotionStep(key="space", pause_sec=0.2),
            ),
        ),
        MotionPrimitive(
            name="raise_hand",
            aliases=("raise hand", "raise arm", "lift arm", "reach up"),
            keywords=("raise", "lift", "reach", "up", "arm", "hand"),
            rationale="Raises the shoulder, elbow, and wrist slightly using safe incremental nudges.",
            steps=(
                MotionStep(joint="shoulder_lift", direction=1, repeat=3, pause_sec=0.18),
                MotionStep(joint="elbow_flex", direction=1, repeat=2, pause_sec=0.18),
                MotionStep(joint="wrist_flex", direction=1, repeat=1, pause_sec=0.18),
                MotionStep(key="space", pause_sec=0.2),
            ),
        ),
        MotionPrimitive(
            name="point",
            aliases=("point", "point at", "indicate"),
            keywords=("point", "pointing", "indicate", "aim", "extend"),
            rationale="Extends elbow and wrist a small amount to approximate pointing.",
            steps=(
                MotionStep(joint="elbow_flex", direction=-1, repeat=2, pause_sec=0.18),
                MotionStep(joint="wrist_flex", direction=-1, repeat=2, pause_sec=0.18),
                MotionStep(key="space", pause_sec=0.2),
            ),
        ),
        MotionPrimitive(
            name="dance",
            aliases=("dance", "celebrate", "party"),
            keywords=("dance", "celebrate", "party", "move", "gesture"),
            rationale="Combines small shoulder and wrist motions into a short celebratory movement.",
            steps=(
                MotionStep(joint="shoulder_pan", direction=-1, repeat=1, pause_sec=0.16),
                MotionStep(joint="wrist_roll", direction=1, repeat=1, pause_sec=0.16),
                MotionStep(joint="shoulder_pan", direction=1, repeat=2, pause_sec=0.16),
                MotionStep(joint="wrist_roll", direction=-1, repeat=2, pause_sec=0.16),
                MotionStep(joint="shoulder_pan", direction=-1, repeat=1, pause_sec=0.16),
                MotionStep(joint="wrist_roll", direction=1, repeat=1, pause_sec=0.16),
                MotionStep(key="space", pause_sec=0.2),
            ),
        ),
    )


def _extract_search_results(data: Mapping[str, Any]) -> tuple[SearchResult, ...]:
    raw_results = data.get("organic", [])
    if not isinstance(raw_results, list):
        return ()
    results: list[SearchResult] = []
    for item in raw_results[:8]:
        if not isinstance(item, Mapping):
            continue
        title = _string_value(item.get("title") or item.get("source"))
        url = _string_value(item.get("link") or item.get("url") or item.get("display_link"))
        description = _string_value(item.get("description") or item.get("snippet") or item.get("text"))
        if title or description:
            results.append(SearchResult(title=title, url=url, description=description))
    return tuple(results)


def _string_value(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _normalize(text: str) -> str:
    lowered = text.lower()
    return " ".join("".join(char if char.isalnum() else " " for char in lowered).split())
