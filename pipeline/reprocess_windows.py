"""Agrupa regiões próximas para reprocessar com contexto compartilhado."""


def build_reprocess_windows(
    segments: list[dict],
    *,
    context_ms: int = 1500,
    max_window_ms: int = 15_000,
) -> list[dict]:
    """Retorna janelas agrupadas e os IDs de segmentos cobertos por cada uma."""
    if context_ms < 0 or max_window_ms <= 0:
        raise ValueError("Parâmetros de janela inválidos")
    ordered = sorted(segments, key=lambda segment: (int(segment["start_ms"]), int(segment["end_ms"])))
    windows = []
    current = None
    for segment in ordered:
        start_ms = int(segment["start_ms"])
        end_ms = int(segment["end_ms"])
        if end_ms <= start_ms:
            continue
        if current is None:
            current = {"start_ms": start_ms, "end_ms": end_ms, "segment_ids": [int(segment["id"])]}
            continue
        separated_ms = start_ms - current["end_ms"]
        merged_audio_ms = max(current["end_ms"], end_ms) - current["start_ms"] + 2 * context_ms
        if separated_ms <= 2 * context_ms and merged_audio_ms <= max_window_ms:
            current["end_ms"] = max(current["end_ms"], end_ms)
            current["segment_ids"].append(int(segment["id"]))
        else:
            windows.append(current)
            current = {"start_ms": start_ms, "end_ms": end_ms, "segment_ids": [int(segment["id"])]}
    if current is not None:
        windows.append(current)
    for window in windows:
        window["start_ms"] = max(0, window["start_ms"] - context_ms)
        window["end_ms"] += context_ms
    return windows
