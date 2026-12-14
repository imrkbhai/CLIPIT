"""Recent-trend research for a topic: what real people engaged with in the last 30 days.

This uses CLIPIT's bundled last30days engine (clipper/trend_research.py, MIT), the same engine as Trend
Scout, so AgentBhai and CLIPIT rank trends the same way. Each source fails independently and the report
says which ones were unavailable."""
from __future__ import annotations

import sys
from dataclasses import dataclass, field

from .clipit import BUNDLED_CLIPIT

DEFAULT_SOURCES = ("youtube", "hackernews", "reddit")


@dataclass
class Item:
    source: str
    title: str
    url: str
    engagement: str
    score: float


@dataclass
class TrendReport:
    topic: str
    items: list[Item] = field(default_factory=list)
    unavailable: dict[str, str] = field(default_factory=dict)

    def markdown(self, limit: int = 8) -> str:
        lines = [f"# Trends for \"{self.topic}\" (last 30 days)", ""]
        for source in dict.fromkeys(i.source for i in self.items):
            items = sorted((i for i in self.items if i.source == source), key=lambda i: -i.score)[:limit]
            lines += [f"## {source}", *(f"- {i.title} ({i.engagement}) {i.url}" for i in items), ""]
        for source, reason in self.unavailable.items():
            lines.append(f"- {source}: unavailable ({reason})")
        return "\n".join(lines).strip() + "\n"


def _engine():
    if str(BUNDLED_CLIPIT) not in sys.path:
        sys.path.insert(0, str(BUNDLED_CLIPIT))
    from clipper import trend_research

    return trend_research


def research_trends(topic: str, sources: tuple[str, ...] = DEFAULT_SOURCES) -> TrendReport:
    report = TrendReport(topic)
    try:
        data = _engine().research(topic, list(sources))
    except Exception as error:  # missing engine, timeout or a failed run: report it instead of failing
        report.unavailable["last30days"] = str(error)[:200]
        return report
    for result in data.get("results", []):
        report.items.append(Item(result["source"], result["title"], result["url"],
                                 f"{result['engagement']:,} engagement", result["relevance"]))
    for name, state in data.get("sources", {}).items():
        if state != "ok":
            report.unavailable[name] = state
    return report
