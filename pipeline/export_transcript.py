"""Renderização de transcrições para formatos de saída simples."""


def format_srt_timestamp(milliseconds: int) -> str:
    milliseconds = max(0, int(milliseconds))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1_000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def render_srt(segments: list[dict]) -> str:
    """Gera legendas SRT usando os timestamps absolutos dos segmentos."""
    entries = []
    for index, segment in enumerate(segments, start=1):
        text = str(segment.get("text", "")).strip()
        if not text:
            continue
        start_ms = int(segment["start_ms"])
        end_ms = max(start_ms + 1, int(segment["end_ms"]))
        entries.append(
            f"{index}\n{format_srt_timestamp(start_ms)} --> "
            f"{format_srt_timestamp(end_ms)}\n{text}"
        )
    return "\n\n".join(entries) + ("\n" if entries else "")


def render_txt(segments: list[dict]) -> str:
    """Gera texto simples com um segmento de fala por linha."""
    lines = [str(segment.get("text", "")).strip() for segment in segments]
    return "\n".join(line for line in lines if line) + ("\n" if any(lines) else "")
