"""
FOMOD installer parser and executor (fomod/ModuleConfig.xml).

Supports two modes:
1. Interactive controller wizard (sends clean JSON steps/groups/options to the
   Decky fullscreen UI rendered with Focusable/Button controls on Steam Deck).
2. Automated Nexus Collections mode (applies pre-selected choices from a
   Collection manifest without prompting the user).
"""

from __future__ import annotations

import shutil
import xml.parsers.expat
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


class _XmlNode:
    """Lightweight XML tree node built via `xml.parsers.expat` (bundled in Decky's PyInstaller runtime)."""

    __slots__ = ("tag", "attrib", "text", "children")

    def __init__(self, tag: str, attrib: dict[str, str]) -> None:
        self.tag = tag
        self.attrib = attrib
        self.text = ""
        self.children: list[_XmlNode] = []

    def __iter__(self):
        return iter(self.children)

    def iter(self):
        yield self
        for child in self.children:
            yield from child.iter()


def _parse_xml_file(xml_path: Path) -> _XmlNode:
    raw = xml_path.read_bytes()
    stack: list[_XmlNode] = []
    root: _XmlNode | None = None

    def start_element(name: str, attrs: dict[str, str]) -> None:
        nonlocal root
        node = _XmlNode(name, dict(attrs))
        if stack:
            stack[-1].children.append(node)
        else:
            root = node
        stack.append(node)

    def end_element(_name: str) -> None:
        if stack:
            stack.pop()

    def char_data(data: str) -> None:
        if stack:
            stack[-1].text += data

    parser = xml.parsers.expat.ParserCreate()
    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.CharacterDataHandler = char_data
    parser.Parse(raw, True)

    if root is None:
        raise ValueError(f"Empty or invalid XML document: {xml_path}")
    return root


@dataclass
class FomodPluginOption:
    name: str
    description: str
    image_path: str | None
    type_name: str  # Required, Recommended, Optional, NotUsable
    files: list[tuple[str, str, bool]] = field(default_factory=list)  # (src, dst, is_folder)


@dataclass
class FomodGroup:
    name: str
    group_type: str  # SelectExactlyOne, SelectAtMostOne, SelectAny, SelectAll, SelectAtLeastOne
    options: list[FomodPluginOption] = field(default_factory=list)


@dataclass
class FomodStep:
    name: str
    groups: list[FomodGroup] = field(default_factory=list)


@dataclass
class FomodConfig:
    module_name: str
    required_files: list[tuple[str, str, bool]]
    steps: list[FomodStep]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def find_fomod_config_xml(extracted_root: Path) -> Path | None:
    """Finds fomod/ModuleConfig.xml case-insensitively on Linux."""
    for candidate in extracted_root.rglob("*"):
        if candidate.is_file() and candidate.name.lower() == "moduleconfig.xml":
            if candidate.parent.name.lower() == "fomod":
                return candidate
    return None


def _parse_files_node(files_elem: _XmlNode | None) -> list[tuple[str, str, bool]]:
    if files_elem is None:
        return []
    items: list[tuple[str, str, bool]] = []
    for child in files_elem:
        tag = _strip_ns(child.tag).lower()
        if tag in ("file", "folder"):
            src = child.attrib.get("source", "").replace("\\", "/")
            dst = child.attrib.get("destination", src).replace("\\", "/")
            items.append((src, dst, tag == "folder"))
    return items


