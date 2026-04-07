from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from array import array
from pathlib import Path

from PIL import Image

try:
    import numpy as np
except ImportError:
    np = None


ANALYSIS_CACHE_VERSION = 6


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def find_default_file(candidates: list[str]) -> Path | None:
    for candidate in candidates:
        path = Path(candidate)
        if path.exists():
            return path
    return None


def cache_path_for(audio_path: Path) -> Path:
    return audio_path.with_suffix(audio_path.suffix + ".beats.json")


def load_cached_intensities(audio_path: Path, fps: int, sample_rate: int) -> list[float] | None:
    cache_path = cache_path_for(audio_path)
    if not cache_path.exists():
        return None

    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    stat = audio_path.stat()
    if payload.get("audio_size") != stat.st_size:
        return None
    if payload.get("audio_mtime_ns") != stat.st_mtime_ns:
        return None
    if payload.get("cache_version") != ANALYSIS_CACHE_VERSION:
        return None
    if payload.get("fps") != fps or payload.get("sample_rate") != sample_rate:
        return None

    values = payload.get("intensities")
    if not isinstance(values, list):
        return None

    return [float(value) for value in values]


def save_cached_intensities(audio_path: Path, fps: int, sample_rate: int, intensities: list[float]) -> None:
    cache_path = cache_path_for(audio_path)
    stat = audio_path.stat()
    payload = {
        "cache_version": ANALYSIS_CACHE_VERSION,
        "audio_size": stat.st_size,
        "audio_mtime_ns": stat.st_mtime_ns,
        "fps": fps,
        "sample_rate": sample_rate,
        "intensities": intensities,
    }

    try:
        cache_path.write_text(json.dumps(payload), encoding="utf-8")
    except OSError:
        pass


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 1.0

    ordered = sorted(values)
    index = int(clamp(ratio, 0.0, 1.0) * (len(ordered) - 1))
    return ordered[index]


def analyze_audio(audio_path: Path, fps: int, sample_rate: int = 22050) -> list[float]:
    cached = load_cached_intensities(audio_path, fps, sample_rate)
    if cached is not None:
        return cached

    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg was not found in PATH.")

    command = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(audio_path),
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "s16le",
        "-",
    ]

    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0 or not result.stdout:
        error_text = result.stderr.decode("utf-8", errors="ignore").strip()
        raise RuntimeError(f"Could not decode audio with ffmpeg.\n{error_text}")

    samples = array("h")
    samples.frombytes(result.stdout)
    if sys.byteorder != "little":
        samples.byteswap()

    if not samples:
        raise RuntimeError("Audio decode returned no PCM data.")

    samples_per_frame = max(1, round(sample_rate / fps))
    raw_energy: list[float] = []
    peaks: list[float] = []

    for offset in range(0, len(samples), samples_per_frame):
        chunk = samples[offset : offset + samples_per_frame]
        if not chunk:
            continue

        sum_squares = 0
        peak = 0
        for sample in chunk:
            sample_abs = abs(sample)
            if sample_abs > peak:
                peak = sample_abs
            sum_squares += sample * sample

        rms = math.sqrt(sum_squares / len(chunk)) / 32768.0
        raw_energy.append(rms)
        peaks.append(peak / 32768.0)

    if not raw_energy:
        raise RuntimeError("Audio analysis produced no energy frames.")

    energy_floor = percentile(raw_energy, 0.42)
    energy_top = max(percentile(raw_energy, 0.985), energy_floor + 0.001)

    slow_env = raw_energy[0]
    fast_env = raw_energy[0]
    transient_map: list[float] = []
    body_map: list[float] = []

    for energy, peak in zip(raw_energy, peaks):
        slow_env = slow_env * 0.93 + energy * 0.07
        fast_env = fast_env * 0.55 + energy * 0.45
        beat = max(0.0, fast_env - slow_env)
        transient_map.append(beat * 3.6 + peak * 0.06)
        body_map.append(clamp((energy - energy_floor) / (energy_top - energy_floor), 0.0, 1.0))

    gate_floor = percentile(transient_map, 0.62)
    normalizer = max(percentile(transient_map, 0.985), gate_floor + 0.001)
    intensities: list[float] = []
    motion_level = 0.0

    for transient, body in zip(transient_map, body_map):
        accent = clamp((transient - gate_floor) / (normalizer - gate_floor), 0.0, 1.0) ** 1.55
        sustain = body ** 1.2
        target = clamp(accent * 0.82 + sustain * 0.38, 0.0, 1.0)

        if target > motion_level:
            motion_level = motion_level * 0.74 + target * 0.26
        else:
            motion_level = motion_level * 0.9 + target * 0.1

        if motion_level < 0.02:
            motion_level = 0.0

        intensities.append(clamp(motion_level, 0.0, 1.0))

    save_cached_intensities(audio_path, fps, sample_rate, intensities)
    return intensities


