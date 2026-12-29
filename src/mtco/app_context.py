"""Composition root: open the database and construct all services once."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mtco.core.config import AppConfig, load_config
from mtco.core.i18n import set_language
from mtco.core.logging_config import get_logger, setup_logging
from mtco.core.settings import SettingsService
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
from mtco.memory_optimizer import MemoryOptimizer
from mtco.motherboard_database import MotherboardDatabase
from mtco.profile_manager import ProfileService
from mtco.spd_reader import SpdReaderService
from mtco.stability_testing import StabilityService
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
    hardware: HardwareDetectionService
    spd_reader: SpdReaderService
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
        db = Database(Path(db_path) if db_path is not None else config.paths.db_path)
        settings_store = SettingsStore(db)
        settings = SettingsService(settings_store)
        set_language(settings.language())

        ic_repo = JsonCollectionRepository(db, "user_dram_ics")
        board_repo = JsonCollectionRepository(db, "user_motherboards")
        ic_db = DramICDatabase(ic_repo)
        board_db = MotherboardDatabase(board_repo)
        profile_repo = ProfileRepository(db)
        test_repo = TestRunRepository(db)

        hardware = HardwareDetectionService(board_db, settings_store)
        spd_reader = SpdReaderService(settings)
        live_reader = LiveMemoryReaderService(settings)
        calculator = TimingCalculator(ic_db)
        optimizer = MemoryOptimizer(calculator)
        stability = StabilityService(settings, profile_repo, test_repo, data_dir=config.paths.root)
        profiles = ProfileService(profile_repo)
        log.info("AppContext ready; data dir=%s", config.paths.root)
        return cls(
            config=config,
            db=db,
            settings=settings,
            profile_repo=profile_repo,
            test_repo=test_repo,
            ic_db=ic_db,
            board_db=board_db,
            hardware=hardware,
            spd_reader=spd_reader,
            live_reader=live_reader,
            calculator=calculator,
            optimizer=optimizer,
            stability=stability,
            profiles=profiles,
        )

    def refresh_driver_settings(self) -> None:
        """Recreate hardware readers after PawnIO path settings change."""
        self.spd_reader = SpdReaderService(self.settings)
        self.live_reader = LiveMemoryReaderService(self.settings)

    def close(self) -> None:
        self.db.close()