def parse_fomod(xml_path: Path) -> FomodConfig:
    root = _parse_xml_file(xml_path)

    module_name = "FOMOD Installer"
    required_files: list[tuple[str, str, bool]] = []
    steps: list[FomodStep] = []

    for child in root:
        tag = _strip_ns(child.tag)
        if tag == "moduleName" and child.text:
            module_name = child.text.strip()
        elif tag == "requiredInstallFiles":
            required_files.extend(_parse_files_node(child))
        elif tag == "installSteps":
            for step_el in child:
                if _strip_ns(step_el.tag) != "installStep":
                    continue
                step = FomodStep(name=step_el.attrib.get("name", "Options"))
                for fg_container in step_el:
                    if _strip_ns(fg_container.tag) != "optionalFileGroups":
                        continue
                    for group_el in fg_container:
                        if _strip_ns(group_el.tag) != "group":
                            continue
                        group = FomodGroup(
                            name=group_el.attrib.get("name", "Group"),
                            group_type=group_el.attrib.get("type", "SelectAny"),
                        )
                        for plugins_container in group_el:
                            if _strip_ns(plugins_container.tag) != "plugins":
                                continue
                            for plugin_el in plugins_container:
                                if _strip_ns(plugin_el.tag) != "plugin":
                                    continue
                                desc = ""
                                img = None
                                type_name = "Optional"
                                files: list[tuple[str, str, bool]] = []
                                for p_child in plugin_el:
                                    ptag = _strip_ns(p_child.tag)
                                    if ptag == "description" and p_child.text:
                                        desc = p_child.text.strip()
                                    elif ptag == "image":
                                        img = p_child.attrib.get("path", "").replace("\\", "/")
                                    elif ptag == "files":
                                        files = _parse_files_node(p_child)
                                    elif ptag == "typeDescriptor":
                                        for td_child in p_child.iter():
                                            if _strip_ns(td_child.tag) == "type":
                                                type_name = td_child.attrib.get("name", "Optional")
                                group.options.append(
                                    FomodPluginOption(
                                        name=plugin_el.attrib.get("name", "Option"),
                                        description=desc,
                                        image_path=img,
                                        type_name=type_name,
                                        files=files,
                                    )
                                )
                        step.groups.append(group)
                steps.append(step)

    return FomodConfig(
        module_name=module_name,
        required_files=required_files,
        steps=steps,
    )


def apply_fomod_choices(
    extracted_root: Path,
    config: FomodConfig,
    selected_options: dict[str, dict[str, list[str]]],
    output_staging_dir: Path,
) -> int:
    """
    Copies only the selected files (from controller wizard steps or automated
    Nexus Collection choices) into the mod's final staging directory.
    selected_options format: { step_name: { group_name: [option_name, ...] } }
    """
    install_plan: list[tuple[str, str, bool]] = list(config.required_files)

    for step in config.steps:
        step_sel = selected_options.get(step.name, {})
        for group in step.groups:
            chosen_names = set(step_sel.get(group.name, []))
            for opt in group.options:
                auto_include = (
                    opt.type_name == "Required"
                    or group.group_type == "SelectAll"
                    or (not step_sel and opt.type_name == "Recommended")
                )
                if opt.name in chosen_names or auto_include:
                    install_plan.extend(opt.files)

    copied = 0
    output_staging_dir.mkdir(parents=True, exist_ok=True)

    for src_rel, dst_rel, is_folder in install_plan:
        # Case-insensitive lookup inside the extracted package
        src_path = _find_case_insensitive(extracted_root, Path(src_rel))
        if src_path is None or not src_path.exists():
            continue
        dst_path = output_staging_dir / Path(dst_rel) if dst_rel else output_staging_dir
        if is_folder and src_path.is_dir():
            dst_path.mkdir(parents=True, exist_ok=True)
            for item in src_path.rglob("*"):
                if item.is_file():
                    rel_item = item.relative_to(src_path)
                    target = dst_path / rel_item
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, target)
                    copied += 1
        elif src_path.is_file():
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dst_path)
            copied += 1

    return copied


def _find_case_insensitive(root: Path, rel: Path) -> Path | None:
    current = root
    for part in rel.parts:
        if not current.is_dir():
            return None
        match = next(
            (child for child in current.iterdir() if child.name.lower() == part.lower()),
            None,
        )
        if match is None:
            return None
        current = match
    return current
