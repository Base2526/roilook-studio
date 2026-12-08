"""Local character library with explicit consent metadata."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import uuid

from PIL import Image


def app_data_dir() -> Path:
    root = os.environ.get("LOCALAPPDATA")
    return Path(root) / "RoiLook Studio" if root else Path.home() / ".roilook-studio"


class CharacterLibrary:
    def __init__(self, root: Path | None = None):
        self.root = root or app_data_dir()
        self.portraits = self.root / "characters"
        self.manifest = self.root / "characters.json"
        self.portraits.mkdir(parents=True, exist_ok=True)

    def list(self) -> list[dict]:
        if not self.manifest.exists():
            return []
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        return list(data.get("characters", []))

    def _save(self, characters: list[dict]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temp = self.manifest.with_suffix(".json.tmp")
        temp.write_text(json.dumps({"version": 1, "characters": characters}, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.manifest)

    def seed_demo_once(self, demo_dir: Path) -> int:
        """Add five bundled synthetic portraits on first launch only.

        The marker prevents deleted examples from reappearing on later launches.
        Existing personal characters are never replaced or modified.
        """
        marker = self.root / "demo-seeded-v1.json"
        if marker.exists():
            return 0
        examples = [(f"ตัวอย่างสังเคราะห์ {index:02d}", demo_dir / f"portrait-{index + 1}.png") for index in range(1, 6)]
        existing = self.list()
        example_names = {name for name, _ in examples}
        added = 0
        if not any(item["name"] not in example_names for item in existing):
            names = {item["name"] for item in existing}
            for name, source in examples:
                if name not in names:
                    self.add(source, name, authorized=True)
                    added += 1
        temporary = marker.with_suffix(".tmp")
        temporary.write_text(json.dumps({"version": 1, "added": added}, ensure_ascii=False), encoding="utf-8")
        temporary.replace(marker)
        return added

    def add(self, source: Path, name: str, authorized: bool) -> dict:
        if not authorized:
            raise ValueError("ยืนยันสิทธิ์การใช้ภาพก่อนเพิ่มคาแรกเตอร์")
        source = source.resolve(strict=True)
        with Image.open(source) as image:
            image.verify()
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("ระบุชื่อคาแรกเตอร์")
        ident = uuid.uuid4().hex
        target = self.portraits / f"{ident}{source.suffix.lower()}"
        if source != target:
            shutil.copy2(source, target)
        item = {
            "id": ident,
            "name": clean_name,
            "group": "",
            "path": str(target),
            "authorized": True,
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        characters = self.list()
        characters.append(item)
        self._save(characters)
        return item

    def update(self, ident: str, *, name: str | None = None, group: str | None = None) -> dict:
        characters = self.list()
        item = next((entry for entry in characters if entry["id"] == ident), None)
        if item is None:
            raise KeyError(ident)
        changed = False
        if name is not None:
            clean_name = name.strip()
            if not clean_name:
                raise ValueError("ระบุชื่อคาแรกเตอร์")
            changed |= item["name"] != clean_name
            item["name"] = clean_name
        if group is not None:
            clean_group = group.strip()
            changed |= item.get("group", "") != clean_group
            item["group"] = clean_group
        if changed:
            item["version"] = int(item.get("version", 1)) + 1
            self._save(characters)
        return item

    def remove(self, ident: str) -> None:
        characters = self.list()
        match = next((item for item in characters if item["id"] == ident), None)
        if match is None:
            return
        self._save([item for item in characters if item["id"] != ident])
        target = Path(match["path"]).resolve()
        if target.parent == self.portraits.resolve():
            target.unlink(missing_ok=True)
