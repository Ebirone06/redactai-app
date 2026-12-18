from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from config import BASE_DIR


Risk = Literal["L1", "L2", "L3", "L4"]
Action = Literal["review", "suggest", "ignore"]


class CustomRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^CUSTOM_[A-Z0-9_]{1,40}$")
    name: str = Field(min_length=1, max_length=80)
    category: str
    risk: Risk = "L2"
    method: Literal["keyword", "regex"] = "keyword"
    pattern: str = Field(min_length=1, max_length=240)


class EntityOverride(BaseModel):
    model_config = ConfigDict(extra="forbid")
    risk: Risk | None = None
    action: Action | None = None
    min_confidence: float | None = Field(None, ge=0, le=1)


class ScanOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str | None = None
    profiles: list[str] = Field(default_factory=list, max_length=18)
    categories: list[str] = Field(default_factory=list, max_length=19)
    include: list[str] = Field(default_factory=list, max_length=250)
    exclude: list[str] = Field(default_factory=list, max_length=250)
    risk_levels: list[Risk] = Field(default_factory=lambda: ["L1", "L2", "L3", "L4"], max_length=4)
    min_confidence: float = Field(0.55, ge=0, le=1)
    overrides: dict[str, EntityOverride] = Field(default_factory=dict, max_length=250)
    custom: list[CustomRule] = Field(default_factory=list, max_length=20)
    countries: list[Literal["IN", "US"]] = Field(default_factory=list, max_length=2)
    ocr: bool = False


class EntityRegistry:
    def __init__(self, path: Path = BASE_DIR / "config" / "sensitive_entities.yaml"):
        with path.open(encoding="utf-8") as source:
            data = yaml.safe_load(source)
        self.version = data["version"]
        self.categories = data["categories"]
        self.profiles = {
            key: {**profile, "categories": list(dict.fromkeys(profile["categories"]))}
            for key, profile in data["profiles"].items()
        }
        self.languages = data["supported_languages"]
        self.entities = {}
        for entity_id, settings in data["entities"].items():
            entity = {**data["defaults"], **settings, "id": entity_id}
            entity.setdefault(
                "profiles",
                [key for key, profile in self.profiles.items() if entity["category"] in profile["categories"]],
            )
            self.entities[entity_id] = entity

    def catalog(self):
        fields = ("id", "display_name", "description", "category", "risk_level", "profiles", "methods", "enabled", "languages")
        return {
            "version": self.version,
            "categories": self.categories,
            "profiles": self.profiles,
            "languages": self.languages,
            "entities": [
                {key: entity[key] for key in fields} for entity in self.entities.values()
            ],
        }

    def select(self, options):
        if options is None:
            return {key: item for key, item in self.entities.items() if item.get("legacy")}
        if options.version not in (None, self.version):
            raise ValueError("This profile uses an unsupported registry version")
        if set(options.profiles) - self.profiles.keys() or set(options.categories) - self.categories.keys():
            raise ValueError("Unknown industry profile or category")
        custom = {}
        for rule in options.custom:
            if rule.category not in self.categories or rule.id in custom:
                raise ValueError("Custom categories must use a known category and unique rule IDs")
            custom[rule.id] = {
                "id": rule.id, "display_name": rule.name, "category": rule.category,
                "risk_level": rule.risk, "profiles": [], "enabled": True,
                "review_required": True, "methods": ["custom"],
                "patterns": [rule.pattern] if rule.method == "regex" else [],
                "keywords": [rule.pattern] if rule.method == "keyword" else [],
                "min_confidence": 0.55, "redaction_action": "permanent_remove",
            }
        available = {**self.entities, **custom}
        requested = set(options.include) | set(options.exclude) | set(options.overrides)
        if requested - available.keys():
            raise ValueError("Unknown sensitive entity in profile settings")
        profiles, categories = set(options.profiles), set(options.categories)
        included, excluded = set(options.include), set(options.exclude)
        selected = {}
        for key, entity in available.items():
            in_group = profiles.intersection(entity["profiles"]) or entity["category"] in categories
            if key in excluded or not (key in included or key in custom or (in_group and entity["enabled"])):
                continue
            if options.countries and entity.get("country") not in (None, *options.countries):
                continue
            override = options.overrides.get(key, EntityOverride())
            if override.action == "ignore":
                continue
            selected[key] = {
                **entity,
                "active_profiles": sorted(profiles.intersection(entity["profiles"])),
                "risk_level": override.risk or entity["risk_level"],
                "fixed_risk": override.risk is not None,
                "action": override.action or "review",
                "min_confidence": max(options.min_confidence, entity["min_confidence"], override.min_confidence or 0),
            }
        return selected
