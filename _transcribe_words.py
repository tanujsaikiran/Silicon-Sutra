import json
import sys

from faster_whisper import WhisperModel


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: _transcribe_words.py AUDIO", file=sys.stderr)
        return 2
    model = WhisperModel("base.en", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(
        sys.argv[1], beam_size=1, word_timestamps=True, vad_filter=False
    )
    words = []
    for segment in segments:
        for word in segment.words or []:
            words.append(
                {
                    "start": round(word.start, 4),
                    "end": round(word.end, 4),
                    "word": word.word,
                }
            )
    print(json.dumps(words))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())