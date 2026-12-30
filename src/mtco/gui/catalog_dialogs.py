"""Dialogs for the hardware catalog: memory kit and QVL records.

The forms are deliberately self-contained (``QFormLayout`` only) so the
catalog page does not depend on anything beyond the repositories and the
shared GUI helpers.  Bundled records are protected by the repositories; the
catalog page opens a user copy (new ID with a ``_user`` suffix) when a bundled
record is edited, and these dialogs reject any remaining ID collision.
"""

from __future__ import annotations

import re
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from mtco.gui.formatting import confidence_label
from mtco.gui.i18n import is_english, lt
from mtco.memory_kits import MemoryKit, MemoryKitDatabase, validate_kit
from mtco.qvl import QvlDatabase, QvlRecord, validate_qvl

IC_CONFIDENCE_LEVELS = ("high", "medium", "low", "unknown")
_TIMING_TOKEN = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)\s*[=:]\s*(\d+)$")


def _dialog_buttons(dialog: QDialog) -> QDialogButtonBox:
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(lt("Сохранить", "Save"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(lt("Отмена", "Cancel"))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons


def _scroll_form(widget: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    scroll.setWidget(widget)
    return scroll


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setObjectName("Muted")
    return label


def _int_spin(minimum: int, maximum: int, value: int, *, step: int = 1, suffix: str = "", special: str = "") -> QSpinBox:
    box = QSpinBox()
    box.setRange(minimum, maximum)
    box.setSingleStep(step)
    box.setValue(value)
    if suffix:
        box.setSuffix(suffix)
    if special:
        box.setSpecialValueText(special)
    return box


def _float_spin(
    minimum: float, maximum: float, value: float, *, decimals: int = 2, step: float = 0.01,
    suffix: str = "", special: str = "",
) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setDecimals(decimals)
    box.setRange(minimum, maximum)
    box.setSingleStep(step)
    box.setValue(value)
    if suffix:
        box.setSuffix(suffix)
    if special:
        box.setSpecialValueText(special)
    return box


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")


def _unique_id(base: str, existing: set[str]) -> str:
    candidate = base
    index = 2
    while candidate in existing:
        candidate = f"{base}-{index}"
        index += 1
    return candidate


class KitDialog(QDialog):
    """Create or edit a :class:`MemoryKit` record.

    ``populate`` fills the form from an existing kit (or with defaults when
    given ``None``); ``payload`` returns a ``MemoryKit.from_dict``-compatible
    dictionary.  Accepting validates through :func:`validate_kit` and keeps a
    newly built record in ``result_kit``.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        kit: MemoryKit | None = None,
        *,
        kit_db: MemoryKitDatabase | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(lt("Запись комплекта памяти", "Memory kit record"))
        self.setMinimumSize(660, 720)
        self.database = kit_db
        self.result_kit: MemoryKit | None = None
        self._editing: MemoryKit | None = None
        self._populating = False

        content = QWidget()
        form = QFormLayout(content)
        form.setContentsMargins(14, 12, 14, 12)
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText(lt(
            "пусто — ID будет создан из вендора и part number",
            "empty — ID will be generated from vendor and part number",
        ))
        self.vendor = QLineEdit()
        self.family = QLineEdit()
        self.part_number = QLineEdit()
        self.memory_type = QComboBox()
        self.memory_type.addItems(["DDR5", "DDR4", "DDR3"])
        self.kit_capacity = _float_spin(0.0, 4096.0, 32.0, decimals=1, step=1.0, suffix=" GB", special="—")
        self.module_count = _int_spin(1, 32, 2)
        self.module_capacity = _float_spin(0.0, 1024.0, 16.0, decimals=1, step=1.0, suffix=" GB", special="—")
        self.rated_mts = _int_spin(0, 20000, 6000, step=100, suffix=" MT/s")
        self.timings_edit = QLineEdit()
        self.timings_edit.setPlaceholderText("tCL=30, tRCD=38, tRP=38, tRAS=96")
        self.voltage = _float_spin(0.0, 3.5, 0.0, decimals=2, step=0.01, suffix=" V", special="—")
        self.profile = QLineEdit()
        self.profile.setPlaceholderText(lt("например: XMP 3.0 / EXPO / JEDEC", "e.g. XMP 3.0 / EXPO / JEDEC"))
        self.rank_per_module = _int_spin(0, 16, 0, special="—")
        self.ecc = QCheckBox()
        self.ic_vendor = QLineEdit()
        self.ic_vendor.setPlaceholderText(lt("например: SK Hynix / Samsung / Micron", "e.g. SK Hynix / Samsung / Micron"))
        self.ic_family = QLineEdit()
        self.ic_family.setPlaceholderText(lt("например: A-die / M-die / H-die", "e.g. A-die / M-die / H-die"))
        self.ic_confidence = QComboBox()
        for level in IC_CONFIDENCE_LEVELS:
            self.ic_confidence.addItem(confidence_label(level, "en" if is_english() else "ru"), level)
        self.notes_ru = QPlainTextEdit()
        self.notes_ru.setPlaceholderText(lt("Необязательно", "Optional"))
        self.notes_ru.setMinimumHeight(56)
        self.notes_en = QPlainTextEdit()
        self.notes_en.setPlaceholderText(lt("Необязательно", "Optional"))
        self.notes_en.setMinimumHeight(56)
        self.sources = QPlainTextEdit()
        self.sources.setPlaceholderText(lt(
            "https://… — по одному источнику в строке",
            "https://… — one source per line",
        ))
        self.sources.setMinimumHeight(64)

        rows = [
            ("ID записи", "Record ID", self.id_edit),
            ("Производитель *", "Vendor *", self.vendor),
            ("Семейство", "Family", self.family),
            ("Part Number *", "Part Number *", self.part_number),
            ("Тип памяти *", "Memory type *", self.memory_type),
            ("Объём комплекта, GB *", "Kit capacity, GB *", self.kit_capacity),
            ("Число модулей *", "Module count *", self.module_count),
            ("Объём модуля, GB *", "Module capacity, GB *", self.module_capacity),
            ("Рейтинговая частота, MT/s *", "Rated speed, MT/s *", self.rated_mts),
            ("Тайминги (key=value)", "Timings (key=value)", self.timings_edit),
            ("Напряжение, V", "Voltage, V", self.voltage),
            ("Профиль", "Profile", self.profile),
            ("Рангов на модуль", "Ranks per module", self.rank_per_module),
            ("ECC", "ECC", self.ecc),
            ("IC-гипотеза: вендор", "IC hypothesis: vendor", self.ic_vendor),
            ("IC-гипотеза: семейство", "IC hypothesis: family", self.ic_family),
            ("Уверенность в IC", "IC confidence", self.ic_confidence),
            ("Примечание (RU)", "Notes (RU)", self.notes_ru),
            ("Примечание (EN)", "Notes (EN)", self.notes_en),
            ("Источники * (по одному в строке)", "Sources * (one per line)", self.sources),
        ]
        for ru, en, widget in rows:
            form.addRow(lt(ru, en), widget)

        self.kit_capacity.valueChanged.connect(self._sync_module_capacity)
        self.module_count.valueChanged.connect(self._sync_module_capacity)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(_hint(lt(
            "Поля со звёздочкой (*) обязательны. Редактирование встроенного комплекта создаёт пользовательскую копию с новым ID; данные хранятся только локально.",
            "Fields marked with * are required. Editing a bundled kit creates a user copy with a new ID; data is stored locally only.",
        )))
        layout.addWidget(_scroll_form(content), 1)
        buttons = _dialog_buttons(self)
        buttons.accepted.disconnect()
        buttons.accepted.connect(self._try_accept)
        layout.addWidget(buttons)
        self.populate(kit)

    # ------------------------------------------------------------ form state
    def populate(self, kit: MemoryKit | None) -> None:
        """Fill the form from ``kit``; ``None`` restores safe defaults."""
        self._editing = kit
        self._populating = True
        try:
            if kit is None:
                self.id_edit.setText("")
                self.vendor.setText("")
                self.family.setText("")
                self.part_number.setText("")
                self.memory_type.setCurrentIndex(max(0, self.memory_type.findText("DDR5")))
                self.kit_capacity.setValue(32.0)
                self.module_count.setValue(2)
                self.module_capacity.setValue(16.0)
                self.rated_mts.setValue(6000)
                self.timings_edit.setText("")
                self.voltage.setValue(0.0)
                self.profile.setText("")
                self.rank_per_module.setValue(0)
                self.ecc.setChecked(False)
                self.ic_vendor.setText("")
                self.ic_family.setText("")
                self.ic_confidence.setCurrentIndex(max(0, self.ic_confidence.findData("unknown")))
                self.notes_ru.setPlainText("")
                self.notes_en.setPlainText("")
                self.sources.setPlainText("")
                return
            self.id_edit.setText(kit.id or "")
            self.vendor.setText(kit.vendor or "")
            self.family.setText(kit.family or "")
            self.part_number.setText(kit.part_number or "")
            self.memory_type.setCurrentIndex(self.memory_type.findText(str(kit.memory_type or "")))
            self.kit_capacity.setValue(float(kit.kit_capacity_gb or 0.0))
            self.module_count.setValue(max(1, int(kit.module_count or 1)))
            self.module_capacity.setValue(float(kit.module_capacity_gb or 0.0))
            self.rated_mts.setValue(int(kit.rated_mts or 0))
            self.timings_edit.setText(", ".join(f"{key}={value}" for key, value in (kit.timings or {}).items()))
            self.voltage.setValue(float(kit.voltage_v) if kit.voltage_v else 0.0)
            self.profile.setText(kit.profile or "")
            self.rank_per_module.setValue(int(kit.rank_per_module or 0))
            self.ecc.setChecked(bool(kit.ecc))
            self.ic_vendor.setText(kit.ic_vendor or "")
            self.ic_family.setText(kit.ic_family or "")
            confidence_index = self.ic_confidence.findData(str(kit.ic_confidence or "unknown").lower())
            if confidence_index < 0:
                confidence_index = max(0, self.ic_confidence.findData("unknown"))
            self.ic_confidence.setCurrentIndex(confidence_index)
            self.notes_ru.setPlainText(kit.notes_ru or "")
            self.notes_en.setPlainText(kit.notes_en or "")
            self.sources.setPlainText("\n".join(kit.sources or []))
        finally:
            self._populating = False

    def _sync_module_capacity(self, *_args: Any) -> None:
        if self._populating:
            return
        count = max(1, int(self.module_count.value()))
        self.module_capacity.blockSignals(True)
        try:
            self.module_capacity.setValue(round(float(self.kit_capacity.value()) / count, 1))
        finally:
            self.module_capacity.blockSignals(False)

    @staticmethod
    def parse_timings(text: str) -> dict[str, int]:
        """Parse ``tCL=30, tRCD=38`` into a timing dictionary.

        Raises :class:`ValueError` for a malformed token so a typo is never
        silently dropped.
        """
        timings: dict[str, int] = {}
        for raw in re.split(r"[,;\n]+", text or ""):
            token = raw.strip()
            if not token:
                continue
            match = _TIMING_TOKEN.match(token)
            if match is None:
                raise ValueError(lt(
                    "ожидается формат «имя=число», получено: ",
                    "expected “name=number”, got: ",
                ) + token)
            timings[match.group(1)] = int(match.group(2))
        return timings

    def payload(self) -> dict[str, Any]:
        """Return all fields as a ``MemoryKit.from_dict``-compatible dict."""
        return {
            "id": self.id_edit.text().strip(),
            "vendor": self.vendor.text().strip(),
            "family": self.family.text().strip(),
            "part_number": self.part_number.text().strip(),
            "memory_type": self.memory_type.currentText() if self.memory_type.currentIndex() >= 0 else "",
            "kit_capacity_gb": float(self.kit_capacity.value()),
            "module_capacity_gb": float(self.module_capacity.value()),
            "module_count": int(self.module_count.value()),
            "rated_mts": int(self.rated_mts.value()),
            "timings": self.parse_timings(self.timings_edit.text()),
            "voltage_v": float(self.voltage.value()) if self.voltage.value() > 0 else None,
            "profile": self.profile.text().strip(),
            "rank_per_module": int(self.rank_per_module.value()) or None,
            "ecc": self.ecc.isChecked(),
            "ic_vendor": self.ic_vendor.text().strip(),
            "ic_family": self.ic_family.text().strip(),
            "ic_confidence": self.ic_confidence.currentData() or "unknown",
            "notes_ru": self.notes_ru.toPlainText().strip(),
            "notes_en": self.notes_en.toPlainText().strip(),
            "sources": [line.strip() for line in self.sources.toPlainText().splitlines() if line.strip()],
            "user_defined": True,
        }

    # ------------------------------------------------------------- accepting
    def _try_accept(self) -> None:
        try:
            payload = self.payload()
        except ValueError as exc:
            QMessageBox.warning(
                self, self.windowTitle(),
                lt("Проверьте поле таймингов: ", "Check the timings field: ") + str(exc),
            )
            return

        generated_id = False
        if not payload["id"]:
            base = _slug(f"{payload['vendor']}-{payload['part_number']}") or "kit"
            existing_ids = {item.id for item in self.database.all()} if self.database is not None else set()
            payload["id"] = _unique_id(base, existing_ids)
            generated_id = True

        candidate = MemoryKit.from_dict(payload)
        candidate.user_defined = True
        errors = validate_kit(candidate)
        if errors:
            QMessageBox.warning(
                self, self.windowTitle(),
                lt("Проверьте обязательные поля:", "Check the required fields:")
                + "\n" + "\n".join("• " + error for error in errors),
            )
            return

        if self.database is not None:
            existing = self.database.get(candidate.id)
            if existing is not None and not existing.user_defined:
                QMessageBox.warning(
                    self, self.windowTitle(),
                    lt(
                        "Нельзя перезаписать встроенную запись. Измените ID (например, добавьте _user).",
                        "Bundled records cannot be overwritten. Change the ID (e.g. add _user).",
                    ),
                )
                return
            if existing is not None and (self._editing is None or existing.id != self._editing.id):
                QMessageBox.warning(
                    self, self.windowTitle(),
                    lt(
                        "Запись с таким ID уже существует. Укажите другой ID.",
                        "A record with this ID already exists. Choose another ID.",
                    ),
                )
                return

        if generated_id:
            self.id_edit.setText(candidate.id)
        self.result_kit = candidate
        self.accept()


class QvlDialog(QDialog):
    """Create or edit a :class:`QvlRecord` linked to a board and optionally a kit."""

    def __init__(
        self,
        parent: QWidget | None = None,
        record: QvlRecord | None = None,
        *,
        qvl_db: QvlDatabase | None = None,
        board_db: Any | None = None,
        kit_db: MemoryKitDatabase | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(lt("Запись QVL", "QVL record"))
        self.setMinimumSize(660, 640)
        self.database = qvl_db
        self.board_db = board_db
        self.kit_db = kit_db
        self.result_record: QvlRecord | None = None
        self._editing: QvlRecord | None = None
        self._populating = False

        content = QWidget()
        form = QFormLayout(content)
        form.setContentsMargins(14, 12, 14, 12)
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText(lt(
            "пусто — ID будет создан из платы и part number",
            "empty — ID will be generated from board and part number",
        ))
        self.board_combo = QComboBox()
        self.board_combo.setMinimumWidth(360)
        self.kit_combo = QComboBox()
        self.kit_combo.setMinimumWidth(360)
        self.vendor = QLineEdit()
        self.part_number = QLineEdit()
        self.configuration = QLineEdit()
        self.configuration.setPlaceholderText(lt("например: 2 x 16 GB", "e.g. 2 x 16 GB"))
        self.rated_mts = _int_spin(0, 20000, 0, step=100, suffix=" MT/s")
        self.source = QLineEdit()
        self.source.setPlaceholderText(lt("URL официального QVL (обязательно)", "Official QVL URL (required)"))
        self.notes_ru = QPlainTextEdit()
        self.notes_ru.setPlaceholderText(lt("Необязательно", "Optional"))
        self.notes_ru.setMinimumHeight(64)
        self.notes_en = QPlainTextEdit()
        self.notes_en.setPlaceholderText(lt("Необязательно", "Optional"))
        self.notes_en.setMinimumHeight(64)

        rows = [
            ("ID записи", "Record ID", self.id_edit),
            ("Материнская плата *", "Motherboard *", self.board_combo),
            ("Связанный комплект (необязательно)", "Linked kit (optional)", self.kit_combo),
            ("Вендор модуля *", "Module vendor *", self.vendor),
            ("Part Number *", "Part Number *", self.part_number),
            ("Конфигурация", "Configuration", self.configuration),
            ("Рейтинговая частота, MT/s", "Rated speed, MT/s", self.rated_mts),
            ("Источник (QVL URL) *", "Source (QVL URL) *", self.source),
            ("Примечание (RU)", "Notes (RU)", self.notes_ru),
            ("Примечание (EN)", "Notes (EN)", self.notes_en),
        ]
        for ru, en, widget in rows:
            form.addRow(lt(ru, en), widget)

        self.kit_combo.currentIndexChanged.connect(self._kit_changed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(_hint(lt(
            "Поля со звёздочкой (*) обязательны. Плата выбирается из справочника; привязка к комплекту необязательна. Редактирование встроенной QVL-записи создаёт пользовательскую копию с новым ID.",
            "Fields marked with * are required. The board is chosen from the reference database; linking a kit is optional. Editing a bundled QVL record creates a user copy with a new ID.",
        )))
        layout.addWidget(_scroll_form(content), 1)
        buttons = _dialog_buttons(self)
        buttons.accepted.disconnect()
        buttons.accepted.connect(self._try_accept)
        layout.addWidget(buttons)
        self.populate(record)

    # ---------------------------------------------------------- combo lists
    def _refresh_boards(self, selected_id: str = "") -> None:
        self.board_combo.blockSignals(True)
        try:
            self.board_combo.clear()
            self.board_combo.addItem(lt("— выберите плату —", "— select a board —"), "")
            seen: set[str] = set()
            boards = list(self.board_db.all()) if self.board_db is not None else []
            for board in boards:
                label = f"{board.vendor} {board.model}".strip() or board.id
                self.board_combo.addItem(label, board.id)
                seen.add(board.id)
            if selected_id and selected_id not in seen:
                self.board_combo.addItem(
                    f"{selected_id} " + lt("(нет в справочнике)", "(not in board database)"),
                    selected_id,
                )
            index = self.board_combo.findData(selected_id)
            self.board_combo.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self.board_combo.blockSignals(False)

    def _refresh_kits(self, selected_id: str = "") -> None:
        self.kit_combo.blockSignals(True)
        try:
            self.kit_combo.clear()
            self.kit_combo.addItem(lt("— без привязки —", "— not linked —"), "")
            seen: set[str] = set()
            kits = list(self.kit_db.all()) if self.kit_db is not None else []
            for kit in kits:
                label = f"{kit.label()} · {kit.memory_type} {kit.kit_capacity_gb:g} GB".strip()
                self.kit_combo.addItem(label, kit.id)
                seen.add(kit.id)
            if selected_id and selected_id not in seen:
                self.kit_combo.addItem(
                    f"{selected_id} " + lt("(нет в каталоге комплектов)", "(not in the kit catalog)"),
                    selected_id,
                )
            index = self.kit_combo.findData(selected_id)
            self.kit_combo.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self.kit_combo.blockSignals(False)

    def _kit_changed(self, *_args: Any) -> None:
        if self._populating or self.kit_db is None:
            return
        kit_id = self.kit_combo.currentData() or ""
        if not kit_id:
            return
        kit = self.kit_db.get(str(kit_id))
        if kit is None:
            return
        # Only prefill fields the user has not filled yet; choosing a kit to
        # link must never silently replace values that are already entered.
        if not self.vendor.text().strip():
            self.vendor.setText(kit.vendor or "")
        if not self.part_number.text().strip():
            self.part_number.setText(kit.part_number or "")
        if not self.configuration.text().strip():
            self.configuration.setText(f"{kit.module_count} x {kit.module_capacity_gb:g} GB")
        if self.rated_mts.value() == 0:
            self.rated_mts.setValue(int(kit.rated_mts or 0))

    # ------------------------------------------------------------ form state
    def populate(self, record: QvlRecord | None) -> None:
        """Fill the form from ``record``; ``None`` restores empty defaults."""
        self._editing = record
        self._populating = True
        try:
            self._refresh_boards(record.board_id if record is not None else "")
            self._refresh_kits(record.kit_id if record is not None else "")
            if record is None:
                self.id_edit.setText("")
                self.vendor.setText("")
                self.part_number.setText("")
                self.configuration.setText("")
                self.rated_mts.setValue(0)
                self.source.setText("")
                self.notes_ru.setPlainText("")
                self.notes_en.setPlainText("")
                return
            self.id_edit.setText(record.id or "")
            self.vendor.setText(record.vendor or "")
            self.part_number.setText(record.part_number or "")
            self.configuration.setText(record.configuration or "")
            self.rated_mts.setValue(int(record.rated_mts or 0))
            self.source.setText(record.source or "")
            self.notes_ru.setPlainText(record.notes_ru or "")
            self.notes_en.setPlainText(record.notes_en or "")
        finally:
            self._populating = False

    def payload(self) -> dict[str, Any]:
        """Return all fields as a ``QvlRecord.from_dict``-compatible dict."""
        return {
            "id": self.id_edit.text().strip(),
            "board_id": str(self.board_combo.currentData() or ""),
            "vendor": self.vendor.text().strip(),
            "part_number": self.part_number.text().strip(),
            "configuration": self.configuration.text().strip(),
            "rated_mts": int(self.rated_mts.value()),
            "kit_id": str(self.kit_combo.currentData() or ""),
            "source": self.source.text().strip(),
            "notes_ru": self.notes_ru.toPlainText().strip(),
            "notes_en": self.notes_en.toPlainText().strip(),
            "user_defined": True,
        }

    # ------------------------------------------------------------- accepting
    def _try_accept(self) -> None:
        payload = self.payload()

        generated_id = False
        if not payload["id"]:
            base = _slug(f"qvl-{payload['board_id']}-{payload['part_number'] or payload['vendor']}") or "qvl"
            existing_ids = {item.id for item in self.database.all()} if self.database is not None else set()
            payload["id"] = _unique_id(base, existing_ids)
            generated_id = True

        candidate = QvlRecord.from_dict(payload)
        candidate.user_defined = True
        errors = validate_qvl(candidate)
        if errors:
            QMessageBox.warning(
                self, self.windowTitle(),
                lt("Проверьте обязательные поля:", "Check the required fields:")
                + "\n" + "\n".join("• " + error for error in errors),
            )
            return

        if self.database is not None:
            existing = self.database.get(candidate.id)
            if existing is not None and not existing.user_defined:
                QMessageBox.warning(
                    self, self.windowTitle(),
                    lt(
                        "Нельзя перезаписать встроенную QVL-запись. Измените ID (например, добавьте _user).",
                        "Bundled QVL records cannot be overwritten. Change the ID (e.g. add _user).",
                    ),
                )
                return
            if existing is not None and (self._editing is None or existing.id != self._editing.id):
                QMessageBox.warning(
                    self, self.windowTitle(),
                    lt(
                        "Запись с таким ID уже существует. Укажите другой ID.",
                        "A record with this ID already exists. Choose another ID.",
                    ),
                )
                return

        if generated_id:
            self.id_edit.setText(candidate.id)
        self.result_record = candidate
        self.accept()
