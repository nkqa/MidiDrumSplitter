# MIDI 鼓轨自动拆分工具

一个 Windows 桌面工具，用于自动识别 MIDI 鼓轨，并按鼓 Pitch 拆分为多个独立轨道或独立 MIDI 文件。

## 功能

- 支持拖放或选择 `.mid` / `.midi` 文件。
- 优先识别 MIDI Channel 10（内部 channel 9）鼓轨。
- 兼容按轨道名识别 `Drum`、`Drums`、`Percussion`、`Kit`。
- 按 GM Drum Map 自动命名拆分轨道。
- 保留 Tempo、Time Signature、Key Signature、PPQ、Meta Event、非鼓轨、SysEx、控制器、力度、长度和时值位置。
- 支持删除空轨道、保留原鼓轨、每种鼓输出单独 MIDI 文件。

## 安装与运行

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

## 打包 EXE

```powershell
pyinstaller --noconfirm --onefile --windowed --name midi-drum-splitter main.py
```

打包完成后，单文件 EXE 位于 `dist\midi-drum-splitter.exe`。

## 输出规则

- 默认输出：`原文件名_split.mid`。
- 开启“每种鼓输出一个 MIDI 文件”后，会额外输出 `Bass Drum 1.mid`、`Snare1.mid` 等文件。
- 如果输入是 Format 0，拆分后需要多轨结构，因此输出会使用 Format 1，同时保留 PPQ 和事件时间。
