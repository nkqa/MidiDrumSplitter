from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import mido
from mido import Message, MetaMessage, MidiFile, MidiTrack


DRUM_CHANNEL = 9

DRUM_TRACK_KEYWORDS = ("drum", "drums", "percussion", "kit")

GM_DRUM_MAP = {
    35: "Bass Drum 2",
    36: "Bass Drum 1",
    37: "Side Stick",
    38: "Snare1",
    39: "Hand Clap",
    40: "Snare2",
    41: "Low Floor Tom",
    42: "Closed Hi-Hat",
    43: "High Floor Tom",
    44: "Pedal Hi-Hat",
    45: "Low Tom",
    46: "Open Hi-Hat",
    47: "Low-Mid Tom",
    48: "Hi Mid Tom",
    49: "Crash Cymbal 1",
    50: "High Tom",
    51: "Ride Cymbal 1",
    52: "Chinese Cymbal",
    53: "Ride Bell",
    54: "Tambourine",
    55: "Splash Cymbal",
    56: "Cowbell",
    57: "Crash Cymbal 2",
    58: "Vibraslap",
    59: "Ride Cymbal 2",
}


@dataclass(frozen=True)
class SplitOptions:
    remove_empty_tracks: bool = True
    keep_original_drum_tracks: bool = False
    export_each_drum_to_file: bool = False


@dataclass(frozen=True)
class SplitResult:
    output_file: Path | None
    extra_files: list[Path]
    drum_tracks: list[str]
    pitches: list[int]
    logs: list[str]


@dataclass(frozen=True)
class TimedMessage:
    time: int
    message: Message | MetaMessage
    order: int


def drum_name(pitch: int) -> str:
    return GM_DRUM_MAP.get(pitch, f"Pitch {pitch}")


def split_midi_file(
    input_path: str | Path,
    output_dir: str | Path | None = None,
    options: SplitOptions | None = None,
    progress: Callable[[int, str], None] | None = None,
) -> SplitResult:
    input_path = Path(input_path)
    output_dir = Path(output_dir) if output_dir else input_path.parent
    options = options or SplitOptions()
    logs: list[str] = []

    def report(percent: int, message: str) -> None:
        logs.append(message)
        if progress:
            progress(percent, message)

    report(5, f"读取 MIDI：{input_path}")
    midi = MidiFile(input_path)
    report(15, f"MIDI Format {midi.type}，ticks_per_beat={midi.ticks_per_beat}，轨道数={len(midi.tracks)}")

    analysis = _analyze_tracks(midi)
    drum_track_indexes = [item[0] for item in analysis if item[1]]
    pitch_set = sorted({pitch for _, _, pitches, _ in analysis for pitch in pitches})
    drum_track_names = [name for _, is_drum, _, name in analysis if is_drum]

    if not drum_track_indexes:
        raise ValueError("未发现鼓轨：没有 Channel 10 事件，也没有 Drum/Drums/Percussion/Kit 命名轨道。")
    if not pitch_set:
        raise ValueError("发现鼓轨，但鼓轨中没有 Note On/Note Off 音符事件。")

    report(30, f"发现鼓轨：{', '.join(drum_track_names)}")
    report(35, f"发现鼓音符：{', '.join(f'{pitch} {drum_name(pitch)}' for pitch in pitch_set)}")

    output_file = output_dir / f"{input_path.stem}_split{input_path.suffix}"
    split_midi = _build_split_midi(midi, drum_track_indexes, pitch_set, options)
    output_dir.mkdir(parents=True, exist_ok=True)
    split_midi.save(output_file)
    report(70, f"已输出拆分 MIDI：{output_file}")

    extra_files: list[Path] = []
    if options.export_each_drum_to_file:
        for index, pitch in enumerate(pitch_set, start=1):
            safe_name = _safe_file_name(drum_name(pitch))
            drum_file = output_dir / f"{safe_name}.mid"
            single_midi = _build_single_pitch_midi(midi, drum_track_indexes, pitch, options)
            single_midi.save(drum_file)
            extra_files.append(drum_file)
            report(70 + int(index / len(pitch_set) * 25), f"已输出单鼓 MIDI：{drum_file}")

    report(100, "处理完成")
    return SplitResult(output_file, extra_files, drum_track_names, pitch_set, logs)


def _analyze_tracks(midi: MidiFile) -> list[tuple[int, bool, set[int], str]]:
    result: list[tuple[int, bool, set[int], str]] = []
    for index, track in enumerate(midi.tracks):
        track_name = _track_name(track) or f"Track {index + 1}"
        has_drum_channel = any(
            getattr(message, "channel", None) == DRUM_CHANNEL
            for message in track
            if not message.is_meta
        )
        name_looks_drum = any(keyword in track_name.lower() for keyword in DRUM_TRACK_KEYWORDS)
        is_drum = has_drum_channel or name_looks_drum
        pitches = {
            message.note
            for message in track
            if is_drum and message.type in ("note_on", "note_off") and _is_drum_message(message, name_looks_drum)
        }
        result.append((index, is_drum, pitches, track_name))
    return result


