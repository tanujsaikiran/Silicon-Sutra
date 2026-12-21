"""Generate, render, and optionally upload daily tech-news videos.

Usage:
    python main.py script   # Fetch news and write scripts for review
    python main.py render   # Render reviewed scripts
    python main.py upload   # Upload rendered videos
    python main.py voice    # Prepare/list test reference voices
    python main.py all      # Run all steps without pausing
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

from config import BASE, GEMINI_API_KEY, OUT
import news
import scriptgen


def day_dir() -> Path:
    folder = OUT / date.today().isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def add_scene_attribution(
    video: dict, stories: list[dict], default_source_index: int | None = None
) -> None:
    scenes = video.get("scenes", [])
    if not isinstance(scenes, list):
        return
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        source_index = scene.get("source_index")
        if source_index is None:
            source_index = default_source_index
        if (
            not isinstance(source_index, int)
            or isinstance(source_index, bool)
            or not 0 <= source_index < len(stories)
        ):
            continue
        story = stories[source_index]
        source_name = story.get("source")
        source_url = story.get("link")
        if isinstance(source_name, str) and source_name.strip():
            scene["source_name"] = source_name.strip()
        if isinstance(source_url, str) and source_url.strip():
            scene["source_url"] = source_url.strip()


def cmd_script(force: bool = False) -> None:
    target = day_dir() / "script.json"
    if target.exists():
        if not force:
            print(f"Today's script already exists: {target}")
            print("Review it, then run: python main.py render")
            print("To regenerate today's script: python main.py script --force")
            return
        backup = target.with_name(target.name + ".bak")
        target.replace(backup)
        print(f"Moved existing {target.name} to {backup.name}")
    if force:
        news.SEEN.write_text("[]\n", encoding="utf-8")
        print("Cleared seen.json so fresh stories can be fetched")
    if not GEMINI_API_KEY:
        raise RuntimeError("Set GEMINI_API_KEY in .env before generating scripts")

    print("Fetching news...")
    stories = news.fetch_stories()
    if len(stories) < 4:
        raise RuntimeError(
            f"Only {len(stories)} fresh stories found. Try again later."
        )
    print(f"  {len(stories)} stories. Writing Shorts scripts...")
    shorts = scriptgen.make_shorts(stories, strict=True)
    print("Writing long-video script...")
    long_video = scriptgen.make_long(
        stories, [short["title"] for short in shorts], strict=True
    )

    def sources(indices: list[int]) -> str:
        links = [
            stories[index]["link"]
            for index in indices
            if isinstance(index, int) and 0 <= index < len(stories)
        ]
        return "\n\nSources:\n" + "\n".join(links) if links else ""

    videos = []
    for number, short in enumerate(shorts, 1):
        add_scene_attribution(short, stories, short["source_index"])
        short["id"] = f"short{number}"
        short["kind"] = "short"
        short["description"] = str(short.get("description", "")) + sources(
            [short["source_index"]]
        )
        videos.append(short)
    add_scene_attribution(long_video, stories)
    long_video["id"] = "long"
    long_video["kind"] = "long"
    long_video["description"] = str(long_video.get("description", "")) + sources(
        long_video["source_indices"]
    )
    videos.append(long_video)

    target.write_text(
        json.dumps(
            {"date": date.today().isoformat(), "stories": stories, "videos": videos},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    news.mark_seen([story["link"] for story in stories])
    print(f"\nScripts saved: {target}")
    print("Review the facts and wording, then run: python main.py render")


def load_videos() -> list[dict]:
    script_path = day_dir() / "script.json"
    if not script_path.exists():
        raise FileNotFoundError(
            f"No script.json for today at {script_path}. Run: python main.py script"
        )
    try:
        payload = json.loads(script_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {script_path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"{script_path} must contain a JSON object")
    videos = payload.get("videos")
    if not isinstance(videos, list) or not videos:
        raise ValueError(f"{script_path} must contain a non-empty 'videos' array")
    return videos


def cmd_render(
    force: bool = False,
    keep_work: bool = False,
    only: list[str] | None = None,
    mode: str | None = None,
) -> None:
    import render
    import voice

    if mode:
        voice.set_engine_mode(mode)
    output = day_dir()
    videos = load_videos()
    if only:
        wanted = {item.strip().lower() for item in only}
        videos = [
            video
            for video in videos
            if str(video.get("id", "")).lower() in wanted
        ]
        if not videos:
            available = ", ".join(str(video.get("id")) for video in load_videos())
            raise ValueError(f"No video matched {only}. Available: {available}")
    for video in videos:
        print(f"Rendering {video['id']}: {video['title']}")
        render.render_video(
            video,
            output,
            force=force,
            keep_work=keep_work,
        )


def cmd_voice(
    force: bool = False,
    show: bool = False,
    test_text: str | None = None,
    mode: str | None = None,
) -> None:
    import voice

    if mode:
        voice.set_engine_mode(mode)
    refs = voice.ensure_reference_voices(force=force)
    print("Personal voice reference:")
    for path in refs:
        print(f"  - {path} ({voice.probe_duration(path):.1f}s)")
    if show:
        print(f"VOICE_MODE={voice.engine_mode()}")
        print("Voice reference=voices/Myyownvoice.mp3")
        print(f"XTTS license accepted: {os.environ.get('COQUI_TOS_AGREED') == '1'}")
    if test_text:
        destination = BASE / "voices" / "test.wav"
        result = voice.synth_scene(test_text, destination, mode=mode or voice._engine_mode)
        print(f"Test audio: {destination} ({result.duration:.2f}s, {result.engine})")
        print("First words:", " ".join(word.word for word in result.words[:8]))


def cmd_upload() -> None:
    import youtube_upload

    output = day_dir()
    for video in load_videos():
        print(f"Uploading {video['id']}")
        youtube_upload.upload(video, output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "step",
        nargs="?",
        choices=("script", "render", "upload", "voice", "all"),
        help="pipeline step (script, render, upload, voice, or all)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="with 'script', regenerate today's script (backs up the old one and resets seen.json); with 'render', rerender existing videos",
    )
    parser.add_argument(
        "--force-voices",
        action="store_true",
        help="with 'voice', re-extract reference clips",
    )
    parser.add_argument(
        "--keep-work",
        action="store_true",
        help="with 'render', keep intermediate scene files",
    )
    parser.add_argument(
        "--only",
        nargs="+",
        metavar="ID",
        help="with 'render', only render these video ids",
    )
    parser.add_argument(
        "--mode",
        choices=("clone", "blend"),
        help="override the voice engine for this command",
    )
    parser.add_argument(
        "--list-voices",
        action="store_true",
        help="with 'voice', show voice mode and license status",
    )
    parser.add_argument(
        "--voice-test",
        metavar="TEXT",
        help="with 'voice', synthesize a test line",
    )
    args = parser.parse_args(argv)
    if args.step is None:
        parser.print_help()
        return 0
    step = args.step
    commands = {
        "script": cmd_script,
        "render": cmd_render,
        "upload": cmd_upload,
        "voice": cmd_voice,
    }
    try:
        if step == "all":
            script_path = day_dir() / "script.json"
            if script_path.exists():
                print(f"Using existing {script_path} (skipping script generation)")
            else:
                cmd_script(force=args.force)
            if args.mode:
                import voice

                voice.set_engine_mode(args.mode)
            cmd_render(
                force=args.force,
                keep_work=args.keep_work,
                only=args.only,
                mode=args.mode,
            )
            cmd_upload()
        else:
            if step == "script":
                cmd_script(force=args.force)
            elif step == "render":
                cmd_render(
                    force=args.force,
                    keep_work=args.keep_work,
                    only=args.only,
                    mode=args.mode,
                )
            else:
                commands[step](
                    force=args.force_voices,
                    show=args.list_voices,
                    test_text=args.voice_test,
                    mode=args.mode,
                )
    except (FileExistsError, FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
