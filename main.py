from __future__ import annotations

import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from midi_drum_splitter import SplitOptions, split_midi_file


class SplitWorker(QObject):
    progress = Signal(int, str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, input_file: str, output_dir: str, options: SplitOptions) -> None:
        super().__init__()
        self.input_file = input_file
        self.output_dir = output_dir
        self.options = options

    def run(self) -> None:
        try:
            result = split_midi_file(self.input_file, self.output_dir, self.options, self.progress.emit)
            self.finished.emit(result)
        except Exception:
            self.failed.emit(traceback.format_exc())


class MidiDropLineEdit(QLineEdit):
    fileDropped = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setPlaceholderText("选择或拖放 .mid / .midi 文件到这里")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        urls = event.mimeData().urls()
        if urls and _is_midi_path(urls[0].toLocalFile()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if urls:
            file_path = urls[0].toLocalFile()
            if _is_midi_path(file_path):
                self.setText(file_path)
                self.fileDropped.emit(file_path)
                event.acceptProposedAction()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.thread: QThread | None = None
        self.worker: SplitWorker | None = None
        self.setWindowTitle("MIDI 鼓轨自动拆分工具")
        self.resize(860, 620)
        self._setup_ui()

    def _setup_ui(self) -> None:
        root = QWidget()
        main_layout = QVBoxLayout(root)

        file_group = QGroupBox("文件")
        file_layout = QGridLayout(file_group)
        self.input_edit = MidiDropLineEdit()
        self.input_edit.fileDropped.connect(self._on_input_changed)
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("默认使用 MIDI 文件所在目录")
        input_button = QPushButton("选择 MIDI")
        output_button = QPushButton("选择输出目录")
        input_button.clicked.connect(self._choose_input_file)
        output_button.clicked.connect(self._choose_output_dir)
        file_layout.addWidget(QLabel("MIDI 文件"), 0, 0)
        file_layout.addWidget(self.input_edit, 0, 1)
        file_layout.addWidget(input_button, 0, 2)
        file_layout.addWidget(QLabel("输出目录"), 1, 0)
        file_layout.addWidget(self.output_edit, 1, 1)
        file_layout.addWidget(output_button, 1, 2)

        option_group = QGroupBox("选项")
        option_layout = QHBoxLayout(option_group)
        self.remove_empty_checkbox = QCheckBox("删除空轨道")
        self.remove_empty_checkbox.setChecked(True)
        self.keep_original_checkbox = QCheckBox("保留原鼓轨")
        self.keep_original_checkbox.setChecked(False)
        self.export_each_checkbox = QCheckBox("每种鼓输出一个 MIDI 文件")
        self.export_each_checkbox.setChecked(False)
        option_layout.addWidget(self.remove_empty_checkbox)
        option_layout.addWidget(self.keep_original_checkbox)
        option_layout.addWidget(self.export_each_checkbox)
        option_layout.addStretch(1)

        action_layout = QHBoxLayout()
        self.start_button = QPushButton("开始拆分")
        self.start_button.clicked.connect(self._start_split)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        action_layout.addWidget(self.start_button)
        action_layout.addWidget(self.progress_bar, 1)

        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setPlaceholderText("处理日志会显示在这里")

        main_layout.addWidget(file_group)
        main_layout.addWidget(option_group)
        main_layout.addLayout(action_layout)
        main_layout.addWidget(QLabel("日志"))
        main_layout.addWidget(self.log_text, 1)
        self.setCentralWidget(root)

    def _choose_input_file(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "选择 MIDI 文件", "", "MIDI Files (*.mid *.midi);;All Files (*)")
        if file_path:
            self.input_edit.setText(file_path)
            self._on_input_changed(file_path)

    def _choose_output_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if directory:
            self.output_edit.setText(directory)

    def _on_input_changed(self, file_path: str) -> None:
        if not self.output_edit.text().strip():
            self.output_edit.setText(str(Path(file_path).parent))

    def _start_split(self) -> None:
        input_file = self.input_edit.text().strip()
        output_dir = self.output_edit.text().strip() or str(Path(input_file).parent)
        if not input_file or not _is_midi_path(input_file) or not Path(input_file).is_file():
            QMessageBox.warning(self, "提示", "请选择有效的 .mid 或 .midi 文件。")
            return
        if not output_dir:
            QMessageBox.warning(self, "提示", "请选择输出目录。")
            return

        options = SplitOptions(
            remove_empty_tracks=self.remove_empty_checkbox.isChecked(),
            keep_original_drum_tracks=self.keep_original_checkbox.isChecked(),
            export_each_drum_to_file=self.export_each_checkbox.isChecked(),
        )
        self._set_running(True)
        self.log_text.clear()
        self.progress_bar.setValue(0)

        self.thread = QThread(self)
        self.worker = SplitWorker(input_file, output_dir, options)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(self._on_finished)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.finished.connect(self._clear_thread_refs)
        self.thread.start()

    def _on_progress(self, percent: int, message: str) -> None:
        self.progress_bar.setValue(percent)
        self.log_text.append(message)

    def _on_finished(self, result: object) -> None:
        self._set_running(False)
        self.progress_bar.setValue(100)
        self.log_text.append("完成。")
        QMessageBox.information(self, "完成", "MIDI 鼓轨拆分完成。")

    def _on_failed(self, error: str) -> None:
        self._set_running(False)
        self.log_text.append(error)
        QMessageBox.critical(self, "错误", "处理失败，详情请查看日志。")

    def _clear_thread_refs(self) -> None:
        self.thread = None
        self.worker = None

    def _set_running(self, running: bool) -> None:
        self.start_button.setEnabled(not running)
        self.input_edit.setEnabled(not running)
        self.output_edit.setEnabled(not running)
        self.remove_empty_checkbox.setEnabled(not running)
        self.keep_original_checkbox.setEnabled(not running)
        self.export_each_checkbox.setEnabled(not running)
        self.setCursor(Qt.WaitCursor if running else Qt.ArrowCursor)


def _is_midi_path(path: str) -> bool:
    return Path(path).suffix.lower() in {".mid", ".midi"}


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
