# Storyverse

Storyverse turns a Nepali story idea into a vertical short-film package:
- 9:16 reel (1080 × 1920)
- Nepali narration and on-screen scene captions
- original instrumental score with voice-driven music ducking
- poster, social caption, posting notes and visual credits

## Run locally

Install Python 3.11+, FFmpeg, FluidSynth and a General MIDI soundfont.

```bash
python -m pip install -r requirements.txt
export GEMINI_API_KEY="your-key"
python storyverse.py --theme "an old letter from a father working abroad"
```

For a no-key smoke test with synthetic narration (the generator may still query free Wikimedia Commons / Internet Archive footage before using its illustrated fallback):

```bash
python storyverse.py --demo
```

The demo still needs FFmpeg, FluidSynth, the soundfont and a Noto Sans Devanagari font. Set `STORYVERSE_FONT` to the font file if it is not found automatically.

## GitHub Actions

Run **Actions → Storyverse reel → Run workflow**. Set `demo` to `true` for a no-key smoke render, or leave it `false` and add `GEMINI_API_KEY` as a repository/environment secret for a real story. Optional ElevenLabs configuration:
- Secret: `ELEVENLABS_API_KEY`
- Repository/environment variable: `ELEVENLABS_VOICE_ID`

If ElevenLabs is unavailable, the generator falls back to the Nepali Edge TTS voice configured by `STORYVERSE_VOICE`. An invalid ElevenLabs key/permission now fails clearly instead of silently hiding an authentication error.

## Continuity and caching

Each generated story receives a versioned `visual_bible.json` with a stable story ID, cast description, style palette and continuity rules. Each scene stores a prompt assembled from the same bible. The current no-cost illustration fallback already reuses a consistent mother/child design; stock footage is still sourced independently and cannot guarantee character identity.

Narration and procedural fallback illustrations are cached under `cache/` using content-derived SHA-256 keys. GitHub Actions restores and saves that cache between runs. Changing the narration, voice selection or scene content creates a new cache key.

Nepali text normalization applies Unicode NFC, expands common NPR/Rs currency labels and converts ASCII digits to Devanagari digits. It intentionally does **not** guess Nepali number/date words; for natural spoken narration, write amounts and dates out in the story text.

## Scene Studio: regenerate one scene

After a render, each job folder contains `story.json`. The Scene Studio CLI can regenerate an individual scene without rebuilding the whole reel:

```bash
python storyverse_studio.py --job output/JOB_TIMESTAMP --scene scene_03 --regenerate image
python storyverse_studio.py --job output/JOB_TIMESTAMP --scene scene_03 --regenerate voice
python storyverse_studio.py --job output/JOB_TIMESTAMP --scene scene_03 --regenerate video
python storyverse_studio.py --job output/JOB_TIMESTAMP --scene scene_03 --regenerate all
```

Assets are saved in `JOB/scene_assets/scene_03/`. The current image option regenerates the project's procedural illustrated fallback; it is not an AI image-generation call. The video option makes a slow-zoom vertical clip and muxes the selected voice. Use `--demo` with `all` for synthetic test audio.

Optional word-level timing (requires installing local Whisper separately and downloading its model):

```bash
python storyverse_studio.py --job output/JOB_TIMESTAMP --scene scene_03 --regenerate voice --align
```

This writes `word_timings.json` and a Devanagari-capable `captions.ass` subtitle file. Whisper timestamps are estimates; review them before publishing. The ASS file is generated separately and is not yet automatically burned into the main reel.

## Current limitations

- This version does not yet call an AI image or image-to-video provider. LTX/Wan adapters are not wired into the production workflow; no paid generation service is called.
- Character prompts and the visual bible are saved for continuity, but stock footage cannot preserve the same face across scenes.
- Captions are currently scene-level Devanagari cards. The engine exposes optional local Whisper word timestamps, but word-highlight ASS captions are not yet connected to the final render.
- Whisper is optional and is not installed in the standard workflow because it adds a large model/runtime dependency.
- The reel workflow is manual-dispatch; daily scheduled publishing is intentionally disabled.

## Publishing quality gate

Every render now includes `quality_report.json`. A successful FFmpeg job only means the file was technically rendered; it does not mean the reel is ready to publish.

The gate blocks publishing when:
- demo mode uses synthetic test audio;
- fewer than six scenes were rendered; or
- fewer than 80% of scenes have credited source visuals.

When blocked, `posting_notes.txt` explicitly says **DO NOT PUBLISH THIS RENDER YET** and lists the reasons. This is intentional: procedural fallback art and synthetic audio must not be mistaken for production output.

This gate is a minimum safety check, not a guarantee of cinematic quality. A human review of the finished MP4 is still required.

## Tests

```bash
python -m py_compile storyverse.py storyverse_engine.py
python -m unittest discover -s tests -v
```


## Illustrated storytelling engine

The default visual mode is now `illustrated`: original 2D ink-and-parchment story frames, consistent recurring character styling, and varied object inserts / character close-ups / two-shots. It deliberately avoids mixing unrelated stock footage into the same story.

Set `STORYVERSE_VISUAL_MODE=footage` only when experimenting with archive footage. The illustrated renderer is original procedural artwork, not a generative image model; it creates a coherent visual language without paid image credits.
