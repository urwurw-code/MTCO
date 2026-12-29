"""Discovery metadata for external memory stability tools.

MTCO does not ship these third-party tools.  It discovers user-installed
executables, launches them without hiding their UI, and records exit codes
and log evidence.  Where a tool uses an interactive UI or a bootable medium,
the limitation is explicit instead of pretending to automate the test.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ToolAdapter:
    id: str
    name: str
    kind: str  # "windows" | "bootable"
    executable_names: tuple[str, ...] = ()
    folder_names: tuple[str, ...] = ()
    can_launch: bool = True
    log_globs: tuple[str, ...] = ("*.log", "*.txt")
    description_ru: str = ""
    description_en: str = ""
    note_ru: str = ""
    note_en: str = ""
    website: str = ""
    auto_pass_supported: bool = False


ADAPTERS: tuple[ToolAdapter, ...] = (
    ToolAdapter(
        id="testmem5",
        name="TestMem5 (TM5)",
        kind="windows",
        executable_names=("TestMem5.exe", "TM5.exe", "TM5.exe"),
        folder_names=("TestMem5", "TM5", "testmem5"),
        log_globs=("*.log", "*.txt", "Log*.txt"),
        description_ru="Запускает TM5 в обычном окне. Конфигурацию теста и число циклов выберите в самом TM5.",
        description_en="Launches TM5 in its normal window. Choose the test config and cycle count inside TM5.",
        note_ru="Не используйте неизвестные конфигурации. Перед тестом сохраните данные; ошибки могут проявиться не сразу.",
        note_en="Do not use unknown configs. Back up data first; errors may take time to appear.",
        website="https://testmem5.com/",
        auto_pass_supported=False,
    ),
    ToolAdapter(
        id="karhu",
        name="Karhu RAM Test",
        kind="windows",
        executable_names=("Karhu RAM Test.exe", "KarhuRAMTest.exe", "karhu.exe"),
        folder_names=("Karhu RAM Test", "Karhu", "KarhuRAMTest"),
        log_globs=("*.log", "*.txt", "*.csv"),
        description_ru="Запускает Karhu RAM Test в интерактивном режиме. Платный инструмент; путь укажите вручную, если он не найден.",
        description_en="Launches the interactive Karhu RAM Test. Commercial tool; browse for the executable if it is not found.",
        note_ru="Автоматический PASS не выставляется: подтвердите отсутствие ошибок по отчёту Karhu вручную.",
        note_en="Automatic PASS is not assigned: confirm the error-free report inside Karhu manually.",
        website="https://karhusoftware.com/ramtest/",
    ),
    ToolAdapter(
        id="ycruncher",
        name="y-cruncher",
        kind="windows",
        executable_names=("y-cruncher.exe", "ycruncher.exe"),
        folder_names=("y-cruncher", "ycruncher"),
        log_globs=("*.log", "*.txt"),
        description_ru="Запускает y-cruncher. Чтобы сразу начать стресс-тест памяти, укажите аргументы командной строки вручную (зависит от версии y-cruncher).",
        description_en="Launches y-cruncher. To start a memory stress test immediately, enter command-line arguments manually (depends on the y-cruncher version).",
        note_ru="Без аргументов откроется меню y-cruncher; выберите Memory Controller / Stress test вручную. Автоматический PASS не выставляется.",
        note_en="Without arguments y-cruncher opens its menu; choose Memory Controller / Stress test manually. Automatic PASS is not assigned.",
        website="http://www.numberworld.org/y-cruncher/",
    ),
    ToolAdapter(
        id="hcimemtest",
        name="HCI MemTest",
        kind="windows",
        executable_names=("HCI MemTest.exe", "MemTest.exe", "memtest.exe"),
        folder_names=("HCI MemTest", "HCI MemTest Pro", "MemTest"),
        log_globs=("*.log", "*.txt"),
        description_ru="Запускает один экземпляр HCI MemTest. Для полного покрытия памяти обычно нужно несколько экземпляров (по числу потоков/свободной памяти) с разными диапазонами.",
        description_en="Launches a single HCI MemTest instance. Full coverage usually requires several instances with different memory ranges.",
        note_ru="MTCO не распределяет диапазоны памяти между экземплярами; это делается вручную или аргументами конкретной версии. PASS подтверждается вручную.",
        note_en="MTCO does not partition memory ranges between instances; do that manually or with version-specific arguments. PASS is confirmed manually.",
        website="https://hcidesign.com/memtest/",
    ),
    ToolAdapter(
        id="occt",
        name="OCCT (Memory test)",
        kind="windows",
        executable_names=("OCCT.exe", "occt.exe"),
        folder_names=("OCCT", "OCCT Personal", "OCCT 14"),
        log_globs=("*.log", "*.txt", "*.csv"),
        description_ru="Запускает OCCT; тест «Memory» и его параметры выбираются в интерфейсе OCCT. Аргументы командной строки не подставляются без документации конкретной версии.",
        description_en="Launches OCCT; choose the Memory test and its settings in the OCCT UI. No command-line arguments are assumed without version-specific documentation.",
        note_ru="Не путайте тест памяти с тестами CPU/GPU. Автоматический PASS не выставляется.",
        note_en="Do not confuse the memory test with CPU/GPU tests. Automatic PASS is not assigned.",
        website="https://www.ocbase.com/",
    ),
    ToolAdapter(
        id="memtest86",
        name="MemTest86 (загрузочный)",
        kind="bootable",
        executable_names=(),
        folder_names=(),
        can_launch=False,
        log_globs=(),
        description_ru="MemTest86 запускается с загрузочного USB вне Windows. MTCO не запускает его и не меняет загрузочные устройства; импортируйте отчёт/лог и зафиксируйте результат вручную.",
        description_en="MemTest86 runs from bootable USB outside Windows. MTCO does not launch it or change boot devices; import its report/log and record the result manually.",
        note_ru="После загрузочного теста сохраните отчёт (HTML/текст) и используйте «Зафиксировать результат».",
        note_en="Save the HTML/text report after the boot test and use “Record result”.",
        website="https://www.memtest86.com/",
    ),
)

ADAPTER_BY_ID = {adapter.id: adapter for adapter in ADAPTERS}


def _expand_env(path: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(path)))


def common_search_roots(adapter: ToolAdapter) -> list[Path]:
    roots: list[Path] = []
    if os.name == "nt":
        for env_name in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            base = os.environ.get(env_name)
            if base:
                for folder in adapter.folder_names:
                    roots.append(Path(base) / folder)
        local = os.environ.get("LOCALAPPDATA")
        if local:
            for folder in adapter.folder_names:
                roots.append(Path(local) / "Programs" / folder)
        home = Path.home()
        for base in (home / "Downloads", home / "Desktop", home / "Documents"):
            for folder in adapter.folder_names:
                roots.append(base / folder)
            roots.append(base)
    else:
        for base in (Path.home() / "Downloads", Path.home() / ".local" / "bin", Path("/opt")):
            roots.append(base)
    # De-duplicate.
    result: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root).lower()
        if key not in seen:
            seen.add(key)
            result.append(root)
    return result


def executable_matches(path: Path, adapter: ToolAdapter) -> bool:
    if not path.is_file():
        return False
    name = path.name.lower()
    return name in {n.lower() for n in adapter.executable_names}


def find_tool_executable(adapter: ToolAdapter, configured_path: str = "") -> Path | None:
    """Find an executable from a user path, PATH and a small set of common roots."""
    import shutil

    if not adapter.can_launch:
        return None
    if configured_path:
        candidate = _expand_env(configured_path)
        if candidate.is_file():
            return candidate
        if candidate.is_dir():
            for name in adapter.executable_names:
                direct = candidate / name
                if direct.is_file():
                    return direct
            for name in adapter.executable_names:
                try:
                    matches = list(candidate.glob(name))
                except OSError:
                    matches = []
                if matches:
                    return matches[0]
    for name in adapter.executable_names:
        found = shutil.which(name)
        if found:
            return Path(found)
    for root in common_search_roots(adapter):
        try:
            if not root.is_dir():
                continue
        except OSError:
            continue
        # Only direct children: avoid recursively scanning large Downloads trees.
        for name in adapter.executable_names:
            direct = root / name
            if direct.is_file():
                return direct
        try:
            for child in root.iterdir():
                if child.is_dir():
                    for name in adapter.executable_names:
                        candidate = child / name
                        if candidate.is_file():
                            return candidate
        except OSError:
            continue
    return None
