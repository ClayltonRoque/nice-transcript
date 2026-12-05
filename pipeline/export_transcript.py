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


def render_lrc(segments: list[dict], *, title: str | None = None) -> str:
    """Agrupa palavras próximas em linhas LRC e usa o início da primeira palavra."""
    lines = []
    if title:
        lines.append(f"[ti:{title.replace(chr(10), ' ').replace(chr(13), ' ')}]")
    ordered = sorted(segments, key=lambda segment: int(segment.get("start_ms", 0)))
    groups: list[list[dict]] = []
    for segment in ordered:
        text = " ".join(str(segment.get("text", "")).split())
        if not text:
            continue
        previous = groups[-1][-1] if groups else None
        pause = int(segment["start_ms"]) - int(previous["end_ms"]) if previous else 0
        previous_text = str(previous.get("text", "")) if previous else ""
        closes_sentence = previous_text.rstrip().endswith((".", "!", "?", "…"))
        if (not previous or segment.get("line_break") or pause > 700 or closes_sentence
                or sum(len(str(word.get("text", ""))) + 1 for word in groups[-1]) + len(text) > 90):
            groups.append([segment])
        else:
            groups[-1].append(segment)
    for group in groups:
        text = " ".join(str(word.get("text", "")).strip() for word in group)
        centiseconds = max(0, round(int(group[0]["start_ms"]) / 10))
        minutes, remainder = divmod(centiseconds, 6000)
        seconds, fraction = divmod(remainder, 100)
        lines.append(f"[{minutes:02}:{seconds:02}.{fraction:02}]{text}")
    return "\n".join(lines) + ("\n" if lines else "")