def decode_audio_pcm(audio_path: Path, sample_rate: int) -> array:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg was not found in PATH.")

    command = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(audio_path),
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "s16le",
        "-",
    ]

    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0 or not result.stdout:
        error_text = result.stderr.decode("utf-8", errors="ignore").strip()
        raise RuntimeError(f"Could not decode audio with ffmpeg.\n{error_text}")

    samples = array("h")
    samples.frombytes(result.stdout)
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        raise RuntimeError("Audio decode returned no PCM data.")
    return samples


def normalize_series(values: list[float], floor_ratio: float, top_ratio: float, power: float = 1.0) -> list[float]:
    if not values:
        return []

    value_floor = percentile(values, floor_ratio)
    value_top = max(percentile(values, top_ratio), value_floor + 0.00001)
    normalized: list[float] = []
    inv_range = 1.0 / (value_top - value_floor)

    for value in values:
        scaled = clamp((value - value_floor) * inv_range, 0.0, 1.0)
        normalized.append(scaled ** power)

    return normalized


def extract_audio_bands(audio_path: Path, fps: int, sample_rate: int = 22050) -> dict[str, list[float]]:
    samples = decode_audio_pcm(audio_path, sample_rate)
    samples_per_frame = max(1, round(sample_rate / fps))

    raw_energy: list[float] = []
    peaks: list[float] = []
    bass_values: list[float] = []
    mid_values: list[float] = []
    high_values: list[float] = []

    for offset in range(0, len(samples), samples_per_frame):
        chunk = samples[offset : offset + samples_per_frame]
        if not chunk:
            continue

        sum_squares = 0
        peak = 0
        for sample in chunk:
            sample_abs = abs(sample)
            if sample_abs > peak:
                peak = sample_abs
            sum_squares += sample * sample

        raw_energy.append(math.sqrt(sum_squares / len(chunk)) / 32768.0)
        peaks.append(peak / 32768.0)

        if np is None or len(chunk) < 32:
            base = raw_energy[-1]
            bass_values.append(base)
            mid_values.append(base)
            high_values.append(peaks[-1])
            continue

        chunk_np = np.asarray(chunk, dtype=np.float32) / 32768.0
        window = np.hanning(len(chunk_np)).astype(np.float32)
        spectrum = np.abs(np.fft.rfft(chunk_np * window))
        freqs = np.fft.rfftfreq(len(chunk_np), d=1.0 / sample_rate)

        bass_mask = (freqs >= 35.0) & (freqs < 180.0)
        mid_mask = (freqs >= 180.0) & (freqs < 1800.0)
        high_mask = (freqs >= 1800.0) & (freqs < 6500.0)

        bass_values.append(float(np.mean(spectrum[bass_mask])) if np.any(bass_mask) else 0.0)
        mid_values.append(float(np.mean(spectrum[mid_mask])) if np.any(mid_mask) else 0.0)
        high_values.append(float(np.mean(spectrum[high_mask])) if np.any(high_mask) else 0.0)

    bass = normalize_series(bass_values, 0.30, 0.992, power=0.9)
    mid = normalize_series(mid_values, 0.35, 0.992, power=0.95)
    high = normalize_series(high_values, 0.40, 0.995, power=1.0)
    energy = normalize_series(raw_energy, 0.30, 0.99, power=0.85)
    peak_norm = normalize_series(peaks, 0.25, 0.995, power=1.0)

    bass_fast = bass[0] if bass else 0.0
    bass_slow = bass[0] if bass else 0.0
    mid_fast = mid[0] if mid else 0.0
    mid_slow = mid[0] if mid else 0.0
    high_fast = high[0] if high else 0.0
    high_slow = high[0] if high else 0.0

    bass_hits: list[float] = []
    mid_hits: list[float] = []
    high_hits: list[float] = []
    intensity: list[float] = []
    motion_level = 0.0

    for bass_value, mid_value, high_value, energy_value, peak_value in zip(bass, mid, high, energy, peak_norm):
        bass_fast = bass_fast * 0.42 + bass_value * 0.58
        bass_slow = bass_slow * 0.94 + bass_value * 0.06
        mid_fast = mid_fast * 0.50 + mid_value * 0.50
        mid_slow = mid_slow * 0.95 + mid_value * 0.05
        high_fast = high_fast * 0.34 + high_value * 0.66
        high_slow = high_slow * 0.90 + high_value * 0.10

        bass_hit = clamp((bass_fast - bass_slow) * 2.3, 0.0, 1.0)
        mid_hit = clamp((mid_fast - mid_slow) * 2.0, 0.0, 1.0)
        high_hit = clamp((high_fast - high_slow) * 2.8, 0.0, 1.0)

        bass_hits.append(bass_hit)
        mid_hits.append(mid_hit)
        high_hits.append(high_hit)

        target = clamp(
            bass_hit * 0.58
            + mid_hit * 0.26
            + high_hit * 0.18
            + bass_value * 0.22
            + mid_value * 0.16
            + high_value * 0.12
            + energy_value * 0.18
            + peak_value * 0.08,
            0.0,
            1.0,
        )

        if target > motion_level:
            motion_level = motion_level * 0.70 + target * 0.30
        else:
            motion_level = motion_level * 0.92 + target * 0.08

        if motion_level < 0.01:
            motion_level = 0.0

        intensity.append(clamp(motion_level, 0.0, 1.0))

    return {
        "intensity": intensity,
        "bass": bass,
        "mid": mid,
        "high": high,
        "bass_hit": bass_hits,
        "mid_hit": mid_hits,
        "high_hit": high_hits,
    }


