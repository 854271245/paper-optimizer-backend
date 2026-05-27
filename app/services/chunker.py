from dataclasses import dataclass
import re


@dataclass(frozen=True)
class TextChunk:
    index: int
    content: str
    previous_tail: str | None = None


class TextChunker:
    """Split long academic text into model-friendly chunks.

    The splitter prefers paragraph boundaries. If a paragraph is still too
    long, it falls back to Chinese and English sentence punctuation.
    """

    def __init__(self, max_chars: int = 1800, overlap_chars: int = 120) -> None:
        self.max_chars = max_chars
        self.overlap_chars = overlap_chars

    def split(self, text: str) -> list[TextChunk]:
        normalized = self._normalize_newlines(text)
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", normalized) if p.strip()]
        raw_chunks = self._pack_paragraphs(paragraphs)

        chunks: list[TextChunk] = []
        previous_tail: str | None = None
        for index, content in enumerate(raw_chunks):
            chunks.append(TextChunk(index=index, content=content, previous_tail=previous_tail))
            previous_tail = content[-self.overlap_chars :] if self.overlap_chars > 0 else None
        return chunks

    def _pack_paragraphs(self, paragraphs: list[str]) -> list[str]:
        chunks: list[str] = []
        current: list[str] = []
        current_len = 0

        for paragraph in paragraphs:
            pieces = self._split_long_paragraph(paragraph)
            for piece in pieces:
                piece_len = len(piece)
                separator_len = 2 if current else 0
                if current and current_len + separator_len + piece_len > self.max_chars:
                    chunks.append("\n\n".join(current))
                    current = [piece]
                    current_len = piece_len
                else:
                    current.append(piece)
                    current_len += separator_len + piece_len

        if current:
            chunks.append("\n\n".join(current))
        return chunks

    def _split_long_paragraph(self, paragraph: str) -> list[str]:
        if len(paragraph) <= self.max_chars:
            return [paragraph]

        sentences = [
            sentence.strip()
            for sentence in re.split(r"(?<=[。！？!?；;])", paragraph)
            if sentence.strip()
        ]
        pieces: list[str] = []
        current = ""

        for sentence in sentences:
            if len(sentence) > self.max_chars:
                if current:
                    pieces.append(current)
                    current = ""
                pieces.extend(self._hard_split(sentence))
                continue

            if current and len(current) + len(sentence) > self.max_chars:
                pieces.append(current)
                current = sentence
            else:
                current += sentence

        if current:
            pieces.append(current)
        return pieces

    def _hard_split(self, text: str) -> list[str]:
        return [text[i : i + self.max_chars] for i in range(0, len(text), self.max_chars)]

    def _normalize_newlines(self, text: str) -> str:
        return text.replace("\r\n", "\n").replace("\r", "\n").strip()