def _build_split_midi(
    midi: MidiFile,
    drum_track_indexes: Iterable[int],
    pitches: Iterable[int],
    options: SplitOptions,
) -> MidiFile:
    drum_track_indexes = set(drum_track_indexes)
    output_type = 1 if midi.type == 0 else midi.type
    output = MidiFile(type=output_type, ticks_per_beat=midi.ticks_per_beat, charset=midi.charset, debug=midi.debug, clip=midi.clip)
    source_tracks = list(_source_tracks_for_split(midi, drum_track_indexes, options.keep_original_drum_tracks))

    for track in source_tracks:
        if not options.remove_empty_tracks or not _is_empty_track(track):
            output.tracks.append(track.copy())

    timed_drum_messages = _collect_drum_timed_messages(midi, drum_track_indexes)
    for pitch in pitches:
        track = _make_pitch_track(timed_drum_messages, pitch)
        if not options.remove_empty_tracks or not _is_empty_track(track):
            output.tracks.append(track)

    return output


def _build_single_pitch_midi(
    midi: MidiFile,
    drum_track_indexes: Iterable[int],
    pitch: int,
    options: SplitOptions,
) -> MidiFile:
    drum_track_indexes = set(drum_track_indexes)
    output_type = 1 if midi.type == 0 else midi.type
    output = MidiFile(type=output_type, ticks_per_beat=midi.ticks_per_beat, charset=midi.charset, debug=midi.debug, clip=midi.clip)

    for track in _source_tracks_for_split(midi, drum_track_indexes, False):
        if not options.remove_empty_tracks or not _is_empty_track(track):
            output.tracks.append(track.copy())

    track = _make_pitch_track(_collect_drum_timed_messages(midi, drum_track_indexes), pitch)
    if not options.remove_empty_tracks or not _is_empty_track(track):
        output.tracks.append(track)
    return output


def _source_tracks_for_split(midi: MidiFile, drum_track_indexes: set[int], keep_drums: bool) -> Iterable[MidiTrack]:
    for index, track in enumerate(midi.tracks):
        if index in drum_track_indexes and not keep_drums:
            remaining_track = _track_without_drum_messages(track)
            if remaining_track:
                yield remaining_track
            continue
        yield track


def _track_without_drum_messages(track: MidiTrack) -> MidiTrack | None:
    track_name = _track_name(track) or ""
    name_looks_drum = any(keyword in track_name.lower() for keyword in DRUM_TRACK_KEYWORDS)
    timed = []
    for order, (time, message) in enumerate(_absolute_messages(track)):
        if _should_remove_from_original_drum_track(message, name_looks_drum):
            continue
        timed.append(TimedMessage(time, message.copy(), order))
    if not timed:
        return None
    return _timed_to_track(timed)


def _collect_drum_timed_messages(midi: MidiFile, drum_track_indexes: set[int]) -> list[TimedMessage]:
    collected: list[TimedMessage] = []
    offset = 0
    for track_index in drum_track_indexes:
        track_name = _track_name(midi.tracks[track_index]) or ""
        name_looks_drum = any(keyword in track_name.lower() for keyword in DRUM_TRACK_KEYWORDS)
        for order, (time, message) in enumerate(_absolute_messages(midi.tracks[track_index])):
            if message.is_meta:
                continue
            if message.type in ("note_on", "note_off") and not _is_drum_message(message, name_looks_drum):
                continue
            collected.append(TimedMessage(time, message.copy(), offset + order))
        offset += len(midi.tracks[track_index]) + 1
    return sorted(collected, key=lambda item: (item.time, item.order))


def _make_pitch_track(timed_messages: list[TimedMessage], pitch: int) -> MidiTrack:
    selected = [TimedMessage(0, MetaMessage("track_name", name=drum_name(pitch), time=0), -1)]
    for item in timed_messages:
        message = item.message
        if message.type in ("note_on", "note_off") and message.note != pitch:
            continue
        selected.append(TimedMessage(item.time, message.copy(), item.order))
    return _timed_to_track(sorted(selected, key=lambda item: (item.time, item.order)))


def _timed_to_track(timed_messages: list[TimedMessage]) -> MidiTrack:
    track = MidiTrack()
    previous_time = 0
    has_end = False
    for item in timed_messages:
        message = item.message.copy(time=item.time - previous_time)
        previous_time = item.time
        if message.type == "end_of_track":
            has_end = True
        track.append(message)
    if not has_end:
        track.append(MetaMessage("end_of_track", time=0))
    return track


def _absolute_messages(track: MidiTrack) -> Iterable[tuple[int, Message | MetaMessage]]:
    current = 0
    for message in track:
        current += message.time
        yield current, message


def _track_name(track: MidiTrack) -> str | None:
    for message in track:
        if message.type == "track_name":
            return message.name
    return None


def _is_drum_message(message: Message | MetaMessage, name_looks_drum: bool) -> bool:
    if message.is_meta:
        return False
    if getattr(message, "channel", None) == DRUM_CHANNEL:
        return True
    return name_looks_drum and hasattr(message, "channel")


def _should_remove_from_original_drum_track(message: Message | MetaMessage, name_looks_drum: bool) -> bool:
    if message.is_meta or message.type == "sysex":
        return False
    return _is_drum_message(message, name_looks_drum)


def _is_empty_track(track: MidiTrack) -> bool:
    return all(message.is_meta and message.type in ("track_name", "end_of_track") for message in track)


def _safe_file_name(name: str) -> str:
    invalid = '<>:"/\\|?*'
    return "".join("_" if char in invalid else char for char in name).strip() or "Pitch"
