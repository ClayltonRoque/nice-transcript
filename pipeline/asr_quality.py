"""Heurísticas de qualidade para destacar trechos que merecem revisão."""

import re


def _clamp(value: float, minimum: float = 0.0, maximum: float = 1.0) -> float:
    return max(minimum, min(maximum, value))


def _whisper_quality(segment: dict) -> tuple[float, list[str]]:
    reasons = []
    avg_logprob = segment.get("avg_logprob")
    no_speech_probability = segment.get("no_speech_probability")

    logprob_score = 0.5
    if avg_logprob is not None:
        logprob_score = _clamp((float(avg_logprob) + 2.5) / 2.0)
        if float(avg_logprob) < -1.2:
            reasons.append("low_logprob")
        elif float(avg_logprob) < -0.8:
            reasons.append("attention_logprob")

    no_speech_score = 0.5
    if no_speech_probability is not None:
        no_speech_score = 1.0 - _clamp(float(no_speech_probability))
        if float(no_speech_probability) > 0.75:
            reasons.append("possible_no_speech")
        elif float(no_speech_probability) > 0.5:
            reasons.append("attention_no_speech")

    return _clamp(logprob_score * 0.75 + no_speech_score * 0.25), reasons


def _qwen_quality(segment: dict) -> tuple[float, list[str]]:
    """Calcula um indicador conservador quando o backend não expõe confiança."""
    text = str(segment.get("text", "")).strip()
    reasons = ["heuristic_confidence"]
    score = 0.58
    words = re.findall(r"\w+", text, flags=re.UNICODE)
    if not text:
        return 0.0, ["empty_text"]
    if len(words) >= 2 and len(set(word.casefold() for word in words)) == 1:
        score -= 0.3
        reasons.append("repeated_text")
    if len(text) >= 4:
        non_word_ratio = sum(not character.isalnum() and not character.isspace() for character in text) / len(text)
        if non_word_ratio > 0.35:
            score -= 0.2
            reasons.append("suspicious_characters")
    if int(segment.get("end_ms", 0)) <= int(segment.get("start_ms", 0)):
        score = 0.0
        reasons.append("invalid_timestamp")
    return _clamp(score), reasons


def evaluate_segment_quality(segment: dict, *, backend: str = "whisper") -> dict:
    """Retorna score, nível e motivos sem alterar o texto do segmento."""
    if backend == "qwen3":
        score, reasons = _qwen_quality(segment)
        source = "heuristic"
    else:
        score, reasons = _whisper_quality(segment)
        source = "native"

    if score < 0.4 or any(reason in reasons for reason in ("low_logprob", "possible_no_speech", "empty_text")):
        level = "critical"
    elif score < 0.65 or reasons:
        level = "attention"
    else:
        level = "good"
    return {
        "quality_score": round(score, 3),
        "quality_level": level,
        "quality_reasons": reasons,
        "quality_source": source,
    }


def enrich_segment_quality(segment: dict, *, backend: str = "whisper") -> dict:
    """Adiciona os metadados de qualidade a uma cópia do segmento."""
    enriched = {**segment}
    enriched.update(evaluate_segment_quality(enriched, backend=backend))
    return enriched
