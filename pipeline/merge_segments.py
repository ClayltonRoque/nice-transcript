"""Junção de segmentos de chunks e correção para o tempo da mídia original."""

from difflib import SequenceMatcher
from pipeline.vad_trim import map_compact_time


def _normalized_text(text: str) -> str:
    return "".join(character for character in text.casefold() if character.isalnum())


def _quality(segment: dict) -> tuple[float, float]:
    """Maior log-probabilidade e menor probabilidade de silêncio são melhores."""
    avg_logprob = segment.get("avg_logprob")
    no_speech_probability = segment.get("no_speech_probability")
    return (
        float(avg_logprob) if avg_logprob is not None else float("-inf"),
        -float(no_speech_probability) if no_speech_probability is not None else -1.0,
    )


def _is_overlap_duplicate(candidate: dict, existing: dict, overlap: tuple[int, int]) -> bool:
    overlap_start, overlap_end = overlap
    candidate_center = (candidate["start_ms"] + candidate["end_ms"]) // 2
    existing_center = (existing["start_ms"] + existing["end_ms"]) // 2
    if not (overlap_start - 1000 <= candidate_center <= overlap_end + 1000):
        return False
    if not (overlap_start - 1000 <= existing_center <= overlap_end + 1000):
        return False
    if abs(candidate_center - existing_center) > max(2500, overlap_end - overlap_start + 1000):
        return False

    first = _normalized_text(candidate["text"])
    second = _normalized_text(existing["text"])
    if first == second:
        return True
    if min(len(first), len(second)) < 5:
        return False
    return SequenceMatcher(None, first, second).ratio() >= 0.9


def merge_segments(job) -> list[dict]:
    """Deduplica repetições do overlap e aplica offsets de chunk/faixa."""
    chunks = sorted(job.chunks or [], key=lambda chunk: chunk["index"])
    chunk_by_index = {chunk["index"]: chunk for chunk in chunks}
    audio_offset_ms = round((job.audio_offset_seconds or 0.0) * 1000)
    media_duration_ms = round(job.media_duration_seconds * 1000)
    merged = []

    raw_segments = sorted(
        job.raw_segments or [],
        key=lambda segment: (segment["chunk_index"], segment["start_ms"]),
    )
    for raw in raw_segments:
        chunk = chunk_by_index.get(raw["chunk_index"])
        if chunk is None:
            continue

        processing_start_ms = int(chunk.get("processing_start_ms", chunk["start_ms"]))
        start_ms = processing_start_ms + int(raw["start_ms"]) + audio_offset_ms
        end_ms = processing_start_ms + int(raw["end_ms"]) + audio_offset_ms
        if end_ms <= start_ms:
            continue

        candidate = {
            "text": raw["text"].strip(),
            "start_ms": start_ms,
            "end_ms": end_ms,
            "avg_logprob": raw.get("avg_logprob"),
            "no_speech_probability": raw.get("no_speech_probability"),
            "quality_score": raw.get("quality_score"),
            "quality_level": raw.get("quality_level", "unknown"),
            "quality_reasons": raw.get("quality_reasons", []),
            "quality_source": raw.get("quality_source", "unknown"),
            "language": raw.get("detected_language"),
            "audio_source": raw.get("source", "original"),
            "source_chunk_indexes": [raw["chunk_index"]],
        }
        previous_chunk = chunk_by_index.get(raw["chunk_index"] - 1)
        overlap = None
        if previous_chunk is not None and previous_chunk.get("selected", True):
            overlap_start = max(
                int(chunk.get("processing_start_ms", chunk["start_ms"])),
                int(previous_chunk.get("processing_start_ms", previous_chunk["start_ms"])),
            )
            overlap_end = min(
                int(chunk.get("processing_end_ms", chunk["end_ms"])),
                int(previous_chunk.get("processing_end_ms", previous_chunk["end_ms"])),
            )
            if overlap_end > overlap_start:
                overlap = (overlap_start + audio_offset_ms, overlap_end + audio_offset_ms)

        duplicate_index = None
        if overlap is not None:
            for index in range(len(merged) - 1, -1, -1):
                existing = merged[index]
                if raw["chunk_index"] - 1 not in existing["source_chunk_indexes"]:
                    continue
                if _is_overlap_duplicate(candidate, existing, overlap):
                    duplicate_index = index
                    break

        if duplicate_index is None:
            merged.append(candidate)
            continue

        existing = merged[duplicate_index]
        source_chunks = sorted(set(existing["source_chunk_indexes"] + candidate["source_chunk_indexes"]))
        if _quality(candidate) > _quality(existing):
            candidate["source_chunk_indexes"] = source_chunks
            merged[duplicate_index] = candidate
        else:
            existing["source_chunk_indexes"] = source_chunks

    options = job.options or {}
    time_map = options.get("vad_time_map") or []
    edge_padding_ms = int(options.get("edge_padding_ms", 0))
    restored = []
    for segment in merged:
        compact_start = segment["start_ms"] - audio_offset_ms - edge_padding_ms
        compact_end = segment["end_ms"] - audio_offset_ms - edge_padding_ms
        if time_map:
            source_start = map_compact_time(compact_start, time_map, is_end=False)
            source_end = map_compact_time(compact_end, time_map, is_end=True)
            if source_start is None or source_end is None:
                continue
        else:
            source_start, source_end = compact_start, compact_end
        segment["start_ms"] = max(0, min(source_start + audio_offset_ms, media_duration_ms))
        segment["end_ms"] = max(segment["start_ms"], min(source_end + audio_offset_ms, media_duration_ms))
        if segment["end_ms"] > segment["start_ms"]:
            restored.append(segment)
    merged = restored

    merged.sort(key=lambda segment: (segment["start_ms"], segment["end_ms"]))
    for index, segment in enumerate(merged):
        segment["id"] = index + 1
    return merged