def fit_image(source_image: Image.Image, width: int, height: int) -> Image.Image:
    src_w, src_h = source_image.size
    scale = min(width / src_w, height / src_h)
    fit_w = max(1, int(src_w * scale))
    fit_h = max(1, int(src_h * scale))
    return source_image.resize((fit_w, fit_h), Image.Resampling.LANCZOS)


def calculate_offsets(
    frame_index: int,
    motion_energy: float,
    shake_strength: float,
    previous_x: float,
    previous_y: float,
    is_falling: bool,
) -> tuple[int, int, float, float]:
    phase = frame_index * 0.46
    amplitude = shake_strength * motion_energy

    target_x = (
        math.sin(phase * 1.0) * 1.0
        + math.sin(phase * 2.7 + 0.9) * 0.42
        + math.cos(phase * 4.6 + 0.2) * 0.22
    ) * amplitude
    target_y = (
        math.cos(phase * 1.1 + 0.4) * 0.78
        + math.sin(phase * 2.35 + 2.0) * 0.34
        + math.cos(phase * 4.1 + 1.3) * 0.18
    ) * amplitude

    follow = 0.8 if is_falling else 0.18
    smooth_x = previous_x * follow + target_x * (1.0 - follow)
    smooth_y = previous_y * follow + target_y * (1.0 - follow)
    return int(round(smooth_x)), int(round(smooth_y)), smooth_x, smooth_y


def build_frame(
    fitted_image: Image.Image,
    width: int,
    height: int,
    offset_x: int,
    offset_y: int,
    motion_energy: float,
    max_zoom: float,
) -> Image.Image:
    base_w, base_h = fitted_image.size
    zoom = 1.0 + motion_energy * max_zoom
    scaled_w = max(1, int(base_w * zoom))
    scaled_h = max(1, int(base_h * zoom))
    scaled = fitted_image.resize((scaled_w, scaled_h), Image.Resampling.LANCZOS)

    frame = Image.new("RGB", (width, height), (0, 0, 0))
    pos_x = (width - scaled_w) // 2 + offset_x
    pos_y = (height - scaled_h) // 2 + offset_y
    frame.paste(scaled, (pos_x, pos_y))
    return frame


def compute_shake_energy(intensity: float, previous_energy: float) -> tuple[float, float]:
    if intensity > previous_energy:
        motion_energy = intensity
    else:
        motion_energy = previous_energy * 0.86 + intensity * 0.14

    impact_boost = max(0.0, intensity - previous_energy) * 0.9
    base_shake = clamp((intensity ** 0.85) * 0.16, 0.0, 0.12)
    shake_energy = clamp(max(motion_energy + impact_boost, base_shake), 0.0, 1.0)
    if shake_energy < 0.015:
        shake_energy = 0.0

    return motion_energy, shake_energy


