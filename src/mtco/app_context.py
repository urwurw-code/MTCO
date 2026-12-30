"""Composition root: open the database and construct all services once."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mtco.core.config import AppConfig, load_config
from mtco.core.i18n import set_language
from mtco.core.logging_config import get_logger, setup_logging
from mtco.core.settings import SettingsService
from mtco.cpu_database import CpuDatabase
from mtco.database import Database
from mtco.database.repositories import (
    JsonCollectionRepository,
    ProfileRepository,
    SettingsStore,
    TestRunRepository,
)
from mtco.dram_database import DramICDatabase
from mtco.hardware_detection import HardwareDetectionService
from mtco.live_memory_reader import LiveMemoryReaderService
from mtco.maintenance import apply_pending_restore
from mtco.memory_optimizer import MemoryOptimizer
from mtco.memory_kits import MemoryKitDatabase
from mtco.motherboard_database import MotherboardDatabase
from mtco.profile_manager import ProfileService
from mtco.qvl import QvlDatabase
from mtco.spd_reader import SpdReaderService
from mtco.spd_reader.library import SpdLibrary
from mtco.stability_testing import StabilityService
from mtco.stability_testing.evidence import StabilityEvidenceCollector
from mtco.timing_calculator import TimingCalculator

log = get_logger(__name__)


@dataclass
class AppContext:
    config: AppConfig
    db: Database
    settings: SettingsService
    profile_repo: ProfileRepository
    test_repo: TestRunRepository
    ic_db: DramICDatabase
    board_db: MotherboardDatabase
    kit_db: MemoryKitDatabase
    qvl_db: QvlDatabase
    cpu_db: CpuDatabase
    hardware: HardwareDetectionService
    spd_reader: SpdReaderService
    spd_library: SpdLibrary
    live_reader: LiveMemoryReaderService
    calculator: TimingCalculator
    optimizer: MemoryOptimizer
    stability: StabilityService
    profiles: ProfileService

    @property
    def paths(self):
        return self.config.paths

    @property
    def language(self) -> str:
        return self.settings.language()

    @classmethod
    def create(cls, config: AppConfig | None = None, *, db_path: Path | str | None = None) -> "AppContext":
        config = config or load_config()
        config.paths.ensure()
        setup_logging(config.paths.logs)
        if config.data_dir_warnings:
            log.warning(
                "Data directory fallback in use: %s; unusable locations: %s",
                config.paths.root,
                "; ".join(config.data_dir_warnings),
            )
        if db_path is None:
            try:
                restored = apply_pending_restore(config.paths.db_path, config.paths.root)
                if restored is not None:
                    log.info("Database restored from pending backup: %s", restored)
            except Exception as exc:
                log.warning("Pending database restore was not applied: %s", exc)
        db = Database(Path(db_path) if db_path is not None else config.paths.db_path)
        settings_store = SettingsStore(db)
        settings = SettingsService(settings_store)
        set_language(settings.language())

        ic_repo = JsonCollectionRepository(db, "user_dram_ics")
        board_repo = JsonCollectionRepository(db, "user_motherboards")
        kit_repo = JsonCollectionRepository(db, "user_memory_kits")
        qvl_repo = JsonCollectionRepository(db, "user_qvl")
        ic_db = DramICDatabase(ic_repo)
        board_db = MotherboardDatabase(board_repo)
        kit_db = MemoryKitDatabase(kit_repo)
        qvl_db = QvlDatabase(qvl_repo)
        cpu_db = CpuDatabase()
        profile_repo = ProfileRepository(db)
        test_repo = TestRunRepository(db)

        hardware = HardwareDetectionService(board_db, settings_store)
        spd_reader = SpdReaderService(settings)
        spd_library = SpdLibrary(config.paths.spd_dir)
        live_reader = LiveMemoryReaderService(settings)
        calculator = TimingCalculator(ic_db)
        optimizer = MemoryOptimizer(calculator)
        stability = StabilityService(
            settings, profile_repo, test_repo, data_dir=config.paths.root,
        )
        profiles = ProfileService(profile_repo)
        log.info("AppContext ready; data dir=%s", config.paths.root)
        instance = cls(
            config=config,
            db=db,
            settings=settings,
            profile_repo=profile_repo,
            test_repo=test_repo,
            ic_db=ic_db,
            board_db=board_db,
            kit_db=kit_db,
            qvl_db=qvl_db,
            cpu_db=cpu_db,
            hardware=hardware,
            spd_reader=spd_reader,
            spd_library=spd_library,
            live_reader=live_reader,
            calculator=calculator,
            optimizer=optimizer,
            stability=stability,
            profiles=profiles,
        )
        instance.stability.evidence = StabilityEvidenceCollector(instance._spd_hub_max_temp)
        return instance

    def refresh_driver_settings(self) -> None:
        """Recreate hardware readers after PawnIO path settings change."""
        self.spd_reader = SpdReaderService(self.settings)
        self.live_reader = LiveMemoryReaderService(self.settings)
        self.stability.evidence = StabilityEvidenceCollector(self._spd_hub_max_temp)

    def _spd_hub_max_temp(self) -> float | None:
        """Sample the warmest SPD5 hub temperature for a running stability test."""
        result = self.spd_reader.read_all()
        temperatures = [float(module.temperature_c) for module in result.modules if module.temperature_c is not None]
        return max(temperatures) if temperatures else None

    def close(self) -> None:
        self.db.close()