def render_video(
    image_path: Path,
    audio_path: Path,
    output_path: Path,
    fps: int,
    width: int,
    height: int,
    shake_strength: float,
    max_zoom: float,
    max_seconds: float | None,
) -> Path:
    print("Analyzing music...")
    intensities = analyze_audio(audio_path, fps=fps)

    if max_seconds is not None and max_seconds > 0:
        frame_limit = min(len(intensities), int(max_seconds * fps))
        intensities = intensities[:frame_limit]

    if not intensities:
        raise RuntimeError("No frames were produced for rendering.")

    print(f"Rendering {len(intensities)} frames ({len(intensities) / fps:.1f}s)")
    source_image = Image.open(image_path).convert("RGB")
    fitted_image = fit_image(source_image, width, height)

    ffmpeg_command = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-i",
        str(audio_path),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "libx264",
        "-preset",
        "slow",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        "-shortest",
        str(output_path),
    ]

    process = subprocess.Popen(ffmpeg_command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    if process.stdin is None:
        raise RuntimeError("Could not open ffmpeg stdin.")

    motion_energy = 0.0
    offset_x_state = 0.0
    offset_y_state = 0.0

    try:
        for frame_index, intensity in enumerate(intensities):
            previous_energy = motion_energy
            motion_energy, shake_energy = compute_shake_energy(intensity, previous_energy)

            offset_x, offset_y, offset_x_state, offset_y_state = calculate_offsets(
                frame_index=frame_index,
                motion_energy=shake_energy,
                shake_strength=shake_strength,
                previous_x=offset_x_state,
                previous_y=offset_y_state,
                is_falling=intensity <= previous_energy,
            )

            frame = build_frame(
                fitted_image=fitted_image,
                width=width,
                height=height,
                offset_x=offset_x,
                offset_y=offset_y,
                motion_energy=shake_energy,
                max_zoom=max_zoom,
            )
            process.stdin.write(frame.tobytes())

            if frame_index % fps == 0 or frame_index == len(intensities) - 1:
                progress = (frame_index + 1) / len(intensities) * 100
                print(f"Render: {progress:5.1f}%")
    finally:
        process.stdin.close()

    stderr_data = process.stderr.read() if process.stderr is not None else b""
    return_code = process.wait()
    if return_code != 0:
        error_text = stderr_data.decode("utf-8", errors="ignore").strip()
        raise RuntimeError(f"ffmpeg failed.\n{error_text}")

    return output_path


def resample_series(values: list[float], source_fps: int, target_fps: int) -> list[float]:
    if not values:
        return []
    if source_fps == target_fps:
        return list(values)

    duration = len(values) / source_fps
    target_length = max(1, int(math.ceil(duration * target_fps)))
    result: list[float] = []

    for index in range(target_length):
        source_position = index * source_fps / target_fps
        left_index = min(int(source_position), len(values) - 1)
        right_index = min(left_index + 1, len(values) - 1)
        fraction = source_position - left_index
        interpolated = values[left_index] * (1.0 - fraction) + values[right_index] * fraction
        result.append(interpolated)

    return result


def downsample_offsets(
    offsets: list[tuple[float, float]],
    source_fps: int,
    target_fps: int,
) -> list[tuple[float, float]]:
    if not offsets:
        return []
    if source_fps == target_fps:
        return list(offsets)

    duration = len(offsets) / source_fps
    target_length = max(1, int(math.ceil(duration * target_fps)))
    downsampled: list[tuple[float, float]] = []
    previous_side = 0.0
    previous_up = 0.0

    for index in range(target_length):
        start = int(index * source_fps / target_fps)
        end = int((index + 1) * source_fps / target_fps)
        start = min(start, len(offsets) - 1)
        end = max(start + 1, min(end, len(offsets)))
        window = offsets[start:end]

        avg_side = sum(side for side, _ in window) / len(window)
        avg_up = sum(up for _, up in window) / len(window)
        peak_side = max(window, key=lambda item: abs(item[0]))[0]
        peak_up = max(window, key=lambda item: abs(item[1]))[1]

        dominant_side = avg_side * 0.42 + peak_side * 0.58
        dominant_up = avg_up * 0.40 + peak_up * 0.60

        smooth_side = previous_side * 0.35 + dominant_side * 0.65
        smooth_up = previous_up * 0.38 + dominant_up * 0.62

        max_delta_side = max(0.85, abs(peak_side) * 0.55)
        max_delta_up = max(0.80, abs(peak_up) * 0.55)
        smooth_side = previous_side + clamp(smooth_side - previous_side, -max_delta_side, max_delta_side)
        smooth_up = previous_up + clamp(smooth_up - previous_up, -max_delta_up, max_delta_up)

        previous_side = smooth_side
        previous_up = smooth_up
        downsampled.append((round(smooth_side, 4), round(smooth_up, 4)))

    return downsampled


def build_shake_offsets(intensities: list[float], shake_strength: float, scale: float) -> list[tuple[float, float]]:
    offsets: list[tuple[float, float]] = []
    motion_energy = 0.0
    offset_x_state = 0.0
    offset_y_state = 0.0

    for frame_index, intensity in enumerate(intensities):
        previous_energy = motion_energy
        motion_energy, shake_energy = compute_shake_energy(intensity, previous_energy)

        offset_x, offset_y, offset_x_state, offset_y_state = calculate_offsets(
            frame_index=frame_index,
            motion_energy=shake_energy,
            shake_strength=shake_strength,
            previous_x=offset_x_state,
            previous_y=offset_y_state,
            is_falling=intensity <= previous_energy,
        )

        side = round(offset_x * scale, 4)
        up = round((-offset_y) * scale * 0.9, 4)
        if abs(side) < 0.0001:
            side = 0.0
        if abs(up) < 0.0001:
            up = 0.0
        offsets.append((side, up))

    return offsets


def build_doom_shake_offsets(
    audio_path: Path,
    source_fps: int,
    tic_rate: int,
    shake_strength: float,
    scale: float,
) -> list[tuple[float, float]]:
    internal_fps = max(source_fps, tic_rate * 4)
    features = extract_audio_bands(audio_path, fps=internal_fps)

    intensity = features["intensity"]
    bass = features["bass"]
    mid = features["mid"]
    high = features["high"]
    bass_hit = features["bass_hit"]
    mid_hit = features["mid_hit"]
    high_hit = features["high_hit"]

    offsets_high_rate: list[tuple[float, float]] = []
    previous_side = 0.0
    previous_up = 0.0
    motion_energy = 0.0
    impact_memory = 0.0

    for index, base_intensity in enumerate(intensity):
        impact = clamp(
            bass_hit[index] * 1.10 + mid_hit[index] * 0.72 + high_hit[index] * 0.38,
            0.0,
            1.35,
        )
        instrument_motion = clamp(
            bass_hit[index] * 1.05
            + mid_hit[index] * 0.68
            + high_hit[index] * 0.32
            + bass[index] * 0.30
            + mid[index] * 0.24
            + high[index] * 0.14,
            0.0,
            1.0,
        )
        target_energy = clamp(base_intensity * 0.74 + instrument_motion * 0.68, 0.0, 1.0)

        if target_energy > motion_energy:
            motion_energy = motion_energy * 0.42 + target_energy * 0.58
        else:
            motion_energy = motion_energy * 0.90 + target_energy * 0.10

        impact_memory = max(impact, impact_memory * 0.82)
        total_energy = clamp(motion_energy + impact_memory * 0.42, 0.0, 1.35)

        phase = index * 0.26
        amplitude = shake_strength * scale * total_energy

        side_target = amplitude * (
            math.sin(phase * 1.15 + bass_hit[index] * 1.3) * (0.60 + mid[index] * 0.58)
            + math.sin(phase * 2.85 + high_hit[index] * 1.8 + 0.6) * (0.14 + high[index] * 0.28)
            + math.cos(phase * 1.75 + mid_hit[index] * 1.1 + 0.25) * (0.12 + bass[index] * 0.22)
        )
        up_target = amplitude * (
            math.cos(phase * 1.05 + bass[index] * 0.9 + 0.35) * (0.52 + bass[index] * 0.82)
            + math.sin(phase * 2.15 + mid_hit[index] * 1.4 + 1.7) * (0.14 + mid[index] * 0.24)
            + math.cos(phase * 3.45 + high[index] * 1.7 + 1.2) * (0.06 + high_hit[index] * 0.16)
        )

        side_follow = 0.74 if abs(side_target) < abs(previous_side) else 0.18
        up_follow = 0.76 if abs(up_target) < abs(previous_up) else 0.22
        smooth_side = previous_side * side_follow + side_target * (1.0 - side_follow)
        smooth_up = previous_up * up_follow + up_target * (1.0 - up_follow)

        previous_side = smooth_side
        previous_up = smooth_up
        offsets_high_rate.append((smooth_side, smooth_up * 0.92))

    return downsample_offsets(offsets_high_rate, source_fps=internal_fps, target_fps=tic_rate)


def generate_zscript_data(
    offsets: list[tuple[float, float]],
    class_name: str,
    map_name: str,
) -> str:
    lines = [
        "// Auto-generated by music_visualizer.py",
        f"// Map: {map_name}",
        f"// Samples: {len(offsets)} at 35 tics/sec",
        "",
        f"class {class_name} : StaticEventHandler",
        "{",
        "    Array<double> ShakeSide;",
        "    Array<double> ShakeUp;",
        "    bool WasTitleMapActive;",
        "",
        "    override void OnRegister()",
        "    {",
        "        super.OnRegister();",
        "        ShakeSide.Clear();",
        "        ShakeUp.Clear();",
    ]

    for side, up in offsets:
        lines.append(f"        ShakeSide.Push({side:.4f});")
        lines.append(f"        ShakeUp.Push({up:.4f});")

    lines.extend(
        [
            "    }",
            "",
            "    bool IsActiveTitleMap()",
            "    {",
            f'        return level != null && level.MapName == "{map_name}";',
            "    }",
            "",
            "    void ApplyOffset(double side, double up)",
            "    {",
            "        for (int i = 0; i < MAXPLAYERS; i++)",
            "        {",
            "            if (!PlayerInGame[i])",
            "            {",
            "                continue;",
            "            }",
            "",
            "            PlayerInfo p = players[i];",
            "            if (p.Camera == null)",
            "            {",
            "                continue;",
            "            }",
            "",
            "            p.Cheats |= CF_INTERPVIEW;",
            "            vector3 offset = (0.0, side, up);",
            "            p.Camera.SetViewPos(offset);",
            "        }",
            "    }",
            "",
            "    override void WorldTick()",
            "    {",
            "        bool active = IsActiveTitleMap();",
            "        if (!active)",
            "        {",
            "            if (WasTitleMapActive)",
            "            {",
            "                ApplyOffset(0.0, 0.0);",
            "                WasTitleMapActive = false;",
            "            }",
            "            return;",
            "        }",
            "",
            "        WasTitleMapActive = true;",
            "        int tick = level.MapTime;",
            "        double side = 0.0;",
            "        double up = 0.0;",
            "",
            "        if (tick >= 0 && tick < ShakeSide.Size())",
            "        {",
            "            side = ShakeSide[tick];",
            "            up = ShakeUp[tick];",
            "        }",
            "",
            "        ApplyOffset(side, up);",
            "    }",
            "}",
            "",
        ]
    )

    return "\n".join(lines)


def update_zscript_txt_content(existing_text: str, include_path: str) -> str:
    normalized = existing_text.replace("\ufeff", "").replace("\r\n", "\n").strip()
    raw_lines = normalized.split("\n") if normalized else []
    lines = [line for line in raw_lines if not line.strip().lower().startswith("version ")]
    lines.insert(0, 'version "4.10"')

    include_line = f'#include "{include_path}"'
    if include_line not in lines:
        lines.append(include_line)

    return "\n".join(lines) + "\n"


def update_mapinfo_music_content(existing_text: str, map_name: str, music_value: str) -> str:
    normalized = existing_text.replace("\ufeff", "").replace("\r\n", "\n")
    lines = normalized.split("\n")
    result: list[str] = []
    map_pattern = re.compile(rf"^\s*Map\s+{re.escape(map_name)}\b", re.IGNORECASE)

    in_target_map = False
    seen_open = False
    music_written = False
    brace_depth = 0
    found_map = False

    for line in lines:
        stripped = line.strip()

        if not in_target_map and map_pattern.match(stripped):
            in_target_map = True
            seen_open = False
            music_written = False
            brace_depth = 0
            found_map = True

        if in_target_map:
            if "{" in line:
                seen_open = True

            if stripped.lower().startswith("music"):
                indent = line[: len(line) - len(line.lstrip())]
                result.append(f'{indent}music = "{music_value}"')
                music_written = True
                brace_depth += line.count("{") - line.count("}")
                if seen_open and brace_depth <= 0:
                    in_target_map = False
                continue

            if seen_open and stripped == "}" and brace_depth == 1 and not music_written:
                indent = line[: len(line) - len(line.lstrip())]
                result.append(f'{indent}\tmusic = "{music_value}"')
                music_written = True

            result.append(line)
            brace_depth += line.count("{") - line.count("}")
            if seen_open and brace_depth <= 0:
                in_target_map = False
            continue

        result.append(line)

    if not found_map:
        if result and result[-1].strip():
            result.append("")
        result.extend(
            [
                f"Map {map_name}",
                "{",
                f'\tmusic = "{music_value}"',
                "}",
            ]
        )

    return "\n".join(result).rstrip() + "\n"


def update_mapinfo_eventhandler_content(existing_text: str, class_name: str) -> str:
    normalized = existing_text.replace("\ufeff", "").replace("\r\n", "\n")
    lines = normalized.split("\n")
    result: list[str] = []

    in_gameinfo = False
    seen_open = False
    handler_written = False
    brace_depth = 0
    found_gameinfo = False

    for line in lines:
        stripped = line.strip()

        if not in_gameinfo and stripped.lower().startswith("gameinfo"):
            in_gameinfo = True
            seen_open = False
            handler_written = False
            brace_depth = 0
            found_gameinfo = True

        if in_gameinfo:
            if "{" in line:
                seen_open = True

            if stripped.lower().startswith("addeventhandlers"):
                indent = line[: len(line) - len(line.lstrip())]
                existing_value = ""
                if "=" in line:
                    existing_value = line.split("=", 1)[1].strip().strip('"')

                handlers = [item.strip() for item in existing_value.split(",") if item.strip()]
                if class_name not in handlers:
                    handlers.append(class_name)
                joined = ", ".join(handlers) if handlers else class_name
                result.append(f'{indent}AddEventHandlers = "{joined}"')
                handler_written = True
                brace_depth += line.count("{") - line.count("}")
                if seen_open and brace_depth <= 0:
                    in_gameinfo = False
                continue

            if seen_open and stripped == "}" and brace_depth == 1 and not handler_written:
                indent = line[: len(line) - len(line.lstrip())]
                result.append(f'{indent}\tAddEventHandlers = "{class_name}"')
                handler_written = True

            result.append(line)
            brace_depth += line.count("{") - line.count("}")
            if seen_open and brace_depth <= 0:
                in_gameinfo = False
            continue

        result.append(line)

    if not found_gameinfo:
        if result and result[-1].strip():
            result.append("")
        result.extend(
            [
                "GameInfo",
                "{",
                f'\tAddEventHandlers = "{class_name}"',
                "}",
            ]
        )

    return "\n".join(result).rstrip() + "\n"


def export_titlemap_zscript(
    audio_path: Path,
    output_file: Path,
    source_fps: int,
    tic_rate: int,
    shake_strength: float,
    offset_scale: float,
    class_name: str,
    map_name: str,
) -> Path:
    offsets = build_doom_shake_offsets(
        audio_path=audio_path,
        source_fps=source_fps,
        tic_rate=tic_rate,
        shake_strength=shake_strength,
        scale=offset_scale,
    )
    zscript_text = generate_zscript_data(offsets, class_name=class_name, map_name=map_name)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(zscript_text, encoding="utf-8")
    return output_file


def sync_mod_files(
    mod_dir: Path,
    generated_file_name: str,
    map_name: str,
    music_value: str,
    class_name: str,
) -> None:
    zscript_dir = mod_dir / "zscript"
    zscript_dir.mkdir(parents=True, exist_ok=True)

    zscript_txt = mod_dir / "zscript.txt"
    mapinfo_txt = mod_dir / "mapinfo.txt"

    zscript_content = zscript_txt.read_text(encoding="utf-8-sig") if zscript_txt.exists() else ""
    zscript_txt.write_text(
        update_zscript_txt_content(zscript_content, f"zscript/{generated_file_name}"),
        encoding="utf-8",
    )

    mapinfo_content = mapinfo_txt.read_text(encoding="utf-8-sig") if mapinfo_txt.exists() else ""
    mapinfo_with_music = update_mapinfo_music_content(mapinfo_content, map_name=map_name, music_value=music_value)
    mapinfo_with_handler = update_mapinfo_eventhandler_content(mapinfo_with_music, class_name=class_name)
    mapinfo_txt.write_text(mapinfo_with_handler, encoding="utf-8")


def play_video(video_path: Path) -> None:
    if shutil.which("ffplay") is None:
        print("ffplay was not found, skipping playback.")
        return

    subprocess.run(
        ["ffplay", "-autoexit", "-loglevel", "quiet", str(video_path)],
        check=False,
    )


def parse_args() -> argparse.Namespace:
    default_image = find_default_file(["TM_BACK.png", "background.png", "image.png"])
    default_audio = find_default_file(["TitleMapPB.ogg", "music.ogg", "music.mp3", "music.wav"])
    default_output = Path("music_visualizer_output.mp4")

    parser = argparse.ArgumentParser(
        description="Render music visualization and optionally export Doom TITLEMAP shake ZScript."
    )
    parser.add_argument("--image", type=Path, default=default_image, help="Path to the image.")
    parser.add_argument("--audio", type=Path, default=default_audio, help="Path to the audio file.")
    parser.add_argument("--output", type=Path, default=default_output, help="Where to write the output mp4.")
    parser.add_argument("--fps", type=int, default=60, help="Output video FPS.")
    parser.add_argument("--width", type=int, default=1280, help="Output video width.")
    parser.add_argument("--height", type=int, default=720, help="Output video height.")
    parser.add_argument("--shake-strength", type=float, default=16.0, help="Maximum shake strength in pixels.")
    parser.add_argument("--max-zoom", type=float, default=0.0, help="Maximum zoom amount on hits.")
    parser.add_argument("--max-seconds", type=float, default=None, help="Limit preview length in seconds.")
    parser.add_argument(
        "--play",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Play the resulting video with ffplay after rendering.",
    )
    parser.add_argument("--skip-video", action="store_true", help="Skip mp4 rendering.")
    parser.add_argument(
        "--export-zscript-file",
        type=Path,
        default=None,
        help="Export generated ZScript data to a specific file.",
    )
    parser.add_argument(
        "--export-mod-dir",
        type=Path,
        default=None,
        help="Export the generated ZScript directly into a Doom mod directory.",
    )
    parser.add_argument("--titlemap-name", type=str, default="TITLEMAP", help="Target map name.")
    parser.add_argument("--doom-tic-rate", type=int, default=35, help="Tick rate for Doom export.")
    parser.add_argument(
        "--doom-offset-scale",
        type=float,
        default=2.50,
        help="Scale factor converting screen shake into Doom camera offset.",
    )
    parser.add_argument(
        "--zscript-class-name",
        type=str,
        default="PBTitleMapShakeHandler",
        help="Generated ZScript class name.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.image is None or not args.image.exists():
        raise SystemExit("Image file was not found. Use --image.")
    if args.audio is None or not args.audio.exists():
        raise SystemExit("Audio file was not found. Use --audio.")
    if shutil.which("ffmpeg") is None:
        raise SystemExit("ffmpeg was not found in PATH.")
    if args.skip_video and args.export_zscript_file is None and args.export_mod_dir is None:
        raise SystemExit("Nothing to do. Remove --skip-video or add an export target.")

    try:
        export_targets: list[Path] = []
        analysis_fps = max(24, args.fps)

        if args.export_zscript_file is not None:
            export_targets.append(
                export_titlemap_zscript(
                    audio_path=args.audio,
                    output_file=args.export_zscript_file,
                    source_fps=analysis_fps,
                    tic_rate=max(1, args.doom_tic_rate),
                    shake_strength=max(0.0, args.shake_strength),
                    offset_scale=max(0.0001, args.doom_offset_scale),
                    class_name=args.zscript_class_name,
                    map_name=args.titlemap_name,
                )
            )

        if args.export_mod_dir is not None:
            generated_name = "titlemap_music_shake.zs"
            generated_path = args.export_mod_dir / "zscript" / generated_name
            export_targets.append(
                export_titlemap_zscript(
                    audio_path=args.audio,
                    output_file=generated_path,
                    source_fps=analysis_fps,
                    tic_rate=max(1, args.doom_tic_rate),
                    shake_strength=max(0.0, args.shake_strength),
                    offset_scale=max(0.0001, args.doom_offset_scale),
                    class_name=args.zscript_class_name,
                    map_name=args.titlemap_name,
                )
            )
            sync_mod_files(
                mod_dir=args.export_mod_dir,
                generated_file_name=generated_name,
                map_name=args.titlemap_name,
                music_value=f"music/{args.audio.name}",
                class_name=args.zscript_class_name,
            )

        if not args.skip_video:
            output_path = render_video(
                image_path=args.image,
                audio_path=args.audio,
                output_path=args.output,
                fps=analysis_fps,
                width=max(320, args.width),
                height=max(240, args.height),
                shake_strength=max(0.0, args.shake_strength),
                max_zoom=clamp(args.max_zoom, 0.0, 0.5),
                max_seconds=args.max_seconds,
            )
            print(f"Video rendered: {output_path}")

            if args.play:
                play_video(output_path)

        for target in export_targets:
            print(f"ZScript exported: {target}")
    except KeyboardInterrupt:
        print("Stopped by user.")
    except Exception as exc:
        raise SystemExit(f"Error: {exc}") from exc


if __name__ == "__main__":
    main()
